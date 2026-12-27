"""PCjr IR keyboard emulator outer layer: text -> scan codes -> waves."""

from __future__ import annotations

import logging
import time

from .codec import (
    ESC_FKEY_MAP,
    ESC_MAP,
    FKEY_SCANCODES,
    FN_SCAN,
    SCAN,
    SHIFT,
    SHIFT_SCAN,
)
from .sender import PCjrIRSender

logger = logging.getLogger(__name__)


class PCjrEmulator(PCjrIRSender):
    """Character layer with atomic Shift handling and throttling."""

    def __init__(self, chars_per_sec: int = 60) -> None:
        super().__init__()
        self.char_interval_s = 1.0 / max(1, chars_per_sec)
        if chars_per_sec == -1:
            self.char_interval_s = 0.01
        self._last_char_time = 0.0

    def send_char(self, ch: str) -> None:
        """Send one character as an atomic make+break sequence."""
        logger.debug("PCjrEmulator.send_char ch=%r", ch)
        if ch in SCAN:
            self.send_key_press(SCAN[ch])
            self._throttle()
            return

        if ch.isupper() and ch.lower() in SCAN:
            base = SCAN[ch.lower()]
        elif ch in SHIFT and SHIFT[ch] in SCAN:
            base = SCAN[SHIFT[ch]]
        else:
            raise ValueError(f"No scan code mapping for character: {ch!r}")

        logger.debug(
            "PCjrEmulator.send_char shift ch=%r base=0x%02x", ch, base
        )
        self.send_wave(
            self.build_frame(SHIFT_SCAN)
            + self.key_press_pulses(base)
            + self.build_frame(SHIFT_SCAN | 0x80)
        )
        self._throttle()

    def send_text(self, text: str) -> None:
        logger.debug(
            "PCjrEmulator.send_text chars=%d text=%r", len(text), text
        )
        for ch in text:
            self.send_char(ch)

    def _throttle(self) -> None:
        now = time.monotonic()
        wait = self._last_char_time + self.char_interval_s - now
        if wait > 0:
            time.sleep(wait)
        self._last_char_time = time.monotonic()

    def send_ansi_escape(self, seq) -> None:
        if isinstance(seq, str):
            seq = seq.encode("latin-1")
        if seq in ESC_FKEY_MAP:
            self.send_fkey(ESC_FKEY_MAP[seq])
            return
        try:
            scan = ESC_MAP[seq]
        except KeyError:
            raise KeyError(f"Unknown ANSI escape sequence: {seq!r}") from None
        self.send_key_press(scan)

    def send_scan(self, scan: int) -> None:
        self.send_key_press(scan)

    def _modifier_tap(self, mod_scan: int, tap_scan: int) -> None:
        self.send_wave(
            self.build_frame(mod_scan)
            + self.key_press_pulses(tap_scan)
            + self.build_frame(mod_scan | 0x80)
        )

    def send_ctrl_break(self) -> None:
        self._modifier_tap(FN_SCAN, SCAN["b"])

    def send_reset(self) -> None:
        combo = [0x1D, 0x38, 0x53]
        waves = []
        for scan in combo:
            waves.extend(self.build_frame(scan))
        for scan in combo:
            waves.extend(self.build_frame(scan | 0x80))
        self.send_wave(waves)

    def send_fkey(self, n: int) -> None:
        if n not in FKEY_SCANCODES:
            raise ValueError(f"Unsupported function key: F{n}")
        scan = FKEY_SCANCODES[n]
        if n <= 10:
            self._modifier_tap(FN_SCAN, scan)
        else:
            self.send_key_press(scan)

    def testing_macro(
        self,
        code: int,
        delay_after_enter: float,
        delay_between_codes: int,
    ) -> None:
        """Press Enter, wait, then send two frames of ``code``."""
        original_frame_gap_us = self.frame_gap_us
        self.frame_gap_us = delay_between_codes
        try:
            test_frames = self.build_frame(code) + self.build_frame(code)
        finally:
            self.frame_gap_us = original_frame_gap_us
        self.send_char("\n")
        time.sleep(delay_after_enter)
        self.send_wave(test_frames)
