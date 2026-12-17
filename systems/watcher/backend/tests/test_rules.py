from datetime import datetime, timedelta, timezone

import pytest

from app import rules
from app.rules import Candle, Params, Zone

T0 = datetime(2026, 12, 16, tzinfo=timezone.utc)
ZONE = Zone("demand", proximal=100.0, distal=98.0, origin_at=T0)
HIGHER = [Candle(T0 + timedelta(minutes=15), 105, 120, 104, 110)]


def _entry(last=(101.0, 101.6, 99.0, 101.4)):
    quiet = [Candle(T0 + timedelta(minutes=3 * i), 102, 102.5, 101.5, 102) for i in range(20)]
    return quiet + [Candle(T0 + timedelta(minutes=60), *last)]


def _run(trend="up", entry=None, score=1.0, **params):
    return rules.evaluate(trend, [ZONE], entry or _entry(), HIGHER, score, Params(**params))


def test_a_rejection_at_a_demand_zone_with_oi_agreeing_is_a_long_setup():
    r = _run()
    assert (r.outcome, r.direction, r.entry, r.target) == ("setup", "long", 101.4, 120)
    assert r.stop_loss < ZONE.distal and r.risk_reward >= 1.5


def test_a_ranging_structure_gives_nothing():
    assert _run(trend="range").outcome == "watching"


def test_a_downtrend_ignores_a_demand_zone():
    assert _run(trend="down").outcome == "watching"


def test_a_candle_that_does_not_reject_gives_nothing():
    assert _run(entry=_entry((101.0, 101.2, 99.0, 99.5))).outcome == "watching"


@pytest.mark.parametrize("score, rule, outcome", [
    (-1.0, "agree", "blocked"), (0.0, "agree", "blocked"), (None, "agree", "blocked"),
    (0.0, "not_oppose", "setup"), (-1.0, "not_oppose", "blocked"), (None, "not_oppose", "blocked"),
    (None, "off", "setup"), (-1.0, "off", "setup"),
])
def test_the_oi_rule(score, rule, outcome):
    assert _run(score=score, oi_rule=rule).outcome == outcome


def test_too_little_reward_blocks_it():
    assert _run(min_risk_reward=10).outcome == "blocked"


def test_a_short_mirrors_a_long():
    zone = Zone("supply", proximal=104.0, distal=106.0, origin_at=T0)
    entry = _entry((103.0, 105.0, 102.4, 102.6))
    r = rules.evaluate("down", [zone], entry, [Candle(T0 + timedelta(minutes=15), 100, 101, 80, 90)], -1.0, Params())
    assert (r.outcome, r.direction, r.target) == ("setup", "short", 80)
    assert r.stop_loss > zone.distal
