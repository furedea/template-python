"""Sample code that shows the test tools at work; replace it with the project's own code."""


def clamp(value: int, lower: int, upper: int) -> int:
    """Return the value in the closed interval [lower, upper] nearest to value.

    Args:
        value: The number to limit.
        lower: The smallest allowed result; at most upper.
        upper: The largest allowed result.

    Returns:
        value when it lies in the interval, otherwise the bound it passed.
    """
    return max(lower, min(value, upper))
