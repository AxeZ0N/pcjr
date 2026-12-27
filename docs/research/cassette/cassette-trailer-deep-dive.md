# PCjr cassette trailer anomaly — deep-dive record

**Status: RESOLVED — absorb the trailer anomaly.**

This record closes the intermittent trailer-edge investigation so it is not
re-opened from scratch. The working decision is to tolerate the observed
trailer-prefix error at the capture/decoder boundary with a `RuntimeWarning`,
while keeping all data, sync, CRC, and first-60-half trailer checks strict.
Do not spend another session trying to prove the BIOS/timer root cause; the
behavior is outside the frame's information-carrying contract and does not
affect normal PCjr functionality.

Related precedent: the `PCJR_IR_KB` research hit the same class of issue —
the Tech Ref implied strict adherence, but deviations were ignored by every
information-carrying code path. Treat this as the same pattern: the Tech Ref
remains objectively truthful about the logical function of the PCjr, even
where the literal waveform has harmless outside-frame residue.

---

## 1. Observed behavior

- Normal captures of a wire block have:
  - leader: `4097` one-halves (one stray half plus 2048 full one-bits), then
  - sync bit: two zero-halves, then
  - 259 wire bytes (`0x16` sync byte + 256 padded bytes + 2 CRC bytes),
  - trailer: **60 one-halves = 30 one-bits**, not the nominal 32 one-bits
    printed in the Technical Reference.
- Anomalous blocks have **62 trailer halves**: two valid zero-class halves
  (`~250 us` each = one full zero bit) followed by the complete 60-one-half
  trailer. The data and CRC still decode correctly.
- Across 15 `a_b_tests/full+1-try*.raw` runs, 14/45 blocks (~31%) showed the
  leading extra zero bit. It appeared only on blocks whose final CRC bit (CRC
  LSB) was `0`: header 1/15, first data block 8/15, second data block 5/15.
  All CRC-LSB-`1` captures examined had clean 60-one trailers.
- `fullb2.raw` block 1 is a **different, separate** artifact: 61 one-halves
  followed by a malformed `320 us` duration at trailer offset 61. That tail
  tolerance is already handled separately by DEC-04.
- `a_b_tests/full+1-try03.raw` is a **separate 32-bit pigpio tick-rollover**
  issue, not a trailer anomaly.

## 2. Reasoning that got us here

1. **Payload and CRC are always correct.** New `full-2`, `full-1`, `full`,
   `full+1` captures decode to their exact sources after LF→CR with expected
   record shapes `[254]`, `[255, 0]`, `[255, 1]`, `[255, 2]` and valid CRCs.
   The anomaly is only in the post-CRC trailer run.
2. **Not a half-bit/CRC alignment error.** Allowing an optional leading zero
   bit makes all 15 `full+1-try` captures decode with valid CRCs and matching
   payloads (after accounting for the separate `try03` tick wrap). A wrong
   CRC alignment would require an extraordinarily unlikely CRC pass (about
   `2^-16` per block), and a half-bit shift would fail mixed-pair checks.
   Shifted CRC candidates (`0xfde4`, `0x92c0`, `0xae18`) do not match the
   captured CRC values (`0x7ef2`, `0x4960`, `0xd70c`).
3. **Not analog noise.** The extra two halves are clean `~250 us` pulses, not
   the lab's ~32 us logic-level shifter skew or a glitch. Do not raise the
   glitch filter blindly; that would prune real zero half-bits.
4. **BIOS controls the whole waveform via `INT 15h`.** `casette_io` /
   `write_block` (BIOS `F000:F859` / `F000:F997`) owns leader, sync bit, sync
   byte, data chunks, CRC, trailer, and motor control. BASIC only supplies the
   payload buffer and byte count; it does not choose waveform symbols.
5. **BIOS `WRITE_BLOCK` details (from `refs/ibm_pcjr-bios.lst`):**
   - Programs Timer 2 mode 3 (`B6h` to port 43h), count `1184` for a one bit
     and `592` for a zero bit (`F000:FA1F`–`FA3B`).
   - `WRITE_BIT` waits for Timer 2 high, then waits for low, then writes the
     next count. This pipeline means each call's count is emitted by the next
     wait; the final pending count is discarded by timer-off.
   - `CLI` covers sync bit + wire bytes; `STI` (`F000:F9ED`) immediately
     precedes `MOV CX,20h` (32 trailer calls) at `F000:F9EE`, then 32
     `STC` / `CALL WRITE_BIT` / `LOOP` iterations, then timer-2 mode 0 and
     motor off (`F000:F9F7`–`FA05`).
6. **Interrupt/BASIC-hook path examined and judged insufficient/unproven.**
   - Stock `INT 1Ch` points to `dummy_return` (`F000:F83C`), an `IRET`.
   - Stock Timer 0 ISR (`timer_int`, `F000:FEA5`) saves/restores DS, AX, DX,
     does not touch CX, calls `INT 1Ch`, and is only tens of microseconds —
     far too short to make `WRITE_BIT` miss a full `~496 us` zero-bit period.
   - The RAG corpus has no Cartridge/Cassette BASIC ROM code, so a BASIC
     `INT 1Ch` hook cannot be proven either way from that corpus; the BIOS
     listing only has `INCLUDE BASICROM.INC` with no BASIC bytes. There is no
     positive evidence of a hook, and `INT 15h` framing remains BIOS-owned.
   - A minor discrepancy remains in our simple pipeline count: the 32-call
     loop nominally predicts 31 emitted one-bits, while captures show 30.
     This is recorded but not chased further because the trailer is outside
     the validated frame and no normal code observes its exact length.
