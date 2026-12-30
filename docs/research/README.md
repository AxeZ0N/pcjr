# Research archive

This directory consolidates the engineering notes that used to live in
separate lab repositories. The code that implements the verified subset
lives in the `pcjr` package; these documents preserve the measurements,
sources, and open questions behind it.

## PCjr control box

- [`pcjrduino-command-guide.md`](pcjrduino-command-guide.md) — practical
  SSH, IR keyboard, cassette, and failure-recovery commands for driving the
  PCjr from the Pi control box.

## Cassette (`cassette/`)

Harvested from the `pcjr-cassio-lab` line of work.

- `cassette-io-report.md` — PCjr cassette connector electrical/software
  report (read and write directions).
- `cassette-source-directory.md` — bibliography/source index.
- `cassette-trailer-deep-dive.md` — trailer/header deep-dive.
- `pcjr-screen-buffer.md` — display RAM layout, scan behavior, and BLOAD
  implications; includes the open hardware audit checklist.
- `facts.md` — running fact ledger with provenance tags.
- `ROADMAP.md` — remaining cassette research milestones.
- `fixtures-MANIFEST.md`, `fixtures-README.md` — fixture corpus notes.
- `lab-README.md` — original lab repository README.
- `sessions/` — dated research session journals.

## IR (`ir/`)

Harvested from the `pcjr-ir-lab` line of work.

- `facts.md` — IR timing/protocol fact ledger.
- `MANIFEST.md` — anchor and evidence index.
- `FAQ.md`, `ch0_calibration.md`, `changelog.md`, `project_state.md`,
  `test_log.md`, `jr_tool_spec.md`, `jr_lint_v2_refactor_spec.md` — lab
  reports and specs.
- `anchors/` — BASIC/assembly probe programs used as hardware anchors.
- `sessions/` — dated IR research journals.
- `lab-README.md` — original lab repository README.

## IR bridge / hardware (`ir-kb/`)

Harvested from `PCJR_IR_KB`.

- `PROTOCOL.md`, `DEVLOG.md`, `LESSONS.md`, `handoff.md`, `README.md`.
- `hardware/BOM.md`, `hardware/PINMAP.md`.
- `reference/` — `UPD8253.txt`, `big.txt`, `test_prg.txt`.

Firmware sketch and headers live in `firmware/pcjr_ir_bridge/`.
Large scope images and the technical-reference PDF remain in the
consolidation backup workspace (`backup/local/pcjr-ir-kb/images`,
`backup/local/pcjr-ir-lab/docs`) rather than this repository.

## Pi salvage (`../../archive/pi-salvage/`)

Text/source files that existed only on the Raspberry Pi: loose scripts,
untracked bridge/bridge-test helpers, the multi-device RF `power` script,
and the Pi-side `-a` output from the cassette work. Raw capture fixtures
that churned on the Pi are preserved under the workspace `salvage/pi/`
and `backup/pi/` directories.
