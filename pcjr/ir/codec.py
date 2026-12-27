"""PCjr stock IR keyboard codec: scan tables and pulse frame generation.

The PCjr keyboard uses 40 kHz biphase-mark-ish frames. Pulses are generic
``(level, duration_us)`` tuples; no pigpio types in this module.
"""

from __future__ import annotations

from dataclasses import dataclass

# Verified scan tables
SCAN = {
    "a": 0x1E, "b": 0x30, "c": 0x2E, "d": 0x20, "e": 0x12,
    "f": 0x21, "g": 0x22, "h": 0x23, "i": 0x17, "j": 0x24,
    "k": 0x25, "l": 0x26, "m": 0x32, "n": 0x31, "o": 0x18,
    "p": 0x19, "q": 0x10, "r": 0x13, "s": 0x1F, "t": 0x14,
    "u": 0x16, "v": 0x2F, "w": 0x11, "x": 0x2D, "y": 0x15,
    "z": 0x2C,
    "0": 0x0B, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05,
    "5": 0x06, "6": 0x07, "7": 0x08, "8": 0x09, "9": 0x0A,
    " ": 0x39, "-": 0x0C, "=": 0x0D, "[": 0x1A, "]": 0x1B,
    ";": 0x27, "'": 0x28, "`": 0x29, "\\": 0x2B, ",": 0x33,
    ".": 0x34, "/": 0x35, "\n": 0x1C, "\r": 0x1C, "\t": 0x0F,
    "\b": 0x0E, "\x1b": 0x01, "\x7f": 0x0E,  # backspace (DEL)
}

SHIFT = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5",
    "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "+": "=", "{": "[", "}": "]", ":": ";",
    '"': "'", "~": "`", "<": ",", ">": ".", "?": "/",
    "|": "\\",
}

FKEY_SCANCODES = {
    1: 0x02, 2: 0x03, 3: 0x04, 4: 0x05, 5: 0x06, 6: 0x07,
    7: 0x08, 8: 0x09, 9: 0x0A, 10: 0x0B, 11: 0x57, 12: 0x58,
}

ESC_FKEY_MAP = {
    b"\x1bOP": 1, b"\x1bOQ": 2, b"\x1bOR": 3, b"\x1bOS": 4,
    b"\x1b[15~": 5, b"\x1b[17~": 6, b"\x1b[18~": 7,
    b"\x1b[19~": 8, b"\x1b[20~": 9, b"\x1b[21~": 10,
    b"\x1b[23~": 11, b"\x1b[24~": 12,
}

ESC_MAP = {
    b"\x1b[A": 0x48, b"\x1b[B": 0x50, b"\x1b[C": 0x4D,
    b"\x1b[D": 0x4B, b"\x1bOA": 0x48, b"\x1bOB": 0x50,
    b"\x1bOC": 0x4D, b"\x1bOD": 0x4B, b"\x1b[H": 0x47,
    b"\x1b[F": 0x4F, b"\x1b[5~": 0x49, b"\x1b[6~": 0x51,
    b"\x1b[2~": 0x52, b"\x1b[3~": 0x53, b"\x1bOP": 0x3B,
    b"\x1bOQ": 0x3C, b"\x1bOR": 0x3D, b"\x1bOS": 0x3E,
    b"\x1b[15~": 0x3F, b"\x1b[17~": 0x40, b"\x1b[18~": 0x41,
    b"\x1b[19~": 0x42, b"\x1b[20~": 0x43, b"\x1b[21~": 0x44,
    b"\x1b[23~": 0x57, b"\x1b[24~": 0x58,
}

SHIFT_SCAN = 0x2A
FN_SCAN = 0x54


@dataclass(frozen=True)
class IRTiming:
    burst_us: int = 62
    start_silence_us: int = 310
    one_silence_us: int = 377
    zero_silence_1_us: int = 220
    zero_silence_2_us: int = 157
    frame_gap_us: int = 1500
    carrier_half_a: int = 12
    carrier_half_b: int = 13


Pulse = tuple[int, int]


class IRCodec:
    """Build PCjr IR pulse trains from scan codes."""

    def __init__(self, timing: IRTiming | None = None) -> None:
        self.timing = timing or IRTiming()

    def idle_pulse(self, us: int) -> Pulse:
        return (0, us)

    def led_on_pulse(self, us: int) -> Pulse:
        return (1, us)

    def silence(self, us: int) -> list[Pulse]:
        return [self.idle_pulse(us)]

    def burst_for(self, us: int) -> list[Pulse]:
        """40 kHz carrier for `us` microseconds; starts with idle-low half."""
        pulses: list[Pulse] = []
        on = False
        remaining = us
        half = self.timing.carrier_half_a
        while remaining > 0:
            duration = min(half, remaining)
            pulses.append(
                self.led_on_pulse(duration) if on else self.idle_pulse(duration)
            )
            remaining -= duration
            on = not on
            half = (
                self.timing.carrier_half_b
                if half == self.timing.carrier_half_a
                else self.timing.carrier_half_a
            )
        return pulses

    def burst(self) -> list[Pulse]:
        return self.burst_for(self.timing.burst_us)

    def build_frame(self, scan: int) -> list[Pulse]:
        """start + 8 data bits (LSB first) + odd parity + frame gap."""
        t = self.timing
        p: list[Pulse] = []
        p += self.burst()
        p += self.silence(t.start_silence_us)

        ones = 0
        for bit in range(8):
            if (scan >> bit) & 1:
                p += self.burst()
                p += self.silence(t.one_silence_us)
                ones += 1
            else:
                p += self.silence(t.zero_silence_1_us)
                p += self.burst()
                p += self.silence(t.zero_silence_2_us)

        parity_bit = 0 if (ones & 1) else 1
        if parity_bit == 0:
            p += self.silence(t.zero_silence_1_us)
            p += self.burst()
            p += self.silence(t.zero_silence_2_us)
        else:
            p += self.burst()
            p += self.silence(t.one_silence_us)

        p += self.silence(t.frame_gap_us)
        return p

    def build_probe_wave(
        self, lead_us: int, pairs: list[tuple[int, int]]
    ) -> list[Pulse]:
        """Custom stimulus: lead silence, then (burst_us, off_us) segments."""
        p: list[Pulse] = []
        if lead_us > 0:
            p += self.silence(lead_us)
        for on_us, off_us in pairs:
            if on_us > 0:
                p += self.burst_for(on_us)
            if off_us > 0:
                p += self.silence(off_us)
        return p

    def key_press_pulses(self, scan: int) -> list[Pulse]:
        """Make frame + break frame (bit 7 set)."""
        return self.build_frame(scan) + self.build_frame(scan | 0x80)
