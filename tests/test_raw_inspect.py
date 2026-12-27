"""Tests for raw tick I/O, glitch pruning, and the raw capture inspector."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from pcjr.cassette.inspect import render_raw
from pcjr.waveform.raw import (
    durations_from_ticks,
    raw_ticks_to_deltas,
    read_raw,
    ticks_to_deltas,
    write_raw,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_read_ignores_levels_and_validates_shape() -> None:
    assert read_raw(io.StringIO("0,1\n466,0\n996,1\n")) == [0, 466, 996]
    assert read_raw(io.StringIO("0,0\n466,0\n996,1\n")) == [0, 466, 996]
    assert read_raw(io.StringIO("")) == []

    for text in (
        "0\n", "0,0,0\n", "0,0\n\n466,1\n", "abc,0\n", "0,x\n",
        "0,1.0\n", "+0,0\n", " 0,0\n", "0 ,0\n", "1_0,1\n",
        "-1,0\n", "0x10,0\n", "0,2\n", "0,-1\n", "0, 0\n",
        "0,0 \n", "0,00\n", "0,+0\n", "10,0\n10,1\n", "10,0\n9,1\n",
    ):
        with pytest.raises(ValueError):
            read_raw(io.StringIO(text))


def test_write_alternates_levels_and_roundtrips() -> None:
    out = io.StringIO()
    write_raw([0, 466, 996, 1496, 2000], out)
    assert out.getvalue() == "0,0\n466,1\n996,0\n1496,1\n2000,0\n"

    out = io.StringIO()
    write_raw(iter([0, 466]), out)
    assert out.getvalue() == "0,0\n466,1\n"

    out = io.StringIO()
    write_raw([], out)
    assert out.getvalue() == ""


def test_durations_from_ticks_prunes_glitches() -> None:
    assert durations_from_ticks([]) == []
    assert durations_from_ticks([5]) == []
    assert durations_from_ticks([0, 466]) == []
    assert durations_from_ticks([0, 466, 966, 1466]) == [500, 500]
    assert durations_from_ticks([0, 466, 966, 1466, 1526, 2026]) == [
        500, 1060,
    ]
    assert durations_from_ticks(
        [0, 466, 966, 1026, 1526, 1586, 2086]
    ) == [1620]
    assert durations_from_ticks([0, 466, 966, 1466, 1526]) == [500]
    assert durations_from_ticks([0, 466, 966, 1116, 1616]) == [500, 150, 500]
    assert durations_from_ticks([0, 466, 966, 1115, 1615]) == [1149]


def test_raw_ticks_to_deltas_and_fixture() -> None:
    raw = FIXTURES / "ascii" / "ascii.raw"
    assert list(ticks_to_deltas([100, 350, 850])) == [250, 500]
    deltas = list(raw_ticks_to_deltas(raw))
    assert deltas and deltas[0] >= 37_500
    with pytest.raises(ValueError):
        read_raw(io.StringIO("joiner,junk\n"))


def test_render_raw_summary() -> None:
    text = "0,0\n1000000,1\n1000500,0\n1001000,1\n1001250,0\n"
    rendered = render_raw(text)
    assert rendered == (
        "raw capture\n"
        "ticks: 5\n"
        "first tick: 0\n"
        "last tick: 1001250\n"
        "normalized durations: 3\n"
        "zero halves (150..350 us): count 1, 250 us, avg 250.0 us\n"
        "one halves (400..600 us): count 2, 500 us, avg 500.0 us\n"
        "block gaps (>=450000 us): count 0\n"
        "other durations: count 0\n"
    )

    fixture_text = (FIXTURES / "ascii" / "ascii.raw").read_text(encoding="ascii")
    summary = render_raw(fixture_text)
    assert summary.startswith("raw capture\n")
    assert "zero halves" in summary
    assert "one halves" in summary
