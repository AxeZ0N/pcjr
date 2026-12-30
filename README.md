# pcjr

Host-side Python tooling and hardware notes for the IBM PCjr (4860/4861):

- **IR keyboard link** — PC/XT set-1 scancodes framed as 40 kHz biphase
  Manchester pulses, sent from a Raspberry Pi over GPIO (pigpio) or an
  ATmega2560 IR bridge.
- **Cassette I/O** — PCjr BASIC cassette framing, CRC, FSK modem, live
  capture/load orchestration, and raw tick-log inspection.
- **Research archive** — hardware/electrical reports, protocol facts,
  session journals, reference notes, BASIC probe programs, firmware, and
  Pi-only salvage files kept alongside the code.

## Layout

Dependency direction is strictly upward and enforced by
`tests/test_architecture.py`:

```
pcjr.waveform   pulse types, raw tick-log I/O, pigpio capture/play backend
pcjr.ir         IR codec (scancodes/frames), sender, keyboard emulator
pcjr.cassette   wire framing, blocks, CRC, FSK modem, transport, inspect
pcjr.session    prompts, waits, composite save/load operations
pcjr.cli        thin command-line wrappers
pcjr.apps       legacy IR CLI, probe harness, stdin passthrough
```

Top-level paths:

- `pcjr/` — installable Python package.
- `tests/` — fixture-driven unit tests (`tests/fixtures/`).
- `firmware/pcjr_ir_bridge/` — ATmega2560 IR bridge sketch and headers.
- `docs/research/` — IR and cassette engineering notes, anchors, journals.
- `examples/` — BASIC programs and small host scripts.
- `archive/pi-salvage/` — unique files recovered from the Raspberry Pi;
  full raw captures remain in the consolidation backup workspace.

## Install

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

Python 3.11+. Runtime dependencies: `bitstring`, `construct`, `pigpio`.
`pigpio` is only needed when talking to a live Pi daemon; pure framing and
codec code is importable/testable without a running `pigpiod`.

## Usage

For live hardware work on the PCjr control box—SSH access, IR typing,
cassette loading, and failure recovery—see
[`docs/research/pcjrduino-command-guide.md`](docs/research/pcjrduino-command-guide.md).

Cassette tools (installed as `pcjr-cassio`):

```bash
pcjr-cassio save --help       # live capture or replay a .raw tick log
pcjr-cassio load --help       # encode a BASIC file to FSK blocks
pcjr-cassio load SCREEN.BIN --binary --seg B800 --offset 0
```

`--binary` sends a memory image with `BLOAD`. `--seg` is hexadecimal and
`--offset` is decimal; both are required with `--binary`.

A quick raw-capture summary is available in Python:

```python
from pathlib import Path
from pcjr.cassette.inspect import render_raw

print(render_raw(Path("capture.raw").read_text()))
```

IR keyboard tooling (installed as `pcjr-ir`):

```bash
pcjr-ir --char h              # send one character
pcjr-ir --text "Hello!"       # send text
pcjr-ir --scan 48             # send raw set-1 scancode (hex)
pcjr-ir --stdin               # interactive stdin passthrough
```

IR commands need `pigpiod` running on the Pi and the LED on the configured
GPIO pin. See `pcjr/apps/ir.py` for the full option list.

## Tests

```bash
python -m pytest -q
```

The suite runs without hardware; pigpio calls are faked.

## Research notes

- `docs/research/README.md` — index of cassette and IR documents.
- `docs/research/pcjrduino-command-guide.md` — live control-box commands,
  SSH quoting, and known connection/recovery issues.
- `docs/research/cassette/` — cassette I/O engineering report, source
  directory, trailer deep-dive, facts, roadmap, fixture manifest, sessions.
- `docs/research/ir/` — IR lab facts, protocol/ASCII anchors, journals.
- `docs/research/ir-kb/` — bridge protocol, devlog, lessons, handoff,
  hardware BOM/pinmap, references.

## License

MIT — see `LICENSE`.
