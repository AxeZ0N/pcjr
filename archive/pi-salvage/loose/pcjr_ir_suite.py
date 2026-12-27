#!/usr/bin/env python3
"""
PCjr IR test suite - updated terminology.

One file contains both the IR sender base class and the test
orchestrator. Add a new test by writing a function that accepts
`tx` (a connected PCjrIRSender) and adding it to TESTS.

Terminology:
  frame            start bit + 8 data bits + parity + trailing frame gap
  frame_gap_us     silence appended after EVERY frame (was inter_byte_gap)
  make_break_delay_us  extra silence between make frame and break frame
                   (was make_break_gap_us). Default 0.
  key_gap_us       silence after a complete make+break key press before
                   the next key press starts (was char gap). Default 30000.

Known-good defaults:
  frame_gap_us = 1500     safe phase floor, do NOT go below 1000
  make_break_delay_us = 0
  key_gap_us = 30000      safe host-drain floor under RXTEST.BAS
  parity = odd            even also works, none does NOT work
"""

import sys
import os
import time
import tty
import termios

import pigpio

# ----------------------------------------------------------------------
# Scan code tables
# ----------------------------------------------------------------------
SCAN = {
    'a': 0x1E, 'b': 0x30, 'c': 0x2E, 'd': 0x20, 'e': 0x12, 'f': 0x21,
    'g': 0x22, 'h': 0x23, 'i': 0x17, 'j': 0x24, 'k': 0x25, 'l': 0x26,
    'm': 0x32, 'n': 0x31, 'o': 0x18, 'p': 0x19, 'q': 0x10, 'r': 0x13,
    's': 0x1F, 't': 0x14, 'u': 0x16, 'v': 0x2F, 'w': 0x11, 'x': 0x2D,
    'y': 0x15, 'z': 0x2C,
    '0': 0x0B, '1': 0x02, '2': 0x03, '3': 0x04, '4': 0x05, '5': 0x06,
    '6': 0x07, '7': 0x08, '8': 0x09, '9': 0x0A,
    ' ': 0x39, '-': 0x0C, '=': 0x0D, '[': 0x1A, ']': 0x1B, ';': 0x27,
    "'": 0x28, '`': 0x29, '\\': 0x2B, ',': 0x33, '.': 0x34, '/': 0x35,
    '\n': 0x1C, '\r': 0x1C, '\t': 0x0F, '\b': 0x0E, '\x1b': 0x01,
    '\x7f': 0x0E,
}

SHIFT = {
    '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7',
    '*': '8', '(': '9', ')': '0', '_': '-', '+': '=', '{': '[', '}': ']',
    ':': ';', '"': "'", '~': '`', '<': ',', '>': '.', '?': '/', '|': '\\',
}

SHIFT_SCAN = 0x2A


