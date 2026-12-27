# PCjr Raw IR Front-End Observation — Step 1

## Purpose

The stock emulator (`pycjr.py`) is now frozen. This research track begins by
verifying the **unverified hardware assumption** behind any future custom
demodulator work:

> Is the raw IR input really available at port `62h`, bit `6` (mask `40h`)?

The BIOS OCR text strongly suggests `PORT_C` bit `40h`, but the actual port
equate was not visible in the OCR and has **not** been directly observed on
hardware yet. This step answers that question conservatively, without touching
the still-unverified 8253 timer ports.

## What This Program Does

- `PCJRRAW.ASM` is a real-mode 8088 polling routine entered from Cartridge
BASIC via the verified `CALL O` bridge.
- `RAWSAMPL.BAS` loads the 64-byte machine-code image into `A()` with `POKE`,
calls it, and prints the number of **rising** and **falling** edges observed
during a roughly 100–200 ms capture window.
- It does **not** use `INT 21h`, so no DOS is required.
- It does **not** use the 8253 timer, because the PCjr timer port map is still
unverified. Timestamping edges is the next step after this line is confirmed.

## Assumptions

- `PORT 62h`, bit `6` (mask `40h`) is the raw IR line. This is **unverified**.
- The 8088 polling loop is fast enough to see stock Manchester bit transitions
(~220 µs half-bit cells). The loop is deliberately coarse for the first test.
- The BASIC `CALL O` contract:

- `DEF SEG` supplies the code segment.
- `O = VARPTR(A(0))` supplies the offset.
- The routine starts with `PUSH CS` / `POP DS` and ends with far `RETF`.
- `CALL ABSOLUTE` and `USR0` are **not** used.

## Running the Test

1. Load `RAWSAMPL.BAS` into Cartridge BASIC on the PCjr.
2. `RUN` and follow the prompt.
3. When the program prints "Sampling...", send **one keypress** from the Pi:

```
python pycjr.py --char h
```
4. Expected result if the candidate port is correct:

- `Status = 1`
- `Rising edges > 0`
- `Falling edges > 0`
- The program prints `Line toggled: port candidate is active.`

If `Status = 1` but both edge counts are `0`, the port/mask is wrong, the LED
is not aimed at the PCjr receiver, or the carrier/bit timing is outside the
stock demodulator's expected envelope.

## What This Does NOT Do

- It does **not** decode scan codes.
- It does **not** timestamp edges.
- It does **not** hook or replace `KBDNMI`.
- It does **not** distinguish a valid frame from random IR noise.

## Next Steps After Confirmation

1. Verify the 8253 timer channel/control port map against the PCjr Technical
Reference.
2. Add timer-based edge timestamps to measure the actual pulse widths.
3. Compare measured widths against the frozen emulator frame contract:
`burst_us=62`, `start_silence_us=310`, `one_silence_us=377`,
`zero_silence_1_us=220`, `zero_silence_2_us=157`.
4. Locate `KBDNMI` and the NMI vector, then design a custom demodulator with
chaining back to the stock path for unrecognized frames.

## External Protocol Cross-Check

A third-party reverse-engineering effort ([AxeZ0N/PCJR_IR_KB](https://github.com/AxeZ0N/PCJR_IR_KB))
independently matches the frozen emulator timings:

- 40 kHz carrier: 12 µs high / 13 µs low
- burst: 62.5 µs
- start silence: 310 µs
- logic 1 silence: 377.5 µs
- logic 0 silences: 220 µs / 157.5 µs

Two items to record for later research (not emulator bugs):

1. **Driver vs. line polarity:** the Pi driver is active-high (pin HIGH = LED
on). The PCjr receiver line appears active-low (idle high, burst pulls low).
These are consistent through the front end, but keep them separate in notes.
2. **`frame_gap_us`:** the spec inter-byte gap is ~4.8 ms (11 stop bits), but
the emulator's measured safe floor is 1500 µs. The true minimum gap on the
actual PCjr lies somewhere between those values and is a research question,
not an emulator feature.

```

```