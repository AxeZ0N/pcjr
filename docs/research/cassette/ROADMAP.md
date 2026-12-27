# Roadmap

- Checkpoint: `614614a` (202 OK, 4 skipped)
- Tool use & quirks: `cassio/README.md`
- Active plan: `cassio/PLAN.md`
- Fixture catalog: `fixtures/README.md` and `fixtures/MANIFEST.md`
- Legacy oracle (`archive/*` only): `golden/*`
- Churning captures: `a_b_tests/`
- Personal run log: `update.txt` (not consolidated)

## Status

Done:
- [x] Legacy golden path and live hardware validation: `golden/*` with `archive/save.py` reference; `golden/*` is now valid only for the legacy `archive/*` suite.
- [x] Ground-floor foundations: module renames (`framing.py`, `raw.py`, `casfile.py`), `crc16`, logical/wire block types, `.hex`, unit suite.
- [x] CasFile + clean `.txt`: `CasFile` blocks/text boundaries; `golden/hi.txt` frozen as `golden/hi.legacy.txt`; clean `golden/hi.txt` regenerated from `golden/hi.hex`.
- [x] Raw + unframe: tick-only `.raw` I/O, normalization/glitch rule (`<150 us`), and `unframe`.
- [x] Frame + transport: framing phase helpers, `frame`, `estimate`, `PigpioTransport` send/capture returning ticks, `FakeTransport`, minimal `cli.load` migration.
- [x] CLI composition: `encode`, `decode`, `frame`, `unframe`, `save`, `load`, `inspect`; `save --raw`; `--payload` support; legacy helpers removed.
- [x] Trailer-edge resolution (2026-12-23): optional leading zero bit absorbed with `RuntimeWarning`; see `docs/cassette-trailer-deep-dive.md`.

In progress:
- [ ] Verify and lock `fixtures/*` gates one at a time (`FIX-01..04`); `fixtures/*` is exclusively for `cassio` (any overlap with `golden/*` is coincidental).
- [ ] Promote `fixtures/binary/binary.raw` (`binary-recheck`, `0xB800`) rename/golden baseline and separate legacy `0xB806` provenance.
- [ ] Resolve `token` / `protected` (`0xa0`) length and type semantics; multi-chunk `MEMORY` framing (`[256 B + 2 CRC] x N`).
- [ ] Multi-block chaining and binary-safe `.cas` (`CAS-01`); transfer speed / modem-pin experiments deferred until correctness gates are locked.

## Commands

Commands are named for the boundary they cross. Reversibility is exact only for canonical text/hex; framing and hardware are semantic (block-equivalent).

| Command | Boundary |
|---|---|
| `encode` | `.txt` -> `.hex` |
| `decode` | `.hex` -> `.txt` |
| `frame` | `.hex` -> canonical `.raw` |
| `unframe` | `.raw` -> `.hex` |
| `save` | PCjr -> `.hex`; optional `--raw` evidence |
| `load` | `.hex` -> PCjr |
| `inspect` | `.raw`/`.hex`/`.txt` -> human-readable view (not a codec) |

## Principles

- `fixtures/*` is the exclusive evidence set for `cassio`; `golden/*` is legacy-only for `archive/*`.
- One fixture at a time: minimum pass, then lock.
- Core carries ticks and bytes; hardware sees tick timestamps and wire blocks, not files. GPIO level carries no cassette meaning and is not in the model.
- File I/O is foundational: every format has a reversible reader/writer pair, commands name their boundary, and the CLI owns serialization.
- Module owners: `blocks.py` owns blocks and `.hex`; `framing.py` owns timing; `raw.py` owns `.raw` I/O and normalization; `casfile.py` owns logical containers and `.txt`; `transport.py` owns hardware; `inspect.py` owns human-readable views; `cli.py` composes them.
- One behavior change per commit. Unproven behavior fails loudly.

## Formats

`golden` = hardware/golden evidence. `proposed` = shape agreed, not implemented. `blocked` = waits on fixture evidence.

### `.raw` — golden evidence
- Text; one edge per line: `tick_us,level`.
- `tick_us`: absolute integer microseconds, strictly increasing, file order.
- No header. Carries a baseline sample first. Actual hardware captures (`archive/save.py`, `PigpioTransport.capture`) also append a closing idle sample after watchdog completion; EOF or a trailing idle gap terminates the final block. Legacy `golden/hi.raw` has baseline and edges with EOF termination and no closing sample.
- `level` is redundant legacy file shape: `0` or `1`, ignored on read because cassette polarity has no meaning; written alternating from `0`. Ticks are the evidence.
- Producers: legacy `archive/save.py` (actual capture), `cassio save --raw` (actual ticks, canonical level), `cassio frame` (canonical synthetic).
- Normalization drops the baseline-to-first-edge interval and prunes any pulse `< 150 us` by removing both bounding ticks and merging neighboring intervals until stable.
- `PigpioTransport.capture` can enable `set_glitch_filter` as a capture-time pruning layer; software normalization still runs on every `.raw` input and is idempotent.

### `.txt` — golden canonical logical text
- LF-only ASCII text.
- Header section: 7 lines, no header CRC line: marker; 8 name bytes; type; size LE16; load segment LE16; offset LE16; reserved.
- Blank line, then payload (may be empty).
- Payload: ASCII; LF becomes CR when building the logical payload; CR renders as LF. Not a general binary container.
- Records are derived at the `CasFile` boundary: non-final records are 255 bytes, the final record is 0..254 bytes, and an empty final record follows payload lengths that are 0 or a multiple of 255.
- Header `size` is preserved metadata, not validated against payload length.
- Legacy 8-line text (with header CRC) is frozen as `golden/hi.legacy.txt` and rejected by the clean parser.

