"""Offline tests for FastF1 session extraction."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from f1_data_pipeline.extractor import _extract_race_control, _no_f1_login_prompt


def _messages(time: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Time": time,
            "Lap": [1, 5],
            "Category": ["Flag", "Flag"],
            "Message": ["GREEN", "YELLOW"],
            "Flag": ["GREEN", "YELLOW"],
            "Scope": ["Track", "Sector"],
            "Sector": [None, 2],
        }
    )


def test_race_control_utc_times_become_session_seconds() -> None:
    times = pd.Series(pd.to_datetime(["2022-07-31 13:00:00", "2022-07-31 13:10:30"]))
    session = SimpleNamespace(
        race_control_messages=_messages(times), t0_date=pd.Timestamp("2022-07-31 12:00:00")
    )
    assert _extract_race_control(session)["session_time_sec"].tolist() == [3600.0, 4230.0]


def test_race_control_without_time_zero_keeps_messages() -> None:
    times = pd.Series(pd.to_datetime(["2022-07-31 13:00:00", "2022-07-31 13:10:30"]))
    out = _extract_race_control(SimpleNamespace(race_control_messages=_messages(times)))
    assert out["session_time_sec"].isna().all()
    assert out["lap"].tolist() == [1, 5]


def test_f1_login_prompt_is_suppressed_only_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = sys.stdin
    monkeypatch.delenv("F1_USERNAME", raising=False)
    monkeypatch.delenv("F1_PASSWORD", raising=False)
    with _no_f1_login_prompt():
        assert not sys.stdin.isatty()
    assert sys.stdin is original

    monkeypatch.setenv("F1_USERNAME", "user")
    monkeypatch.setenv("F1_PASSWORD", "test")
    with _no_f1_login_prompt():
        assert sys.stdin is original
