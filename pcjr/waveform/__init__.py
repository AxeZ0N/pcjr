"""Generic timed-pulse transport layer for PCjr links."""

from .raw import (
    MIN_HALF_US,
    durations_from_ticks,
    raw_ticks_to_deltas,
    read_raw,
    ticks_to_deltas,
    write_raw,
)
from .pigpio_backend import (
    MAX_WAVE_PULSES,
    WaveManager,
    capture_edge_deltas,
    open_pigpio,
    play_pulses_once,
)

__all__ = [
    "MAX_WAVE_PULSES",
    "MIN_HALF_US",
    "WaveManager",
    "capture_edge_deltas",
    "durations_from_ticks",
    "open_pigpio",
    "play_pulses_once",
    "raw_ticks_to_deltas",
    "read_raw",
    "ticks_to_deltas",
    "write_raw",
]
