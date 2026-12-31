"""The mover scan waits for a screener run still in progress, but not for ever."""

from app import scheduler


def _run(monkeypatch, answers):
    naps = []
    monkeypatch.setattr(scheduler.job_tracker, "any_running", lambda ids: answers(len(naps)))
    monkeypatch.setattr(scheduler.time, "sleep", naps.append)
    scheduler._wait_for_screener()
    return naps


def test_no_wait_when_the_screener_is_not_running(monkeypatch):
    assert _run(monkeypatch, lambda n: False) == []


def test_waits_until_the_screener_finishes(monkeypatch):
    assert _run(monkeypatch, lambda n: n < 3) == [scheduler._MOVER_WAIT_POLL_SECONDS] * 3


def test_gives_up_on_a_screener_that_never_finishes(monkeypatch):
    assert sum(_run(monkeypatch, lambda n: True)) == scheduler._MOVER_WAIT_MAX_SECONDS
