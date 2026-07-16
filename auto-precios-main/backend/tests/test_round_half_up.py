from services.normalizers import round_half_up


def test_half_positive_rounds_up():
    assert round_half_up(0.5) == 1


def test_half_negative_rounds_down():
    assert round_half_up(-0.5) == -1


def test_one_and_half():
    assert round_half_up(1.5) == 2


def test_two_and_half_not_bankers():
    # Bankers rounding daria 2; debe dar 3
    assert round_half_up(2.5) == 3


def test_negative_two_and_half():
    assert round_half_up(-2.5) == -3


def test_below_half_rounds_down():
    assert round_half_up(0.49) == 0


def test_above_half_rounds_up():
    assert round_half_up(0.51) == 1


def test_zero():
    assert round_half_up(0) == 0


def test_none_returns_zero():
    assert round_half_up(None) == 0


def test_none_with_ndigits_returns_float_zero():
    result = round_half_up(None, ndigits=2)
    assert result == 0.0
    assert isinstance(result, float)


def test_ndigits_returns_float():
    result = round_half_up(1.005, ndigits=2)
    assert isinstance(result, float)
    assert result == 1.01


def test_ndigits_zero_returns_int():
    result = round_half_up(2.5)
    assert isinstance(result, int)