# ----------------------------------------------------------------------
# Base sender
# ----------------------------------------------------------------------
class PCjrIRSender:
    def __init__(self, gpio=2, active_high=True,
                 burst_us=62,
                 start_silence_us=310,
                 one_silence_us=377,
                 zero_silence_1_us=220,
                 zero_silence_2_us=157,
                 frame_gap_us=1500,
                 make_break_delay_us=0,
                 key_gap_us=30000,
                 parity='odd',
                 carrier_half_a=12, carrier_half_b=13):
        self.gpio = gpio
        self.pin = 1 << gpio
        self.active_high = active_high
        self.burst_us = burst_us
        self.start_silence_us = start_silence_us
        self.one_silence_us = one_silence_us
        self.zero_silence_1_us = zero_silence_1_us
        self.zero_silence_2_us = zero_silence_2_us
        self.frame_gap_us = frame_gap_us
        self.make_break_delay_us = make_break_delay_us
        self.key_gap_us = key_gap_us
        self.parity = parity.lower()
        self.carrier_half_a = carrier_half_a
        self.carrier_half_b = carrier_half_b
        self.pi = None
        self.idle_level = 0
        self.on_level = 1

    # ---------------- connection ----------------
    def connect(self):
        self.pi = pigpio.pi()
        if not self.pi.connected:
            raise RuntimeError("pigpiod not running; run: sudo pigpiod")
        self.pi.set_mode(self.gpio, pigpio.OUTPUT)
        self.idle_level = 0 if self.active_high else 1
        self.on_level = 1 if self.active_high else 0
        self.pi.write(self.gpio, self.idle_level)
        return self

    def close(self):
        if self.pi is not None:
            self.pi.write(self.gpio, self.idle_level)
            self.pi.stop()
            self.pi = None

    def set_params(self, **kwargs):
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
            else:
                raise AttributeError(f"Unknown parameter: {key}")

    # ---------------- pulses ----------------
    def _idle_pulse(self, us):
        if self.active_high:
            return pigpio.pulse(0, self.pin, us)
        else:
            return pigpio.pulse(self.pin, 0, us)

    def _led_on_pulse(self, us):
        if self.active_high:
            return pigpio.pulse(self.pin, 0, us)
        else:
            return pigpio.pulse(0, self.pin, us)

    def _silence(self, us):
        return [self._idle_pulse(us)]

    def _burst(self):
        pulses = []
        on = False
        remaining = self.burst_us
        half = self.carrier_half_a
        while remaining > 0:
            d = min(half, remaining)
            if on:
                pulses.append(self._led_on_pulse(d))
            else:
                pulses.append(self._idle_pulse(d))
            remaining -= d
            on = not on
            half = self.carrier_half_b if half == self.carrier_half_a \
                else self.carrier_half_a
        return pulses

    # ---------------- frames ----------------
    def build_frame(self, scan):
        """One complete IR frame, including the trailing frame gap."""
        p = []
        p += self._burst()
        p += self._silence(self.start_silence_us)

        ones = 0
        for bit in range(8):
            if (scan >> bit) & 1:
                p += self._burst()
                p += self._silence(self.one_silence_us)
                ones += 1
            else:
                p += self._silence(self.zero_silence_1_us)
                p += self._burst()
                p += self._silence(self.zero_silence_2_us)

        if self.parity != 'none':
            if self.parity == 'odd':
                parity_bit = 0 if (ones & 1) else 1
            else:
                parity_bit = 1 if (ones & 1) else 0

            if parity_bit == 0:
                p += self._silence(self.zero_silence_1_us)
                p += self._burst()
                p += self._silence(self.zero_silence_2_us)
            else:
                p += self._burst()
                p += self._silence(self.one_silence_us)

        p += self._silence(self.frame_gap_us)
        return p

    def key_press_pulses(self, scan):
        """make frame + optional make/break delay + break frame."""
        p = []
        p += self.build_frame(scan)
        if self.make_break_delay_us > 0:
            p += self._silence(self.make_break_delay_us)
        p += self.build_frame(scan | 0x80)
        return p

    # ---------------- sending ----------------
    def send_wave(self, pulses):
        if not pulses:
            raise RuntimeError("empty wave pulse list")
        self.pi.wave_clear()
        added = self.pi.wave_add_generic(pulses)
        if added <= 0:
            raise RuntimeError(f"wave_add_generic failed: {added}")
        wid = self.pi.wave_create()
        if wid < 0:
            raise RuntimeError(f"wave_create failed: {wid}")
        self.pi.wave_send_once(wid)
        while self.pi.wave_tx_busy():
            time.sleep(0.005)
        self.pi.wave_delete(wid)

    def send_key_press(self, scan):
        """Send one complete make+break key press."""
        self.send_wave(self.key_press_pulses(scan))

    def send_char(self, ch):
        """Send one character using full make+break, Shift handled."""
        if ch in SCAN:
            self.send_key_press(SCAN[ch])
        elif ch.isupper() and ch.lower() in SCAN:
            pulses = []
            pulses += self.build_frame(SHIFT_SCAN)               # Shift make
            pulses += self.key_press_pulses(SCAN[ch.lower()])    # key make+break
            pulses += self.build_frame(SHIFT_SCAN | 0x80)        # Shift break
            self.send_wave(pulses)
        elif ch in SHIFT and SHIFT[ch] in SCAN:
            pulses = []
            pulses += self.build_frame(SHIFT_SCAN)
            pulses += self.key_press_pulses(SCAN[SHIFT[ch]])
            pulses += self.build_frame(SHIFT_SCAN | 0x80)
            self.send_wave(pulses)
        else:
            raise ValueError(f"No scan code mapping for character: {ch!r}")

    def send_text(self, text):
        """Send text using full make+break and key_gap_us between keys."""
        for ch in text:
            self.send_char(ch)
            if self.key_gap_us > 0:
                time.sleep(self.key_gap_us / 1_000_000.0)

    def send_text_stateful(self, text):
        """Send text using stateful make/break handling.

        A key that is already down is broken before it is pressed
        again. Shift is held across shifted runs. All final breaks
        are emitted at the end. This can reduce frame count for
        distinct keys, but repeated keys still need break+make.
        """
        pulses = []
        shift_down = False
        down_keys = set()

        for ch in text:
            if ch in SCAN:
                needs_shift = False
                key_scan = SCAN[ch]
            elif ch.isupper() and ch.lower() in SCAN:
                needs_shift = True
                key_scan = SCAN[ch.lower()]
            elif ch in SHIFT and SHIFT[ch] in SCAN:
                needs_shift = True
                key_scan = SCAN[SHIFT[ch]]
            else:
                raise ValueError(f"No scan code mapping for character: {ch!r}")

            if needs_shift and not shift_down:
                pulses += self.build_frame(SHIFT_SCAN)
                shift_down = True
            elif not needs_shift and shift_down:
                pulses += self.build_frame(SHIFT_SCAN | 0x80)
                shift_down = False

            if key_scan in down_keys:
                pulses += self.build_frame(key_scan | 0x80)      # break old
            pulses += self.build_frame(key_scan)                 # make
            down_keys.add(key_scan)

        for scan in sorted(down_keys):
            pulses += self.build_frame(scan | 0x80)
        if shift_down:
            pulses += self.build_frame(SHIFT_SCAN | 0x80)

        self.send_wave(pulses)


