from datetime import date

from app.domain import oi_spread_shadow as s

D = [date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)]


def reading(closes, oi):
    return s.signal(dict(zip(D, closes)), dict(zip(D, oi)), date(2026, 12, 11))


def test_two_short_buildups_in_a_row_signal():
    found = reading([100, 99, 97], [1000, 1100, 1200])
    assert found == {"snapshot_date": D[2], "ref_close": 97, "price_change_pct": -3.0, "oi_change_pct": 20.0}


def test_no_signal_when_either_day_is_not_a_short_buildup():
    assert reading([100, 101, 97], [1000, 1100, 1200]) is None  # price rose
    assert reading([100, 99, 97], [1000, 900, 1200]) is None  # long unwinding


def test_today_is_not_part_of_the_reading():
    assert s.signal(dict(zip(D, [100, 99, 97])), dict(zip(D, [1, 2, 3])), D[2]) is None


def test_days_beside_the_monthly_expiry_are_ignored():
    # 24 Nov 2026 is a holiday, so that month expires on the 23rd
    assert s.near_expiry(date(2026, 11, 23)) and s.near_expiry(date(2026, 11, 25))
    assert not s.near_expiry(D[1])


def test_strikes_and_expiry_and_prices():
    assert s.pick_strikes([100, 102, 104, 106], 100) == (104, 106)
    assert s.pick_strikes([100, 104], 100) is None
    assert s.pick_expiry(["2026-12-29", "2027-01-26"], date(2026, 12, 23)) == "2027-01-26"
    assert s.credit(5.0, 3.0) == 2.0 and s.credit(0, 3.0) is None
    assert s.close_cost(0.4, 0) == 0.4 and s.close_cost(0, 0) is None
