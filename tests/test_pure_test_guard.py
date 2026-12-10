"""Check that the pure-test guard stops an unmarked test that breaks the contract and lets a stateful one through."""

from pathlib import Path

import pytest

from conftest import MUTMUT_VARIABLE


# Nested pytest sessions change the working directory and import paths, so these tests are stateful themselves.
pytestmark = pytest.mark.stateful

TESTS_DIRECTORY = Path(__file__).parent

STARTS_A_PROCESS = """
import subprocess

def test_body():
    subprocess.run(["true"], check=False)
"""
USES_THE_NETWORK = """
import socket

def test_body():
    socket.socket().connect(("127.0.0.1", 9))
"""
WRITES_OUTSIDE_A_TEMPORARY_DIRECTORY = """
from pathlib import Path

def test_body():
    Path("/pure-guard-proof/file.txt").write_text("x")
"""
EXCEEDS_THE_CPU_BUDGET = """
import time

def test_body():
    deadline = time.process_time() + 0.6
    while time.process_time() < deadline:
        pass
"""
SWALLOWS_THE_BREACH = """
import subprocess

def test_body():
    try:
        subprocess.run(["true"], check=False)
    except BaseException:
        pass
"""
WRITES_INSIDE_A_TEMPORARY_DIRECTORY = """
def test_body(tmp_path):
    (tmp_path / "file.txt").write_text("x")
"""


@pytest.fixture
def guarded(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """A scratch project that uses this project's own conftest and guard, with the CPU budget mutmut lifts restored."""
    monkeypatch.delenv(MUTMUT_VARIABLE, raising=False)
    pytester.syspathinsert(TESTS_DIRECTORY)
    pytester.makeconftest((TESTS_DIRECTORY / "conftest.py").read_text())
    pytester.makeini("[pytest]\nmarkers =\n    stateful: declares a stateful test\n")
    return pytester


@pytest.mark.parametrize(
    ("body", "breach"),
    [
        pytest.param(STARTS_A_PROCESS, "started a process", id="process"),
        pytest.param(USES_THE_NETWORK, "used the network", id="network"),
        pytest.param(WRITES_OUTSIDE_A_TEMPORARY_DIRECTORY, "wrote outside a temporary directory", id="write"),
        pytest.param(EXCEEDS_THE_CPU_BUDGET, "of CPU time, over the", id="cpu-budget"),
        pytest.param(SWALLOWS_THE_BREACH, "started a process", id="breach-swallowed"),
    ],
)
def test_an_unmarked_test_that_breaks_the_contract_fails_with_the_way_out(
    guarded: pytest.Pytester, body: str, breach: str
) -> None:
    guarded.makepyfile(test_violation=body)

    result = guarded.runpytest_inprocess()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([f"*A pure test*{breach}*Mark it @pytest.mark.stateful*"])


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(STARTS_A_PROCESS, id="process"),
        pytest.param(USES_THE_NETWORK, id="network"),
        pytest.param(WRITES_OUTSIDE_A_TEMPORARY_DIRECTORY, id="write"),
    ],
)
def test_a_stateful_test_may_do_what_a_pure_test_may_not(guarded: pytest.Pytester, body: str) -> None:
    guarded.makepyfile(test_violation="import pytest\n\npytestmark = pytest.mark.stateful\n" + body)

    result = guarded.runpytest_inprocess()

    assert "A pure test" not in result.stdout.str()


def test_an_unmarked_test_may_write_inside_a_temporary_directory(guarded: pytest.Pytester) -> None:
    guarded.makepyfile(test_pure=WRITES_INSIDE_A_TEMPORARY_DIRECTORY)

    result = guarded.runpytest_inprocess()

    result.assert_outcomes(passed=1)


def test_the_marker_is_registered_so_a_misspelling_is_an_error(guarded: pytest.Pytester) -> None:
    guarded.makepyfile(test_typo="import pytest\n\n@pytest.mark.statefull\ndef test_body():\n    pass\n")

    result = guarded.runpytest_inprocess("--strict-markers")

    result.stdout.fnmatch_lines(["*'statefull' not found in `markers` configuration option*"])
