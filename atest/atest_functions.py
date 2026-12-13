from stgem.features import Real


def line(x: Real(min_value=0, max_value=1)) -> Real("y", min_value=-1, max_value=1):  # noqa: F821
    return 2 * x - 1