# ----------------------------------------------------------------------
# Test helpers
# ----------------------------------------------------------------------
PRIME_CHAR = 'p'
TERMINATOR_CHAR = '['
PRIME_DELAY = 0.25
TERMINATOR_DELAY = 1.0


def prime(tx):
    """Send the RXTEST.BAS priming key."""
    tx.send_char(PRIME_CHAR)
    time.sleep(PRIME_DELAY)


def terminate(tx):
    """Send the RXTEST.BAS terminator character."""
    time.sleep(0.1)
    tx.send_char(TERMINATOR_CHAR)
    time.sleep(TERMINATOR_DELAY)


# ----------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------
def test_key_gap_sweep(tx):
    print("=" * 60)
    print("Key gap sweep")
    print("=" * 60)
    print("Fixed frame_gap=1500us, make_break_delay=0.")
    print("Full make+break, separate wave per character.")
    print("Finds minimum safe key_gap_us for RXTEST.BAS.")

    tx.frame_gap_us = 1500
    tx.make_break_delay_us = 0

    payloads = [
        ("distinct", "abcdefghijklmnopqrstuvwxyz"),
        ("repeated", "hhhhhhhhhhhhhhhhhhhh"),
    ]
    gaps = [30000, 20000, 15000, 10000, 8000,
            5000, 3000, 2000, 1000, 0]

    for name, text in payloads:
        ascii_sum = sum(ord(c) for c in text)
        print(f"\n=== {name}: {text!r} ===")
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")

        for gap in gaps:
            print(f"\n--- key_gap_us={gap} ---")
            tx.key_gap_us = gap
            prime(tx)
            tx.send_text(text)
            print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
            terminate(tx)


def test_frame_gap_sweep(tx):
    print("=" * 60)
    print("Frame gap sweep")
    print("=" * 60)
    print("Safe key_gap=30000us, make_break_delay=0.")
    print("Sweeps frame_gap_us; 5 runs per value.")

    tx.key_gap_us = 30000
    tx.make_break_delay_us = 0

    payloads = [
        ("distinct", "abcdefgh"),
        ("repeated", "hhhhhhhh"),
    ]
    gaps = [1000, 1200, 1500]

    for name, text in payloads:
        ascii_sum = sum(ord(c) for c in text)
        print(f"\n=== {name}: {text!r} ===")
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")

        for gap in gaps:
            tx.frame_gap_us = gap
            for run in range(20):
                print(f"\n--- frame_gap_us={gap}, run {run+1}/5 ---")
                prime(tx)
                tx.send_text(text)
                print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
                terminate(tx)


