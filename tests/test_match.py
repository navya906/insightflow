from datetime import date, datetime

from match import results_match


def test_row_order_and_column_order_ignored() -> None:
    gold = [("East", 10.0), ("West", 20.0)]
    assert results_match(gold, [(20.0, "West"), (10.0, "East")])


def test_numbers_within_tolerance() -> None:
    assert results_match([(100.0,)], [(100.00001,)])
    assert not results_match([(100.0,)], [(100.1,)])


def test_int_float_decimal_and_dates() -> None:
    assert results_match([(3, date(2026, 1, 1))], [(3.0, datetime(2026, 1, 1))])


def test_extra_pred_column_allowed_missing_not() -> None:
    assert results_match([("A", 1)], [("A", 99, 1)])
    assert not results_match([("A", 1, 2)], [("A", 1)])


def test_row_count_and_values_must_match() -> None:
    assert not results_match([("A", 1)], [("A", 1), ("B", 2)])
    assert not results_match([("A", 1), ("B", 2)], [("A", 2), ("B", 1)])
    assert results_match([(None,)], [(float("nan"),)])
