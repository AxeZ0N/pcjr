"""PCjr IR keyboard CLI, probe harness, and interactive stdin passthrough."""

from __future__ import annotations

import argparse
import os
import select
import sys
import termios
import time
import tty

from ..ir.codec import ESC_MAP
from ..ir.emulator import PCjrEmulator


def parse_trial_spec(text: str) -> tuple[str, int, list[tuple[int, int]]]:
    """Parse 'label, lead_us, on,off, on,off, ...' into (label, lead, pairs)."""
    fields = [x.strip() for x in text.strip().split(",")]
    if len(fields) < 4 or len(fields) % 2 != 0:
        raise ValueError(
            f"bad trial spec (label,lead,on,off[,on,off...]): {text!r}"
        )
    label = fields[0]
    lead_us = int(fields[1])
    pairs = [
        (int(fields[i]), int(fields[i + 1]))
        for i in range(2, len(fields), 2)
    ]
    return label, lead_us, pairs


def load_trials(path: str) -> list[tuple[str, int, list[tuple[int, int]]]]:
    """Read trial specs from a file. '#' starts a comment; blank lines skipped."""
    trials = []
    with open(path) as fh:
        for line in fh:
            spec = line.split("#", 1)[0].strip()
            if spec:
                trials.append(parse_trial_spec(spec))
    return trials


def interactive_trials() -> list[tuple[str, int, list[tuple[int, int]]]]:
    """Prompt for trial specs until a blank line."""
    print(
        "[harness] trial format: label, lead_us, on,off, on,off, ...",
        flush=True,
    )
    print("[harness] blank line finishes input.", flush=True)
    trials = []
    while True:
        spec = input("trial> ").strip()
        if not spec:
            break
        trials.append(parse_trial_spec(spec))
    return trials


class PCjrTestHarness(PCjrEmulator):
    """Prime once per battery, then one wave per BASIC INPUT release."""

    def __init__(
        self, post_run_wait_s: float = 3.0, chars_per_sec: int = 60
    ) -> None:
        super().__init__(chars_per_sec=chars_per_sec)
        self.post_run_wait_s = post_run_wait_s

    def _send_line(self, text: str) -> None:
        for ch in text:
            self.send_char(ch)

    def run_battery(
        self,
        trials,
        arm_delay_s: float = 0.4,
        cls_wait_s: float = 1.0,
        run_wait_s: float = 4,
    ) -> None:
        print("[harness] send: cls", flush=True)
        self._send_line("cls\n")
        time.sleep(cls_wait_s)

        for label, lead_us, pairs in trials:
            print(
                f"[harness] {label}: run -> enter -> arm {arm_delay_s}s -> "
                f"lead={lead_us}us pairs={pairs}",
                flush=True,
            )
            self._send_line("run\n")
            time.sleep(run_wait_s)
            self._send_line("\n")  # release BASIC INPUT
            time.sleep(arm_delay_s)
            self.send_wave(self.build_probe_wave(lead_us, pairs))
            time.sleep(self.post_run_wait_s)
            print(f"[harness] {label}: done", flush=True)

    def run_suite(
        self,
        trials,
        battery_size: int = 4,
        arm_delay_s: float = 0.4,
        load_delay: float = 6,
    ) -> None:
        n_batches = (len(trials) + battery_size - 1) // battery_size
        for b, i in enumerate(range(0, len(trials), battery_size), 1):
            batch = trials[i:i + battery_size]
            print(
                f"[harness] battery {b}/{n_batches} "
                f"(slots={battery_size}, trials={len(batch)}): "
                f"{[t[0] for t in batch]}",
                flush=True,
            )
            self.run_battery(
                batch, arm_delay_s=arm_delay_s, run_wait_s=load_delay
            )
            if b < n_batches:
                input(
                    f"[harness] transcribed battery {b}? "
                    "press Enter for next battery... "
                )
            else:
                print("[harness] suite complete", flush=True)


