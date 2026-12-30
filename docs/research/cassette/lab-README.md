# PCjr Cassette Lab

Raspberry Pi <-> IBM PCjr cassette I/O. Active CLI work lives in `cassio/`; legacy single-block scripts live in `archive/` and are the only consumers of `golden/*`.

For current control-box SSH access, `pcjr-ir`/`pcjr-cassio` invocations, and recovery from a stuck PCjr, see [`../pcjrduino-command-guide.md`](../pcjrduino-command-guide.md).

- Active suite: `cassio/` at `614614a` (202 OK, 4 skipped) — see `cassio/README.md`, `cassio/PLAN.md`, and `ROADMAP.md`.
- Active fixture evidence: `fixtures/` (exclusively for `cassio`; any overlap with `golden/*` is coincidental) — see `fixtures/README.md` and `fixtures/MANIFEST.md`.
- Churning / scratch captures: `a_b_tests/`.
- Personal run log: `update.txt` (not consolidated here; kept as your own log).

## Repository Map

| Path | What it does |
|---|---|
| `archive/encoder.py` | Legacy text container -> two hex waveform blocks (header + data). |
| `archive/load.py` | Legacy loader: replays a two-line `.hex` file into the PCjr on GPIO 4. |
| `archive/decoder.py` | Legacy edge capture (`.raw` or stdin) -> header, payload, CRC, blocks. |
| `archive/save.py` | Legacy capture: records PCjr `SAVE` edges as `tick,level` CSV on stdout. |
| `cassio/` | Active cassette core CLI: `encode`, `decode`, `frame`, `unframe`, `save`, `load`, `inspect`. |
| `pycjr.py` | PCjr IR keyboard emulator and probe harness. |
| `test_roundtrip.sh` | Smoke test: checks `golden/*` against legacy path and runs the `cassio/tests` unit suite. |
| `ROADMAP.md` | Formats, acceptance gates, status, and cross-pointers. |
| `golden/` | Legacy-only reference set (`hi.raw`, `hi.hex`, `hi.txt`, `hi.legacy.txt`, `test.raw.test`) for `archive/*`. |
| `docs/` | Cassette electrical/BIOS report, trailer deep dive, and source index. |
| `sessions/` | Lab journal entries and the round-trip post-mortem. |
| `facts.md` | Append-only project journal. |

## Safety First

PCjr `CASS AUDIO IN` (A02) is AC-coupled analog (~1 V p-p), not 3.3 V or 5 V GPIO. Do not wire a GPIO directly to A02. Power off both machines before wiring, use a common ground, and scope A02 before trusting a new circuit.

Pi GPIO 4 -- 5.1k --+-- 5.1k -- GND
                    +-- 5.1k -- GND
                    +-- 1-10 uF -- PCjr A02 (CASS AUDIO IN)
PCjr A01 (LOGIC GND) -- Pi GND

Read paths require a comparator or level shifter; a bare GPIO is not a valid PCjr cassette input. Alternatives are in `docs/cassette-io-report.md` §8 and §10.

## Install & Daemon

sudo apt install pigpiod
sudo pigpiod

The Python code is otherwise standard library only. Use the interpreter that has `pigpio` available (system `apt` Python if not installed in `.venv`). Start `pigpiod` before running any hardware command.

## Legacy Boundary (`archive/*` & `golden/*`)

`golden/*` is valid only for the legacy `archive/{save,load,encoder,decoder}.py` scripts and `test_roundtrip.sh` where noted; `fixtures/*` is the exclusive evidence set for `cassio`. Archived `archive/load.py` and `archive/save.py` need `PYTHONPATH=.` to import root `pycjr.py`.

./test_roundtrip.sh
python3 archive/decoder.py golden/hi.raw > /tmp/hi.txt
cmp /tmp/hi.txt golden/hi.txt
python3 archive/decoder.py golden/hi.raw | python3 archive/encoder.py - > /tmp/hi.hex
cmp /tmp/hi.hex golden/hi.hex

