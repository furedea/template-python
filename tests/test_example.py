from hypothesis import given
from hypothesis import strategies as st

from example import clamp


bounds = st.tuples(st.integers(), st.integers()).map(sorted)


@given(value=st.integers(), bounds=bounds)
def test_clamp_returns_the_value_in_bounds_nearest_to_the_input(value: int, bounds: list[int]) -> None:
    lower, upper = bounds

    assert clamp(value, lower, upper) == sorted([lower, value, upper])[1]