def _read_escape_sequence(fd: int) -> bytes:
    seq = b"\x1b"
    while True:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if not ready:
            break
        try:
            b = os.read(fd, 1)
        except OSError:
            break
        if not b:
            break
        seq += b
        if seq in ESC_MAP:
            return seq
        if not any(k.startswith(seq) for k in ESC_MAP):
            break
    return seq


def stdin_passthrough(emu: PCjrEmulator) -> None:
    fd = sys.stdin.fileno()

    if not sys.stdin.isatty():
        data = sys.stdin.buffer.read()
        emu.send_text(data.decode("ascii", errors="replace"))
        return

    print("Begin typing", flush=True)

    old_attrs = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)

        while True:
            ready, _, _ = select.select([fd], [], [], None)
            if not ready:
                continue
            b = os.read(fd, 1)
            if not b:
                break

            if b == b"\x03":
                break
            if b == b"\x02":
                emu.send_ctrl_break()
                continue

            if b == b"\x1b":
                seq = _read_escape_sequence(fd)
                try:
                    emu.send_ansi_escape(seq)
                except KeyError:
                    if seq == b"\x1b":
                        emu.send_char("\x1b")
                continue

            ch = b.decode("ascii", errors="replace")
            if ch:
                emu.send_char(ch)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
        emu.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PCjr stock IR keyboard emulator"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--char", help="send exactly one character")
    group.add_argument("--text", help="send a text payload")
    group.add_argument(
        "--scan", help="send one raw scancode as hex, e.g. 48"
    )
    group.add_argument(
        "--escape", help="send one ANSI escape sequence as hex, e.g. 1b5b41"
    )
    group.add_argument("--cc", action="store_true", help="Send Ctrl+C to PCJr")
    group.add_argument(
        "--reset", action="store_true", help="Send Ctrl+Alt+Del to PCJr"
    )
    group.add_argument(
        "--stdin",
        action="store_true",
        help="stream stdin to the PCJr interactively",
    )
    group.add_argument("--fkey", type=int, help="send F1-F12 (1-12)")
    group.add_argument(
        "--run_test",
        nargs="?",
        const="__interactive__",
        metavar="FILE",
        help="probe battery: FILE, interactive if bare, --spec for one trial",
    )

    parser.add_argument(
        "--spec",
        help="single trial spec: label,lead,on,off[,on,off...]",
    )
    parser.add_argument(
        "--arm", type=float, default=0.4,
        help="arming delay after Enter (s)",
    )
    parser.add_argument(
        "--post", type=float, default=3.0,
        help="post-run wait for BASIC dump (s)",
    )
    parser.add_argument(
        "--battery", type=int, default=4,
        help="trials per RUN (must match BASIC)",
    )
    parser.add_argument(
        "--cps", type=int, default=60,
        help="characters per second throttle",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.run_test is not None:
        harness = PCjrTestHarness(
            post_run_wait_s=args.post, chars_per_sec=args.cps
        )

        harness.connect()
        try:
            if args.run_test == "__interactive__":
                trials = (
                    [parse_trial_spec(args.spec)]
                    if args.spec
                    else interactive_trials()
                )
            else:
                trials = load_trials(args.run_test)

            if not trials:
                raise SystemExit("no trials loaded")

            harness.run_suite(
                trials,
                battery_size=args.battery,
                arm_delay_s=args.arm,
            )
        finally:
            harness.close()
        return 0

    emu = PCjrEmulator(chars_per_sec=args.cps)
    emu.connect()
    try:
        if args.stdin:
            stdin_passthrough(emu)
            return 0
        if args.char is not None:
            if len(args.char) != 1:
                raise SystemExit("--char expects exactly one character")
            emu.send_char(args.char)
        elif args.scan is not None:
            emu.send_key_press(int(args.scan, 16))
        elif args.escape is not None:
            emu.send_ansi_escape(bytes.fromhex(args.escape))
        elif args.cc:
            emu.send_ctrl_break()
        elif args.reset:
            emu.send_reset()
        elif args.fkey is not None:
            emu.send_fkey(args.fkey)
        else:
            emu.send_text(args.text)
    finally:
        emu.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