7. **Tech Ref truthfulness.** The Tech Ref describes the logical function
   (framing, sync, sync byte, data, CRC, run-off trailer, motor off) accurately.
   Its prose "four bytes of all 1 bits" and "all 8259 interrupts disabled
   during write operations" are mechanically loose/misleading against the
   literal ROM sequence, but not false about the information-carrying frame.
   The trailer and its leading edge are gray-area run-off behavior.

## 3. Why the PCjr never cares

`READ_BLOCK` (`F000:F890`) validates only the frame through the final CRC:

- It reads leader, sync bit, sync byte `0x16`, 256 data bytes per chunk and
  two CRC bytes, and tests the CRC residue against `1D0Fh` (`F000:F90B`).
- After the final CRC passes, it calls `read_byte` once more (`F000:F924`)
  merely to consume run-off/trailer bits and **discards the result**, then
  turns the motor off (`F000:F937`).
- With the stray zero bit, that ignored read produces `0x7F` rather than
  `0xFF`. Nothing checks that byte; payload, CRC, byte count, and status are
  unchanged.
- The read path measures each edge-to-edge half-bit independently using
  Timer 1 (`read_half_bit`, `F000:F96F`), with no phase-locked loop or
  cumulative bit clock. One extra valid zero-bit pulse pair causes no
  desynchronization; the following one-halves are measured normally.

Therefore a magnetic cassette recorded with this anomaly reads back normally
on a PCjr. Only a stricter modern decoder (our previous first-60 check) could
notice it.

## 4. The four closing questions

### 4.1 Is the observed behavior consistent with the Tech Ref's description?

**Functionally yes; literally not exact.** The framing, leader, sync
primitive, sync byte `0x16`, 256-byte chunks, CRC-16-CCITT, trailer run of
ones, and motor behavior match the Tech Ref's logical description. The
literal trailer length (30 captured one-bits vs 32 nominal) and the occasional
leading zero bit are not described.

### 4.2 Does the observed behavior directly contradict the Tech Ref?

**Only on a narrow literal reading; not at the contract level.** A literal
reading of "four bytes of all 1 bits" differs from the captured 30 one-bits
and leading zero bit on anomalous blocks. But the Tech Ref's Data Record
Components define the meaningful frame as leader, sync bit, sync byte, data
blocks, and CRC; the trailer is post-frame run-off. `READ_BLOCK` never
validates the trailer. The anomaly lies outside the defined, validated record.

### 4.3 Does the discrepancy affect normal (1983) functionality?

**No.** The anomaly is after the final CRC bit, so it cannot alter data, CRC,
record shape, or return status. The BIOS's only trailing read is discarded.
Magnetic playback and normal `CAS1:` save/load workflows are unaffected.
Only a decoder stricter than the actual BIOS would reject it.

### 4.4 Probability it is "undocumented undefined" and purposefully left out because it is irrelevant?

**High: roughly ~85–90% for "undefined/outside the specified contract" and
~95%+ for "irrelevant to normal function."** The trailer is not checksummed,
not validated on read, and not needed once the frame ends. The remaining small
probability is an accidental BIOS/Timer-2 timing artifact that IBM never
characterized because no supported software could observe it. Either way it is
irrelevant to the machine's logical function and not worth further root-cause
work.

---

## 5. Resolution: absorb the error

- **Do:**
  - Absorb a **single optional leading zero bit** (two zero-class halves) in
    the trailer before the normal 60 one-halves, emitting a `RuntimeWarning`
    that names the wire block, halves `0..1`, and durations.
  - Keep the first 60 one-halves of the remaining trailer strict
    (`400..600 us`); keep malformed-tail warning behavior after them.
  - Keep leader minimum, sync bit, sync byte, 259-byte wire block, and CRC
    validation unchanged.
  - Treat the trailing `320 us` malformed tail (`fullb2.raw`) as the separate
    already-tolerated tail case.
  - Treat `try03`'s strictly-increasing-tick failure as the separate 32-bit
    pigpio tick-rollover issue.
- **Do not:**
  - Do not loosen the first-60 trailer validation beyond the optional leading
    zero bit.
  - Do not raise the glitch filter to hide the anomaly.
  - Do not retry captures solely to get clean trailers or reject valid payload
    evidence because of stale header metadata (`size=0x1000`, `load_seg=0xB800`
    from the binary session).
  - Do not re-open the BIOS/BASIC/INT-1Ch root-cause hunt for this trailer
    anomaly.

Implementation: `cassio/framing.py` `_decode_block` absorbs the optional
leading zero-bit pair with a warning; regression tests live in
`cassio/tests/test_framing.py`. All 14 `full+1-try` captures with usable ticks
decode; `try03` remains a separate tick-wrap capture issue.