def test_length_differential(tx):
    print("=" * 60)
    print("Length differential")
    print("=" * 60)
    print("Fixed frame_gap=1500us, key_gap=30000us.")
    print("Finds any length-dependent failure beyond phase.")

    tx.frame_gap_us = 1500
    tx.key_gap_us = 30000

    for n in [8, 16, 24, 32, 48, 64]:
        text = "abcdefgh" * (n // 8)
        ascii_sum = sum(ord(c) for c in text)
        print(f"\n--- length={n} ---")
        prime(tx)
        tx.send_text(text)
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
        terminate(tx)


def test_stateful_send(tx):
    print("=" * 60)
    print("Stateful send")
    print("=" * 60)
    print("Make-only for distinct keys, break+make for repeats.")
    print("WARNING: repeated keys may still auto-repeat or beep.")
    print("If PCjr hangs, cold power-cycle.")

    tx.frame_gap_us = 1500

    payloads = [
        "abcdefghijklmnopqrstuvwxyz",
        "hhhhhhhhhhhhhhhhhhhh",
        "The Quick Brown Fox",
    ]

    for text in payloads:
        ascii_sum = sum(ord(c) for c in text)
        print(f"\nText: {text!r}")
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
        prime(tx)
        tx.send_text_stateful(text)
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
        terminate(tx)


def test_passthrough(tx):
    print("=" * 60)
    print("Passthrough terminal")
    print("=" * 60)
    print("Do NOT run RXTEST.BAS. Be at a normal PCjr text screen.")
    print("Type characters; Ctrl+C to exit.")

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            ch = os.read(fd, 1)
            if not ch:
                break
            if ch[0] == 3:
                break
            try:
                tx.send_char(ch.decode('latin-1'))
            except ValueError:
                pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        print("\nExited passthrough.")

def test_rollover_limit(tx):
    print("=" * 60)
    print("Keyboard rollover limit")
    print("=" * 60)
    print("Sends N make-only distinct keys, then all breaks.")
    print("If the PCjr supports only K simultaneous down keys,")
    print("COUNT will be less than N when N > K.")

    tx.frame_gap_us = 1500

    letters = "abcdefghijklmnop"
    counts = [16, 17, 18, 19, 20 ,21, 22, 23, 24, 25]

    for n in counts:
        text = letters[:n]
        ascii_sum = sum(ord(c) for c in text)
        pulses = []

        # All makes first: keys held simultaneously
        for ch in text:
            pulses += tx.build_frame(SCAN[ch])

        # Then all breaks
        for ch in text:
            pulses += tx.build_frame(SCAN[ch] | 0x80)

        print(f"\n--- N={n} simultaneous keys ---")
        print(f"Text: {text!r}")
        print(f"Expected: COUNT={n}, CHECKSUM={ascii_sum}, 1")
        prime(tx)
        tx.send_wave(pulses)
        print(f"Expected: COUNT={n}, CHECKSUM={ascii_sum}, 1")
        terminate(tx)

def test_make_only_paced(tx):
    print("=" * 60)
    print("Make-only paced")
    print("=" * 60)
    print("Sends make-only keys with per-key sleep, then all breaks.")
    print("If COUNT exceeds 16, the earlier hard stop was the")
    print("BIOS keyboard buffer filling, not rollover.")

    tx.frame_gap_us = 1500
    text = "abcdefghijklmnopqrstuvwxyz"
    ascii_sum = sum(ord(c) for c in text)
    gaps = [30000, 10000, 5000, 2000, 1000, 0]

    for gap in gaps:
        print(f"\n--- key_gap_us={gap} ---")
        prime(tx)

        for ch in text:
            tx.send_wave(tx.build_frame(SCAN[ch]))   # make only
            if gap > 0:
                time.sleep(gap / 1_000_000.0)

        # Release all keys
        for ch in text:
            tx.send_wave(tx.build_frame(SCAN[ch] | 0x80))

        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
        terminate(tx)

def test_carrier_sweep(tx):
    print("=" * 60)
    print("Carrier frequency sweep")
    print("=" * 60)
    print("Varies the 40 kHz carrier half-periods.")
    print("All other timings fixed at known-good values.")

    tx.frame_gap_us = 1500
    tx.key_gap_us = 30000

    pairs = [
        (10, 11),   # ~45.5 kHz
        (11, 12),   # ~41.7 kHz
        (12, 13),   # ~40.0 kHz  (nominal)
        (13, 14),   # ~38.5 kHz
        (14, 15),   # ~37.0 kHz
    ]

    text = "abcdefgh"
    ascii_sum = sum(ord(c) for c in text)

    for a, b in pairs:
        print(f"\n--- carrier_half: {a}/{b} us ---")
        tx.set_params(carrier_half_a=a, carrier_half_b=b)
        prime(tx)
        tx.send_text(text)
        print(f"Expected: COUNT={len(text)}, CHECKSUM={ascii_sum}, 1")
        terminate(tx)

    # restore nominal carrier
    tx.set_params(carrier_half_a=12, carrier_half_b=13)

# ----------------------------------------------------------------------
# Orchestrator
# ----------------------------------------------------------------------
TESTS = {
    "1": ("Key gap sweep", test_key_gap_sweep),
    "2": ("Frame gap sweep", test_frame_gap_sweep),
    "3": ("Length differential", test_length_differential),
    "4": ("Stateful send", test_stateful_send),
    "5": ("Passthrough terminal", test_passthrough),
    "6": ("Rollover limit", test_rollover_limit),
    "7": ("Carrier frequency sweep", test_carrier_sweep),
    "8": ("Make-only paced", test_make_only_paced),
}


def main():
    while True:
        print("\n" + "=" * 60)
        print("PCjr IR test orchestrator")
        print("=" * 60)
        for key, (name, _) in TESTS.items():
            print(f"  {key}. {name}")
        print("  0. Exit")
        choice = input("Choose test: ").strip()

        if choice == "0":
            break
        if choice not in TESTS:
            print("Invalid choice.")
            continue

        name, test_fn = TESTS[choice]
        print(f"\nStarting: {name}")
        input("Ensure RXTEST.BAS is running (except passthrough), "
              "then press Enter... ")

        tx = PCjrIRSender()
        tx.connect()
        try:
            test_fn(tx)
        finally:
            tx.close()


if __name__ == "__main__":
    main()
