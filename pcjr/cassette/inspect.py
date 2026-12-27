"""Human-readable inspection of raw cassette captures (no decoding)."""

from __future__ import annotations

import io

from ..waveform.raw import MIN_HALF_US, durations_from_ticks, read_raw

BIT_0_RANGE = (MIN_HALF_US, 350)
BIT_1_RANGE = (400, 600)
BLOCK_GAP_US = 450_000


def _in_range(duration: int, limits: tuple[int, int]) -> bool:
    return limits[0] <= duration <= limits[1]


def _duration_span(values: list[int]) -> str:
    low, high = min(values), max(values)
    if low == high:
        return f"{low} us"
    return f"{low}..{high} us"


def _duration_average(values: list[int]) -> str:
    return f"{sum(values) / len(values):.1f} us"


def _pulse_line(
    label: str, limits: tuple[int, int], values: list[int]
) -> str:
    low, high = limits
    prefix = f"{label} ({low}..{high} us)"
    if not values:
        return f"{prefix}: count 0"
    return (
        f"{prefix}: count {len(values)}, {_duration_span(values)}, "
        f"avg {_duration_average(values)}"
    )


def _gap_line(values: list[int]) -> str:
    prefix = f"block gaps (>={BLOCK_GAP_US} us)"
    if not values:
        return f"{prefix}: count 0"
    return f"{prefix}: count {len(values)}, {_duration_span(values)}"


def _other_line(values: list[int]) -> str:
    if not values:
        return "other durations: count 0"
    return (
        f"other durations: count {len(values)}, {_duration_span(values)}, "
        f"avg {_duration_average(values)}"
    )


def render_raw(text: str) -> str:
    """Render a summary of a ``.raw`` tick log."""
    ticks = read_raw(io.StringIO(text))
    durations = durations_from_ticks(ticks)
    zeros = [d for d in durations if _in_range(d, BIT_0_RANGE)]
    ones = [d for d in durations if _in_range(d, BIT_1_RANGE)]
    gaps = [d for d in durations if d >= BLOCK_GAP_US]
    other = [
        d for d in durations
        if not (
            _in_range(d, BIT_0_RANGE)
            or _in_range(d, BIT_1_RANGE)
            or d >= BLOCK_GAP_US
        )
    ]
    lines = [
        "raw capture",
        f"ticks: {len(ticks)}",
    ]
    if ticks:
        lines.append(f"first tick: {ticks[0]}")
        lines.append(f"last tick: {ticks[-1]}")
    lines.append(f"normalized durations: {len(durations)}")
    lines.append(_pulse_line("zero halves", BIT_0_RANGE, zeros))
    lines.append(_pulse_line("one halves", BIT_1_RANGE, ones))
    lines.append(_gap_line(gaps))
    lines.append(_other_line(other))
    return "\n".join(lines) + "\n"
