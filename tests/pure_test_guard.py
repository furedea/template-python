"""Hold every test without the `stateful` marker to the pure contract while it runs.

A pure test starts no process, uses no network, writes only inside a temporary directory, and its body stays within a
CPU-time budget. Python's audit hooks see each of those effects before it happens, so a breach is stopped and fails the
test, even when the code under test catches the exception. The `open` event does not carry a directory descriptor,
so `os.open` relative to one is judged against the working directory. A test that uses a fixture declared stateful
is rejected before any fixture runs. Keep this module to the standard library and pytest.

Mirrors furedea/agent-config ADR 0042 and its `tests/pure_test_guard.py`.
"""

import fcntl
import os
import sys
import tempfile
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest


if TYPE_CHECKING:
    from _typeshed import StrOrBytesPath

MARKER = "stateful"
ADVICE = f"Mark it @pytest.mark.{MARKER}, or extract the logic it checks into a function a pure test can call."

PROCESS_EVENTS = frozenset(
    {
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
        "os.spawn",
        "os.fork",
        "os.forkpty",
        "os.startfile",
    }
)
NETWORK_EVENTS = frozenset(
    {
        "socket.connect",
        "socket.bind",
        "socket.sendto",
        "socket.sendmsg",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
    }
)
# Audit event -> (index of a path it writes, index of the directory descriptor that path is relative to) per path; a
# path relative to a descriptor is judged by the directory the descriptor names.
PATH_EVENTS: dict[str, tuple[tuple[int, int | None], ...]] = {
    "os.mkdir": ((0, 2),),
    "os.remove": ((0, 1),),
    "os.rmdir": ((0, 1),),
    "os.rename": ((0, 2), (1, 3)),
    "os.symlink": ((1, 2),),
    "os.link": ((1, 3),),
    "os.chmod": ((0, 2),),
    "os.chown": ((0, 3),),
    "os.utime": ((0, 3),),
    "os.truncate": ((0, None),),
    "shutil.rmtree": ((0, 1),),
}
# Events that add, remove, or move a directory entry without following a link in the last component.
ENTRY_EVENTS = frozenset({"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.symlink", "os.link", "shutil.rmtree"})
# Raised by every file open; its flags tell whether the file is opened for writing.
OPEN_EVENT = "open"
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
# The test tools' own caches, written as a side effect of importing a module or of Hypothesis saving an example.
TOOL_CACHES = frozenset({"__pycache__", ".hypothesis", ".pytest_cache"})


@dataclass(frozen=True, slots=True)
class PureContract:
    """What a test without the `stateful` marker may do."""

    budget_seconds: float
    writable_roots: tuple[Path, ...]
    stateful_fixtures: frozenset[str]

    def breach(self, event: str, arguments: tuple[object, ...]) -> str | None:
        """Describe how an audited effect breaks the contract, or return None when a pure test may cause it."""
        if event in PROCESS_EVENTS:
            return f"started a process ({event}{program(event, arguments)})"
        if event in NETWORK_EVENTS:
            return f"used the network ({event})"
        locations = (written_location(event, path) for path in written_paths(event, arguments))
        outside = [location for location in locations if not self._writable(location)]
        return f"wrote outside a temporary directory ({outside[0]})" if outside else None

    def overrun(self, cpu_seconds: float) -> str | None:
        """Describe a body that used more CPU time than the budget, or return None within it."""
        if cpu_seconds <= self.budget_seconds:
            return None
        return f"took {cpu_seconds:.2f} s of CPU time, over the {self.budget_seconds:g} s budget of a pure test"

    def misplaced(self, item: pytest.Item) -> list[str]:
        """Name the stateful fixtures an unmarked test uses."""
        if is_stateful(item):
            return []
        return sorted(self.stateful_fixtures.intersection(getattr(item, "fixturenames", ())))

    def _writable(self, location: Path) -> bool:
        if str(location) == os.devnull or not TOOL_CACHES.isdisjoint(location.parts):
            return True
        return any(location.is_relative_to(root.resolve()) for root in self.writable_roots)


def written_paths(event: str, arguments: tuple[object, ...]) -> list[str]:
    """Return the file system paths an audited event writes, joining a descriptor-relative name to its directory."""
    if event == OPEN_EVENT:
        target, _mode, flags = arguments
        text = decoded(target) if isinstance(flags, int) and flags & WRITE_FLAGS else None
        return [text] if text is not None else []
    if event not in PATH_EVENTS:
        return []
    return [path for index, descriptor in PATH_EVENTS[event] if (path := _written(arguments, index, descriptor))]


def written_location(event: str, path: str) -> Path:
    """Where a write lands: the file a link points to for content, the directory entry itself for an entry event."""
    if event not in ENTRY_EVENTS:
        return Path(path).resolve()
    # absolute() keeps `..`, so resolve() follows a link in the parent before stepping out of it.
    entry = Path(path).absolute()
    return entry.parent.resolve() / entry.name


def _written(arguments: tuple[object, ...], index: int, descriptor: int | None) -> str | None:
    path = arguments[index]
    if isinstance(path, int):
        # A change made through an open file (fchmod, fchown, futimes, ftruncate) lands on that file.
        return str(_described(path))
    text = decoded(path)
    directory = arguments[descriptor] if descriptor is not None else None
    if text is None or not isinstance(directory, int) or directory < 0:
        return text
    return str(_described(directory) / text)


