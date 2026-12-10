# Project Name

## Testing

`src/example.py` and `tests/test_example.py` are a sample that shows the test tools at work; replace them with the
project's own code and tests.

- Run the tests, including the Hypothesis property-based tests: `uv run --frozen pytest`
- Run mutation testing with mutmut, configured by `[tool.mutmut]` in `pyproject.toml`: `uv run --frozen mutmut run`
    - Scope a run to the changed module with a mutant name pattern: `uv run --frozen mutmut run "example*"`
    - List survivors with `mutmut results` and inspect one with `mutmut show <mutant>`
    - mutmut has no list-only mode
    - CI runs it with furedea/reusable-workflows: `mutation.yml` mutates the whole code base weekly and files the
        survivors in an Issue, and the `mutation-diff` job of `ci.yml` comments the survivors in the files that a pull
        request changes; that job is advisory and not part of `all-green`
    - The Claude Code sandbox on macOS denies the semaphore limit that mutmut's process pool reads, so run it in a
        shell outside that sandbox
