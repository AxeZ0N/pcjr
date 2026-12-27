"""pigpio IR sender: waveform playback for IR pulse trains."""

from __future__ import annotations

from dataclasses import replace
import logging

import pigpio

from ..waveform.pigpio_backend import open_pigpio, play_pulses_once
from .codec import IRCodec, IRTiming

logger = logging.getLogger(__name__)


class PCjrIRSender:
    """Send PCjr IR keyboard frames on a GPIO pin."""

    def __init__(
        self,
        gpio: int = 2,
        burst_us: int = 62,
        start_silence_us: int = 310,
        one_silence_us: int = 377,
        zero_silence_1_us: int = 220,
        zero_silence_2_us: int = 157,
        frame_gap_us: int = 1500,
        carrier_half_a: int = 12,
        carrier_half_b: int = 13,
    ) -> None:
        self.gpio = gpio
        self.pin = 1 << gpio
        self.timing = IRTiming(
            burst_us=burst_us,
            start_silence_us=start_silence_us,
            one_silence_us=one_silence_us,
            zero_silence_1_us=zero_silence_1_us,
            zero_silence_2_us=zero_silence_2_us,
            frame_gap_us=frame_gap_us,
            carrier_half_a=carrier_half_a,
            carrier_half_b=carrier_half_b,
        )
        self.codec = IRCodec(self.timing)
        self.pi: pigpio.pi | None = None

    def _set_timing(self, field: str, value: int) -> None:
        self.timing = replace(self.timing, **{field: value})
        self.codec.timing = self.timing

    # Compatibility attributes for existing callers that tune the sender.
    burst_us = property(
        lambda self: self.timing.burst_us,
        lambda self, value: self._set_timing("burst_us", value),
    )
    start_silence_us = property(
        lambda self: self.timing.start_silence_us,
        lambda self, value: self._set_timing("start_silence_us", value),
    )
    one_silence_us = property(
        lambda self: self.timing.one_silence_us,
        lambda self, value: self._set_timing("one_silence_us", value),
    )
    zero_silence_1_us = property(
        lambda self: self.timing.zero_silence_1_us,
        lambda self, value: self._set_timing("zero_silence_1_us", value),
    )
    zero_silence_2_us = property(
        lambda self: self.timing.zero_silence_2_us,
        lambda self, value: self._set_timing("zero_silence_2_us", value),
    )
    frame_gap_us = property(
        lambda self: self.timing.frame_gap_us,
        lambda self, value: self._set_timing("frame_gap_us", value),
    )
    carrier_half_a = property(
        lambda self: self.timing.carrier_half_a,
        lambda self, value: self._set_timing("carrier_half_a", value),
    )
    carrier_half_b = property(
        lambda self: self.timing.carrier_half_b,
        lambda self, value: self._set_timing("carrier_half_b", value),
    )

    # Codec conveniences (kept on sender for existing callers).
    def build_frame(self, scan: int):
        return self.codec.build_frame(scan)

    def build_probe_wave(self, lead_us: int, pairs):
        return self.codec.build_probe_wave(lead_us, pairs)

    def key_press_pulses(self, scan: int):
        return self.codec.key_press_pulses(scan)

    def connect(self):
        logger.debug("PCjrIRSender.connect start gpio=%d", self.gpio)
        logger.info("IR: connecting PCjr emulator on GPIO%d", self.gpio)
        self.pi = open_pigpio()
        rc = self.pi.set_mode(self.gpio, pigpio.OUTPUT)
        logger.debug(
            "PCjrIRSender.connect set_mode(%d, OUTPUT) -> %r", self.gpio, rc
        )
        if rc != 0:
            raise RuntimeError(f"set_mode(GPIO{self.gpio}, OUTPUT) failed: {rc}")
        rc = self.pi.write(self.gpio, 0)  # active-high idle = LED off
        logger.debug("PCjrIRSender.connect write(%d, 0) -> %r", self.gpio, rc)
        if rc != 0:
            raise RuntimeError(f"write(GPIO{self.gpio}, 0) failed: {rc}")
        logger.info("IR: ready on GPIO%d", self.gpio)
        return self

    def close(self):
        logger.debug(
            "PCjrIRSender.close gpio=%d active=%r",
            self.gpio, self.pi is not None,
        )
        logger.info("IR: closing PCjr emulator on GPIO%d", self.gpio)
        if self.pi is not None:
            self.pi.write(self.gpio, 0)
            self.pi.stop()
            self.pi = None

    def send_wave(self, pulses) -> None:
        if not pulses:
            raise RuntimeError("empty wave pulse list")
        logger.debug("PCjrIRSender.send_wave pulses=%d", len(pulses))
        assert self.pi is not None
        play_pulses_once(self.pi, self.gpio, list(pulses))

    def send_key_press(self, scan: int) -> None:
        logger.debug("PCjrIRSender.send_key_press scan=0x%02x", scan)
        self.send_wave(self.key_press_pulses(scan))