### `.hex` — golden primary wire format
- One block per line; N lines = N blocks.
- Tokens: `0`, `0x16`, 256 padded bytes, 2 CRC bytes.
- CRC-16-CCITT over the 256 padded bytes, init `0xFFFF`, complemented, big-endian.
- Data-block length byte: `0` = 255 payload bytes, `1` = empty, `n` = `n-1` bytes; trailing fill is ignored on read and written as canonical `0x00`.
- `PaddedBlock` owns block de/encoding and rejects wrong shape or CRC.

### `.bits` — proposed
- ASCII `0`/`1`, one character per bit, optional trailing newline. Debug view only.

### `.cas` — blocked
- Logical binary: 17-byte header plus records. Record framing and chaining wait on `full`, `full+1`, `multi`, and binary framing.

### `.bin` — proposed
- Bare payload bytes, no header.

### `.tok` / `.bas` — auxiliary
- `.tok`: tokenized BASIC bytes; opaque.
- `.bas`: plain BASIC source text.

## Gates

| id | area | gate | min_fixture | status | notes |
|---|---|---|---|---|---|
| RAW-01 | capture | `tick_us,level`; integer ticks strictly increasing; level 0/1 syntax only, ignored | `golden/hi.raw` | locked | legacy oracle |
| RAW-02 | capture | split on inter-edge gap >= 450 ms | `fixtures/multi/multi.raw` | locked | — |
| RAW-03 | capture | pulses < 150 us pruned by removing both bounding ticks and merging neighbors; baseline tick preserved | `golden/test.raw.test` | locked | — |
| FRM-01 | framing | `frame`: 4096 leader one-halves, 2 zero-halves sync, 4144 wire halves (259 bytes MSB-first), 64 trailer one-halves, one 450000 us gap between blocks; empty yields none | `golden/hi.hex` | locked | — |
| FRM-02 | framing | `unframe(frame(blocks)) == blocks`; `bits_to_durations` maps each 0/1 bit to two equal 250/500 us halves | `golden/hi.hex` | locked | — |
| DEC-01 | decode | leader is a run of one-halves before first zero-half, minimum 1024 bits; odd counts harmless | `golden/hi.raw` | locked | — |
| DEC-02 | decode | sync bit `0`, sync byte `0x16` | `golden/hi.raw` | locked | — |
| DEC-03 | decode | CRC residue `0x1d0f` | `golden/hi.raw` | locked | — |
| DEC-04 | decode | optional leading zero bit with `RuntimeWarning`; remaining trailer >= 60 halves with first 60 one-halves; malformed tail warns | `fixtures/*` | locked | see `docs/cassette-trailer-deep-dive.md` |
| DEC-05 | decode | legacy `golden/hi.raw` -> unframe -> decode matches clean `golden/hi.txt` byte-for-byte | `golden/hi.raw` | locked | legacy oracle |
| DEC-06 | decode | `UNKNOWN` / unexpected `IDLE` is fatal | `golden/hi.raw` | locked | — |
| HDR-01 | header | marker `0xa5` | `golden/hi.raw` | locked | — |
| HDR-02 | header | exactly 17 bytes | `golden/hi.raw` | locked | — |
| HDR-03 | header | type is a known `FileType` | `golden/hi.raw` | locked | `protect.raw` `0xa0` pending |
| HDR-04 | header | `size == payload length` (disproved: ASCII size 0; `size` is preserved metadata) | `fixtures/*` | retired | — |
| HDR-05 | header | header CRC tokens verified or declared informational | `golden/hi.txt` | retired | clean `.txt` drops CRC line |
| BLK-01 | block | `PaddedBlock`: 259 wire bytes = sync `0x16` + 256 padded bytes + 2 CRC bytes | `golden/hi.hex` | locked | — |
| BLK-02 | block | block CRC verified on construction | `golden/hi.hex` | locked | — |
| ENC-01 | encode | chained records: non-final 255 bytes, final 0-254 bytes with empty terminator when needed; canonical `.txt` <-> `.hex` inverse | `fixtures/*` | locked | — |
| TX-01 | transport | `estimate == sum(frame(blocks)) / 1e6` including gaps; empty `send` raises; `FakeTransport` records `PaddedBlock`s and returns tick lists with `actual_s is None` | `golden/hi.hex` | locked | — |
| TX-02 | transport | Pigpio send chains framing-derived pilot loop + per-block body tx + trailer loop, sleeps `block_gap_us()`, checks rcs, cleans waves | `golden/hi.hex` | locked | — |
| TX-03 | transport | capture states `syncing -> armed -> recording -> done` with explicit arm after pre-roll; stray/timeout/no-edge fail loudly; teardown always clears filter/watchdog and stops client | `fixtures/*` | updated/caveated | `150/5000/15.0` are defaults (configurable via CLI flags); `full*`, `binre*`, `binary-recheck` confirmed on defaults; other `fixtures/*` treated as clean without recapture |
| CLI-01 | cli | encode/decode inverse on canonical `.txt`/`.hex`; frame/unframe and save/load semantically inverse; save writes `.hex`, never objects | `hi.*` | locked | — |
| FIX-01 | fixtures | `empty` decoded and re-encoded | `fixtures/empty/empty.raw` | open | — |
| FIX-02 | fixtures | `full` uses max one-block capacity | `fixtures/full/full.raw` | open | offset-140 diff vs source |
| FIX-03 | fixtures | `full+1` spans two blocks | `fixtures/full+1/full+1.raw` | open | offset-140 diff vs source |
| FIX-04 | fixtures | `multi` chaining/255 rule | `fixtures/multi/multi.raw` | open | — |
| CAS-01 | container | `.cas` binary layout | none | blocked | waits on `full+1` / `multi` & binary framing |
