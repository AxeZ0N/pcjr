# Fixtures

Hardware capture evidence used exclusively by `cassio` (any overlap with `golden/*` is coincidental).

- Manifest: `MANIFEST.md`
- Codec & CLI: `../cassio/README.md`, `../cassio/PLAN.md`
- Roadmap & gates: `../ROADMAP.md`
- Churning / scratch captures: `../a_b_tests/`
- Personal log: `../update.txt` (not consolidated)

## Layout

fixtures/
  README.md
  MANIFEST.md
  <name>/
    <name>.raw         # actual PigpioTransport.capture ticks (protected uses protect.raw)
    <name>.txt         # clean CasFile text (generated only after validated unframe)
    <name>.hex         # unframed PaddedBlocks, one per line
    source.bas         # PCjr BASIC source (multi uses multi.bas; binary holds capture snippet)

Fixture names: `empty`, `ascii`, `token`, `protected` (`protect.raw`, BASIC name `PROTECT`), `full-2`, `full-1`, `full`, `full+1`, `multi`, `binary`.

## Provenance & Capture Path

- Captures under `fixtures/<name>/` are treated as clean for `cassio` work without recapture.
- `150/5000/15.0` (`--glitch-us`, `--idle-ms`, `--timeout-s`) are defaults and can be changed via CLI flags; `full*`, `binre*`, and `binary-recheck` are confirmed on those defaults, while other fixtures may have used different settings.
- `fixtures/binary/binary.raw` holds the `binary-recheck` (`0xB800`) baseline and needs rename/golden-baseline cleanup; legacy `0xB806` provenance is tracked separately in `MANIFEST.md`.
- Header `size/seg/offset` values can be residual metadata (e.g. `full*` ASCII files retain `0x1000`/`0xb800` from `BSAVE`); treat them as evidence, not payload lengths.
- `archive/save.py` remains the frozen legacy reference for `golden/*` only.

1. Prepare the BASIC program on the PCjr and record the exact command.
2. Capture ticks with `PigpioTransport` and write `<name>.raw` via `raw.write_raw` without editing tick timestamps.
3. Normalize with `raw.durations_from_ticks` and unframe with `framing.unframe` before writing `<name>.hex`.
4. Decode through `CasFile` to `<name>.txt` only where the ASCII `.txt` contract applies.
5. Update `MANIFEST.md` and lock the corresponding gate in `ROADMAP.md`.
