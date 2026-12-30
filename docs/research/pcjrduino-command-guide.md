# PCjrduino / Pi command guide

Practical commands for driving the PCjr from the Raspberry Pi control box.

## Connect & paths
- Tailnet alias: `ssh k@pcjrduino`
- Local address: `ssh k@192.168.4.34`
- `pi` / `pi@pi` are not this box; don't use them.
- Repo: `~/pcjr-umbrella`; run tools as `venv/bin/...`
- No `rg` on the Pi; use `grep`.
- Staging dir: `~/pcjr-screen-audit/`
  ```bash
  ssh k@pcjrduino 'mkdir -p ~/pcjr-screen-audit'
  scp localfile k@pcjrduino:~/pcjr-screen-audit/
  ```

## IR keyboard: `venv/bin/pcjr-ir`
```bash
venv/bin/pcjr-ir --text $'WIDTH 40 : CLS : SCREEN 0\n'  # type text; \n = Enter
venv/bin/pcjr-ir --cc                                     # Ctrl+C (break program)
venv/bin/pcjr-ir --reset                                  # Ctrl+Alt+Del reboot
venv/bin/pcjr-ir --char X                                 # single char
venv/bin/pcjr-ir --fkey 1                                 # F1-F12
venv/bin/pcjr-ir --stdin                                  # stream stdin
```
- If the PCjr may still be running a program, run `--cc` before `--text`;
  otherwise `--text` is ignored.
- `--reset` is a keyboard hotkey reboot; avoid unless needed.
- BASIC direct mode uses `:` between statements on one line.

## Cassette: `venv/bin/pcjr-cassio load`
```bash
venv/bin/pcjr-cassio load FILE.bin \
  --binary --seg B800 --offset 2048 --name READBACK
```
- `--binary` requires `--seg` (hex) and `--offset` (decimal).
- Sends the BASIC `DEF SEG` + `BLOAD` prompt itself, then transmits.
- Defaults: `--tx-pin 4`; `--debug` for diagnostics.

## No-prompt transmit (program mode)
```bash
venv/bin/python ~/pcjr-screen-audit/transmit_audio.py FILE.bin B800 720 NAME
```
- Args: file, hex segment, decimal offset, cassette name.
- Use after starting a BASIC program containing `BLOAD "CAS1:",offset`.

## SSH quoting
Nested `$'...\n'` inside the remote single-quoted command needs `'"'"'`:

```bash
ssh k@pcjrduino 'cd ~/pcjr-umbrella && venv/bin/pcjr-ir --cc && sleep 1 && venv/bin/pcjr-ir --text $'"'"'WIDTH 40 : CLS : SCREEN 0\n'"'"' && sleep 1 && venv/bin/pcjr-cassio load ~/pcjr-screen-audit/readback.bin --binary --seg B800 --offset 2048 --name READBACK'
```

To avoid quote nesting, put remote steps in a script and run:

```bash
ssh k@pcjrduino 'bash ~/pcjr-screen-audit/run.sh'
```

## Timing & failure handling
- `sleep 1` between `--cc`/`--text` and the next step.
- Use timeout `120000` ms; cassette transmit takes several seconds.
- Run one Pi hardware command at a time.
- Pi-side success does not prove the PCjr accepted the prompt; verify with
  the screen report or a follow-up state check.
- After an interruption or rate limit, don't blind-retry; `--cc`, wait, then
  resend the state command.

## Experiment discipline
- One test at a time: send command, state expected visible result, then wait
  for the user's screen report.
- Reset before each run: `--cc` if a program may run, wait, then
  `WIDTH 40 : CLS : SCREEN 0` (plus `LOCATE` as needed).
- Change one variable per test; reset between trials; reuse the same payload
  when comparing results.
- Pi-side logs do not prove PCjr behavior; wait for the screen report or a
  `PEEK` readback.
- For tests near the prompt, status line, or `Ok`, use program-mode BLOAD
  with a looping program; direct-mode return overwrites cells at the cursor.
- Batch direct-mode POKEs in a single-line `FOR` loop or BASIC program;
  separate Enters interleave prompts, cursor movement, and scrolling.
- Write complete cells: `POKE O,char` and `POKE O+1,attr`. Offsets are
  zero-based bytes; 40-column rows are 80 bytes.
- Verify hidden or deterministic results with a `PEEK`/checksum printed in
  the visible area.

## Camera visibility restrictions
- The top half is occluded; never place required output or markers there.
- Use the lower half, safest rows 13–25 (`LOCATE 15,1` or lower).
- Do not rely on top-half command echo, status text, or errors; print
  results into the visible area.
- Full-screen tests leave the top portion untranscribed; verify it with a
  `PEEK` summary below.
- Avoid scrolling or overwriting results before the user transcribes them.
