"""A stop or target price touched between two exit checks counts, even though the latest price has come back."""

import uuid

from app.adapters.quotes.client import Quotes
from app.domain.position_manager import touched

KEY = ("NSE", "NIFTY")


def quotes():
    return Quotes({KEY: 25650.0}, {KEY: (25648.0, 25655.5)})


def test_a_touch_counts_once_the_level_has_stood_for_a_check():
    for level, upwards in ((25655.0, True), (25649.0, False)):
        level_id = (uuid.uuid4(), "target")
        assert not touched(quotes(), KEY, level, upwards, level_id)  # first sight: the ticks could predate it
        assert touched(quotes(), KEY, level, upwards, level_id)


def test_a_moved_stop_is_not_hit_by_ticks_from_before_the_move():
    level_id = (uuid.uuid4(), "stop")
    touched(quotes(), KEY, 25600.0, False, level_id)
    assert not touched(quotes(), KEY, 25649.0, False, level_id)  # just trailed up
    assert touched(quotes(), KEY, 25649.0, False, level_id)


def test_a_level_price_never_reached_is_not_touched():
    level_id = (uuid.uuid4(), "target")
    touched(quotes(), KEY, 25656.0, True, level_id)
    assert not touched(quotes(), KEY, 25656.0, True, level_id)


def test_without_ranges_nothing_changes():
    level_id = (uuid.uuid4(), "target")
    for _ in range(2):
        assert not touched({KEY: 25650.0}, KEY, 25655.0, True, level_id)
