# Pi salvage archive

Files copied from the Raspberry Pi snapshot that were unique or modified
relative to the local repos. Sources are under the consolidation
workspace `backup/pi/` and `salvage/pi/`.

For current PCjrduino/Pi access and hardware command syntax, see
[`../../docs/research/pcjrduino-command-guide.md`](../../docs/research/pcjrduino-command-guide.md).

- `loose/` — `pcjr_ir_suite.py`, `dense_trials.txt`, `pycjr_tests.zip`,
  `README_pycjr.txt`, and `research/raw_ir/` (PCjr raw IR front-end notes
  and ASM/BAS probe files).
- `PCJR_IR_KB/` — untracked Pi files: `enumerate.py`, `sniff.bas`,
  `small.txt`, `test_prg2.txt`, `pcjr.sh`, `draw_grid.bas`,
  `draw_heart.bas`.
- `pcjr-ir-lab/` — Pi `power` multi-device RF script, `pycjr.py`,
  `single_key.txt`.
- `pcjr-cassio-lab/` — `update.txt` and Pi's `full+1.raw` capture.
- `pcjr-cass-io/FULL+1.TOTAL.257B-at.txt` — Pi-only `-a` file (renamed
  from `-a` for filesystem safety).
- `pycjr/pycjr_pi_60cps.py` — Pi copy of `pycjr.py`.

Intentionally not copied here to avoid duplicating binary capture churn:
the full `a_b_tests/` raw corpus and `pcjr_type/build/` outputs remain in
`salvage/pi/` and `backup/pi/`.
