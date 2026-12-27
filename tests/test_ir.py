"""Tests for the PCjr IR codec, sender timing, emulator, and app harness."""

from __future__ import annotations

import pytest

from pcjr.apps.ir import (
    build_parser,
    load_trials,
    parse_trial_spec,
)
from pcjr.ir.codec import (
    ESC_MAP,
    FKEY_SCANCODES,
    FN_SCAN,
    SCAN,
    SHIFT,
    SHIFT_SCAN,
    IRCodec,
    IRTiming,
)
from pcjr.ir.emulator import PCjrEmulator
from pcjr.ir.sender import PCjrIRSender


def test_carrier_burst() -> None:
    codec = IRCodec()
    burst = codec.burst_for(62)
    assert burst == [
        (0, 12), (1, 13), (0, 12), (1, 13), (0, 12),
    ]
    assert sum(duration for _, duration in burst) == 62
    assert codec.build_probe_wave(0, [(62, 100), (200, 50)]) == (
        burst + [(0, 100)] + codec.burst_for(200) + [(0, 50)]
    )


def test_build_frame_zero() -> None:
    codec = IRCodec()
    frame = codec.build_frame(0x00)
    assert len(frame) == 69
    assert sum(duration for _, duration in frame) == 5823
    assert frame[-1] == (0, 1500)


def test_build_frame_all_ones() -> None:
    codec = IRCodec(timing=IRTiming(frame_gap_us=2000))
    frame = codec.build_frame(0xFF)
    assert len(frame) == 61
    assert sum(duration for _, duration in frame) == 6323
    assert frame[-1] == (0, 2000)
    assert codec.key_press_pulses(0x1E) == (
        codec.build_frame(0x1E) + codec.build_frame(0x9E)
    )


def test_sender_timing_properties_update_codec() -> None:
    sender = PCjrIRSender()
    sender.frame_gap_us = 2100
    sender.burst_us = 80
    assert sender.timing.frame_gap_us == 2100
    assert sender.timing.burst_us == 80
    assert sender.codec.timing is sender.timing
    assert sender.build_frame(0)[-1] == (0, 2100)


class _RecordingEmulator(PCjrEmulator):
    def __init__(self) -> None:
        super().__init__(chars_per_sec=60)
        self.char_interval_s = 0.0
        self.waves: list[list[tuple[int, int]]] = []

    def send_wave(self, pulses) -> None:
        self.waves.append(list(pulses))


def test_emulator_sends_direct_and_shifted_chars() -> None:
    codec = IRCodec()
    emu = _RecordingEmulator()

    emu.send_char("a")
    assert emu.waves[-1] == codec.key_press_pulses(SCAN["a"])

    emu.send_char("A")
    assert emu.waves[-1] == (
        codec.build_frame(SHIFT_SCAN)
        + codec.key_press_pulses(SCAN["a"])
        + codec.build_frame(SHIFT_SCAN | 0x80)
    )

    emu.send_char("!")
    assert emu.waves[-1] == (
        codec.build_frame(SHIFT_SCAN)
        + codec.key_press_pulses(SCAN[SHIFT["!"]])
        + codec.build_frame(SHIFT_SCAN | 0x80)
    )

    with pytest.raises(ValueError):
        emu.send_char("é")


def test_emulator_commands_and_function_keys() -> None:
    codec = IRCodec()
    emu = _RecordingEmulator()

    emu.send_fkey(1)
    assert emu.waves[-1] == (
        codec.build_frame(FN_SCAN)
        + codec.key_press_pulses(FKEY_SCANCODES[1])
        + codec.build_frame(FN_SCAN | 0x80)
    )

    emu.send_fkey(11)
    assert emu.waves[-1] == codec.key_press_pulses(FKEY_SCANCODES[11])

    emu.send_ctrl_break()
    assert emu.waves[-1] == (
        codec.build_frame(FN_SCAN)
        + codec.key_press_pulses(SCAN["b"])
        + codec.build_frame(FN_SCAN | 0x80)
    )

    emu.send_reset()
    combo = [0x1D, 0x38, 0x53]
    expected = []
    for scan in combo:
        expected += codec.build_frame(scan)
    for scan in combo:
        expected += codec.build_frame(scan | 0x80)
    assert emu.waves[-1] == expected

    with pytest.raises(ValueError):
        emu.send_fkey(13)


def test_emulator_ansi_mapping() -> None:
    emu = _RecordingEmulator()
    emu.send_ansi_escape(b"\x1b[A")
    assert emu.waves[-1] == emu.key_press_pulses(ESC_MAP[b"\x1b[A"])
    emu.send_ansi_escape("\x1bOP")
    assert emu.waves[-1] == (
        emu.build_frame(FN_SCAN)
        + emu.key_press_pulses(FKEY_SCANCODES[1])
        + emu.build_frame(FN_SCAN | 0x80)
    )
    with pytest.raises(KeyError):
        emu.send_ansi_escape(b"\x1b[999~")


def test_testing_macro_restores_frame_gap(monkeypatch) -> None:
    emu = _RecordingEmulator()
    monkeypatch.setattr("pcjr.ir.emulator.time.sleep", lambda _: None)
    emu.testing_macro(0x1E, 0.5, 10_000)
    assert emu.frame_gap_us == 1500
    assert len(emu.waves) == 2
    assert emu.waves[1][-1] == (0, 10_000)


def test_trial_spec_parsing_and_loading(tmp_path) -> None:
    assert parse_trial_spec("t1, 0, 62,100, 200,50") == (
        "t1", 0, [(62, 100), (200, 50)],
    )
    with pytest.raises(ValueError):
        parse_trial_spec("t1, 0, 62")

    path = tmp_path / "trials.txt"
    path.write_text("# comment\n\nt1,0,62,100 # inline\nt2, 310, 62,100\n")
    assert load_trials(str(path)) == [
        ("t1", 0, [(62, 100)]),
        ("t2", 310, [(62, 100)]),
    ]


def test_ir_app_parser_options() -> None:
    parser = build_parser()
    args = parser.parse_args(["--run_test", "trials.txt", "--cps", "40"])
    assert args.run_test == "trials.txt"
    assert args.cps == 40
    assert parser.parse_args(["--text", "hi"]).text == "hi"
    with pytest.raises(SystemExit):
        parser.parse_args([])