def decoded(value: object) -> str | None:
    """Return a path-like value as text, or None for anything else."""
    if isinstance(value, str | bytes | os.PathLike):
        return os.fsdecode(cast("StrOrBytesPath", value))
    return None


def _described(descriptor: int) -> Path:
    """The path a descriptor refers to, or a root-level stand-in that no writable root contains."""
    return descriptor_path(descriptor) or Path(f"/<descriptor {descriptor}>")


def descriptor_path(descriptor: int) -> Path | None:
    """The file or directory an open descriptor refers to, or None when the platform cannot say."""
    try:
        if sys.platform == "darwin":
            return Path(os.fsdecode(fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0")))
        return Path(f"/proc/self/fd/{descriptor}").readlink()
    except OSError:
        return None


def program(event: str, arguments: tuple[object, ...]) -> str:
    """Name the command a process event starts, as far as its arguments show it."""
    command = arguments[1] if event == "subprocess.Popen" else arguments[0] if arguments else None
    if isinstance(command, list | tuple) and command:
        command = command[0]
    text = decoded(command)
    return f": {text}" if text is not None else ""


def writable_roots(basetemp: str | None) -> tuple[Path, ...]:
    """The system temporary directory and pytest's --basetemp, fixed as absolute paths when the session starts.

    A relative --basetemp would otherwise be resolved against whatever directory a test has changed into.
    """
    roots = (tempfile.gettempdir(), *([basetemp] if basetemp else []))
    return tuple(Path(root).resolve() for root in roots)


def is_stateful(item: pytest.Item) -> bool:
    """Whether a test carries the `stateful` marker, directly or from its class or module."""
    return item.get_closest_marker(MARKER) is not None


@dataclass(slots=True, eq=False)
class _Watch:
    """The breaches seen while one phase of one unmarked test runs.

    Compared by identity: nested sessions hold watches with equal contracts, and leaving one must not remove another.
    """

    contract: PureContract
    breaches: list[str] = field(default_factory=list)

    def observe(self, event: str, arguments: tuple[object, ...]) -> None:
        breach = self.contract.breach(event, arguments)
        if breach is None:
            return
        self.breaches.append(breach)
        pytest.fail(f"A pure test {breach}. {ADVICE}", pytrace=False)

    def enforce(self) -> None:
        if self.breaches:
            pytest.fail(f"A pure test {self.breaches[0]}. {ADVICE}", pytrace=False)


class _AuditObserver:
    """The process's one audit hook, passing each watched event to the innermost running phase.

    Audit hooks cannot be removed, so one hook serves every session in the process (pytester runs nest sessions).
    """

    def __init__(self) -> None:
        self._watches: list[_Watch] = []
        self._installed = False
        self._local = threading.local()

    @contextmanager
    def watching(self, contract: PureContract) -> Generator[_Watch]:
        if not self._installed:
            sys.addaudithook(self._dispatch)
            self._installed = True
        watch = _Watch(contract)
        self._watches.append(watch)
        try:
            yield watch
        finally:
            self._watches.remove(watch)

    def _dispatch(self, event: str, arguments: tuple[object, ...]) -> None:
        # The hook runs in every thread: read the innermost watch once, and keep the effects of reporting a breach
        # from being observed again in the same thread.
        watches = self._watches[-1:]
        if not watches or event not in WATCHED_EVENTS or getattr(self._local, "observing", False):
            return
        self._local.observing = True
        try:
            watches[0].observe(event, arguments)
        finally:
            self._local.observing = False


WATCHED_EVENTS = PROCESS_EVENTS | NETWORK_EVENTS | PATH_EVENTS.keys() | {OPEN_EVENT}
_OBSERVER = _AuditObserver()


class PureTestGuard:
    """The pytest plugin that holds unmarked tests to a PureContract."""

    def __init__(self, contract: PureContract) -> None:
        self._contract = contract

    @pytest.hookimpl(specname="pytest_runtest_setup")
    def pytest_runtest_setup_rejecting_stateful_fixtures(self, item: pytest.Item) -> None:
        """Fail an unmarked test that requests a stateful fixture before pytest sets up any of its fixtures."""
        if fixtures := self._contract.misplaced(item):
            pytest.fail(f"A pure test uses the {MARKER} fixtures {', '.join(fixtures)}. {ADVICE}", pytrace=False)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> Generator[None, object, object]:
        """Guard fixture setup, where a fixture may start a process for the test."""
        return (yield from self._guarded(item))

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item: pytest.Item) -> Generator[None, object, object]:
        """Guard the test body and hold it to the CPU-time budget."""
        started = time.process_time()
        result = yield from self._guarded(item)
        overrun = None if is_stateful(item) else self._contract.overrun(time.process_time() - started)
        if overrun:
            pytest.fail(f"A pure test {overrun}. {ADVICE}", pytrace=False)
        return result

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_teardown(self, item: pytest.Item) -> Generator[None, object, object]:
        return (yield from self._guarded(item))

    def _guarded(self, item: pytest.Item) -> Generator[None, object, object]:
        if is_stateful(item):
            return (yield)
        with _OBSERVER.watching(self._contract) as watch:
            try:
                result = yield
            except pytest.fail.Exception:
                raise
            except BaseException:
                watch.enforce()
                raise
        watch.enforce()
        return result
