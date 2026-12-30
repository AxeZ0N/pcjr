"""PCjr cassette FSK modem: half-bit timing, demodulation, pulse expansion.

Each bit is two half-bit intervals:
  - logical 0: two edges 250 us apart (ZERO_HALF_US)
  - logical 1: two edges 500 us apart (ONE_HALF_US)
A gap longer than GAP_US marks the end of a burst.
"""

from __future__ import annotations

import logging
from typing import Iterable, Iterator

from bitstring import Bits

logger = logging.getLogger(__name__)

ZERO_HALF_US: int = 250
ONE_HALF_US: int = 500
SHORT_LONG_THRESHOLD_US: int = 375
EXTRA_LONG_THRESHOLD_US: int = SHORT_LONG_THRESHOLD_US * 100
GAP_US: int = EXTRA_LONG_THRESHOLD_US
TX_GAP_US: int = 500_000


def classify_half_bit(delta_us: int) -> int | None:
    """Short (< 375 us) -> 0, long (< 37500 us) -> 1, else None."""
    if delta_us < SHORT_LONG_THRESHOLD_US:
        return 0
    if delta_us < EXTRA_LONG_THRESHOLD_US:
        return 1
    return None


def edges_to_bits(deltas_us: Iterable[int]) -> Iterator[Bits]:
    """Demodulate edge deltas into left-to-right bit bursts."""
    pending = None
    buf: list[int] = []

    for delta_us in deltas_us:
        # Idle gap ends the burst; drop any unmatched half-bit.
        if delta_us >= GAP_US:
            if buf:
                bits = Bits("0b" + "".join(map(str, buf)))
                logger.debug("edges_to_bits burst bits=%d", len(bits))
                yield bits
            pending, buf = None, []
            continue

        # First half-bit waits in pending; a matching second emits.
        symbol = classify_half_bit(delta_us)
        if symbol is None:
            pending = None  # glitch: drop pair, keep buf
        elif pending is None:
            pending = symbol
        elif pending == symbol:
            buf.append(symbol)
            pending = None
        else:
            pending = symbol  # phase slip: restart on this half-bit

    if buf:
        bits = Bits("0b" + "".join(map(str, buf)))
        logger.debug("edges_to_bits burst bits=%d", len(bits))
        yield bits


def bits_to_pulses(bits: Bits) -> list[tuple[int, int]]:
    """Return flat (level, duration_us) edge pulses."""
    pulses = []
    for bit in bits:
        half_us = ONE_HALF_US if bit else ZERO_HALF_US
        pulses.extend(((1, half_us), (0, half_us)))
    return pulses


def bits_duration_us(bits: Bits) -> int:
    """Return FSK air time in microseconds for a bit string."""
    ones = bits.count(1)
    return 2 * (
        ones * ONE_HALF_US + (len(bits) - ones) * ZERO_HALF_US
    )


def segments_duration_us(segments: Iterable[Bits]) -> int:
    """Return total air time including gaps between burst segments."""
    total = 0
    for index, segment in enumerate(segments):
        if index:
            total += TX_GAP_US
        total += bits_duration_us(segment)
    return total