Both `archive/encoder.py` and `archive/decoder.py` read stdin when the path is `-` or omitted.

## Legacy Encode, Decode, Load & Round-Trip

cp golden/hi.txt myprog.txt
python3 archive/encoder.py myprog.txt > myprog.hex
PYTHONPATH=. python3 archive/load.py myprog.hex

Legacy `myprog.txt` header layout (17 logical bytes + legacy CRC display):
0xa5                              # header marker
0x48 0x49 0x20 ...                # 8-byte filename, space padded
0x40                              # type: 0x40 ASCII, 0x80 tokenized, 0x01 memory
0x11 0x0                          # payload length, little-endian
0x60 0x0                          # load segment, little-endian
0xfc 0x12                         # load offset, little-endian
0x0                               # reserved
0x31 0x8e                         # ignored by legacy encoder; computes both CRCs

Legacy decoder views:
python3 archive/decoder.py capture.raw            # header + payload
python3 archive/decoder.py capture.raw header     # header fields only
python3 archive/decoder.py capture.raw data       # payload only
python3 archive/decoder.py capture.raw crc        # header and block CRCs
python3 archive/decoder.py capture.raw bytes      # decoded bytes per block
python3 archive/decoder.py capture.raw blocks     # pulse durations per block
python3 archive/decoder.py capture.raw diffs      # all edge deltas
cat capture.raw | python3 archive/decoder.py - crc

Legacy round-trip (`archive/save.py` logs to stderr, stdout is CSV `tick,level`):
PYTHONPATH=. python3 archive/save.py CAS1:HI > roundtrip.raw
python3 archive/decoder.py roundtrip.raw > roundtrip.txt
python3 archive/encoder.py roundtrip.txt > roundtrip.hex
PYTHONPATH=. python3 archive/load.py roundtrip.hex

## Keyboard Emulator (`pycjr.py`)

python3 pycjr.py --text $'LOAD "CAS1:"\n'
python3 pycjr.py --stdin
python3 pycjr.py --reset
python3 pycjr.py --fkey 1
python3 pycjr.py --scan 48

`--stdin` is raw interactive passthrough (Ctrl-C exits, Ctrl-B sends Ctrl-Break). `--text` paces at 60 chars/sec by default; use `--cps N` to change it.

## Pin Map

| Function | Legacy Script | BCM GPIO | Physical Pin |
|---|---|---:|---:|
| Cassette write to A02 | `archive/load.py` | 4 | 7 |
| Cassette capture from A03/B02 | `archive/save.py` | 3 | 5 |
| Keyboard IR out | `pycjr.py` | 2 | 3 |

## Cassette Format at a Glance

1 bit = 1.0 ms period  (500 us high + 500 us low)
0 bit = 0.5 ms period  (250 us high + 250 us low)
bits are sent MSB-first

block = 2048 one-bits (leader)
      | 0 (sync bit)
      | 0x16 (sync byte)
      | 256 data bytes
      | CRC-16 (big-endian)
      | 32 one-bits (trailer)

CRC-16-CCITT: polynomial `0x1021`, initial value `0xFFFF`, transmitted as the one's complement. Legacy capture maps `level` `1` -> bit `0` and `0` -> bit `1` (inverted capture convention); `cassio` treats `level` as syntax-only on read.

## Troubleshooting

| Symptom | Check |
|---|---|
| `ModuleNotFoundError: pigpio` | Install `pigpio` in the active interpreter. |
| `RuntimeError: pigpiod not running` | Run `sudo pigpiod`. |
| `DecodeError: Dirty header` | Capture started too late, polarity is wrong, or leader is truncated. |
| `DecodeError: Sync byte not '0x16'` | Bit timing or capture levels are wrong. |
| `DecodeError: CRC failed` | Block was corrupted or capture was trimmed. |
| PCjr never says `Found` | Verify A02 wiring, common ground, AC coupling, and BASIC prompt. |
| No relay click / no motor | Confirm the IR keyboard command was received by the PCjr. |
```[cite: 1, 2]
