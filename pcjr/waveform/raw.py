"""Raw edge-capture file I/O and tick-to-duration conversion.

The ``.raw`` evidence format is one ``tick_us,level`` line per edge. The
level column carries no cassette meaning; it is validated for shape and
ignored. In memory, raw data is a sequence of edge timestamps (ticks).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TextIO

# Minimum meaningful spacing between edges in a PCjr cassette capture.
MIN_HALF_US: int = 150


def read_raw(stream: TextIO) -> list[int]:
    """Read ``tick_us,level`` lines into captured edge ticks."""
    ticks: list[int] = []
    for line in stream:
        fields = line.rstrip("\r\n").split(",")
        if len(fields) != 2:
            raise ValueError(f"invalid raw line: {line!r}")
        tick_text, level_text = fields
        if not tick_text.isascii() or not tick_text.isdecimal():
            raise ValueError(f"invalid raw tick: {tick_text!r}")
        if level_text not in ("0", "1"):
            raise ValueError(f"invalid raw level: {level_text!r}")
        tick = int(tick_text)
        if ticks and tick <= ticks[-1]:
            raise ValueError("raw ticks must strictly increase")
        ticks.append(tick)
    return ticks


def write_raw(ticks: Iterable[int], stream: TextIO) -> None:
    """Write captured edge ticks as ``tick_us,level`` lines."""
    for index, tick in enumerate(ticks):
        stream.write(f"{tick},{index % 2}\n")


def ticks_to_deltas(ticks: Iterable[int]) -> Iterable[int]:
    """Yield edge-to-edge deltas (us) from a sequence of timestamps."""
    previous = None
    for tick in ticks:
        if previous is not None:
            yield tick - previous
        previous = tick


def durations_from_ticks(
    ticks: Sequence[int],
    min_interval_us: int = MIN_HALF_US,
) -> list[int]:
    """Drop the baseline tick, prune glitches, return edge-to-edge durations.

    Glitches are adjacent edges closer than ``min_interval_us``; each glitch
    pair is removed and its neighbours are merged until stable.
    """
    kept: list[int] = []
    for tick in ticks[1:]:
        kept.append(tick)
        while (
            len(kept) >= 2
            and kept[-1] - kept[-2] < min_interval_us
        ):
            del kept[-2:]
    return list(ticks_to_deltas(kept))


def raw_ticks_to_deltas(path) -> Iterable[int]:
    """Yield running deltas (us) from a timestamped ``.raw`` tick log."""
    with open(path) as handle:
        ticks = read_raw(handle)
    return ticks_to_deltas(ticks)
