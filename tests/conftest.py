"""Hold every test without the `stateful` marker to the pure contract."""

import math
import os

import pytest

from pure_test_guard import PureContract, PureTestGuard, writable_roots


pytest_plugins = ["pytester"]

MUTMUT_VARIABLE = "MUTANT_UNDER_TEST"
# CPU time of a pure test's body; mutmut's instrumentation slows every call past any budget, so it runs without one.
PURE_TEST_BUDGET_SECONDS = 0.5
# Fixtures that start a process for the test that uses them; a test using one must be marked stateful.
STATEFUL_FIXTURES: frozenset[str] = frozenset()


def pytest_configure(config: pytest.Config) -> None:
    budget = math.inf if MUTMUT_VARIABLE in os.environ else PURE_TEST_BUDGET_SECONDS
    contract = PureContract(budget, writable_roots(config.option.basetemp), STATEFUL_FIXTURES)
    config.pluginmanager.register(PureTestGuard(contract), "pure_test_guard")
