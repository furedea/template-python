# Project Name

## Testing

`src/example.py` and `tests/test_example.py` are a sample that shows the test tools at work; replace them with the
project's own code and tests.

- A test without the `stateful` marker is pure: it starts no process, uses no network, writes only inside a temporary
    directory, and its body stays within 0.5 s of CPU time
    - `tests/pure_test_guard.py` fails a pure test that breaks this and says how to fix it: mark it
        `@pytest.mark.stateful`, or extract the logic into a function that a pure test can call
    - It mirrors furedea/agent-config ADR 0042; ruff `TID253` (`banned-module-level-imports` in `pyproject.toml`) keeps
        slow imports out of module level; the list is empty until the project depends on a slow module
- Run only the pure tests (pre-commit runs this): `uv run --frozen pytest -m "not stateful"`
- Run all tests, including the Hypothesis property-based tests (CI runs this): `uv run --frozen pytest`
- Run mutation testing with mutmut, configured by `[tool.mutmut]` in `pyproject.toml`: `uv run --frozen mutmut run`
    - Scope a run to the changed module with a mutant name pattern: `uv run --frozen mutmut run "example*"`
    - List survivors with `mutmut results` and inspect one with `mutmut show <mutant>`
    - mutmut has no list-only mode
    - CI runs it with furedea/reusable-workflows: `mutation.yml` mutates the whole code base weekly and files the
        survivors in an Issue, and the `mutation-diff` job of `ci.yml` comments the survivors in the files that a pull
        request changes; that job is advisory and not part of `all-green`
    - The Claude Code sandbox on macOS denies the semaphore limit that mutmut's process pool reads, so run it in a
        shell outside that sandbox
