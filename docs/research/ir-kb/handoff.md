# PCJrduino Session Handoff — Layout A / WAIT1 (v1)

Date: 2026-08-19
Session status: TERMINATED EARLY by operator + assistant agreement.
Reason: assistant memory-recall failure produced contradictory test advice.

## Scope that was active

Extend the proven T2 anchor toward a stable, hot-swap-capable capture
architecture ("Layout A") and reach the wait-for-first-edge primitive
needed before edge detection.

## What is green (do not re-litigate)

Layout A header/sub-block contract is proven through real hardware:

- A1: header self-locates once at offset 0; sub-block writes via BP. PASS.
- A2: hot-swap data slot at fixed code-space offset; one DATA edit changes
  result with zero code changes. PASS.
- A3: record-size and capacity read from data slots; fill loop uses them.
  PASS (hot-swap verified).
- A4: one IN from 62h, port address read from data slot. PASS idle bit6=0.

Layout A rules that are now proven:

- Header owns self-location exactly once:
  PUSH CS / POP DS / PUSH BP / CALL get_ip / POP BP / LEA BP,[BP+7Ah]
  -> BP = O+128.
- Sub-blocks receive BP and NEVER re-derive it.
- Schema/params live in data slots after RETF, addressed as [BP-const].
- Result base is always O+128; record area is O+130+.

## What is inconclusive (do not treat as pass or fail)

A5: bounded level-sampling loop counting bit6=1 reads.

Observed:

- Idle: bit6_ones=0 (weak gate only).
- Manual h press: 0. Held h: 0. Both correct — stimulus ended before the
  CALL O window.
- Held Enter through RUN: bit6_ones=2, plus NMI storm (~30 buffered Enters),
  slow scroll. First legitimate non-idle proof.

Verdict: IN path works; level sampling over a fixed window is the wrong
primitive for a non-idle gate. Mark A5 inconclusive and move on.

## What was emitted but NOT yet run

WAIT1: bounded wait-for-first-edge with timeout from data slot.

Contract:

    return: RETURNED OK
    edge_flag word at O+128: 0 idle / 1 stimulus
    poll_count word at O+130: =30000 idle / <30000 stimulus

WAIT1 is a diff against the last known LAYA5 listing.

## CRITICAL CORRECTION (the failure)

The assistant told the operator to use Pi streaming as the "clean" stimulus
leg because it streams hands-free. That is WRONG and contradicts stored
memory `pcjr_input_source`:

- ALL PCjr keyboard input arrives via the IR module.
- Pi passthrough is the same input channel as the physical keyboard.
- Every received frame goes through the keyboard NMI path (Rule 7).
- There is NO "clean stimulus" path while the stock BIOS decodes frames.

Consequence for WAIT1/WAIT2 design:

- Any Pi or key stimulus will generate NMI load and may leave buffered
  scancodes that BASIC drains after RETF.
- Wait-for-edge remains the correct primitive, but the test protocol must
  be NMI-aware: expect buffered key bleed after RETF, not "clean" return.
- Do not use the phrase "clean stimulus" for any Pi/key input.

This lapse triggered early termination. See meta observations below.

## Proven contracts (quick refs)

- Bridge: DEF SEG / O=VARPTR(A(0)) / CALL O.
- Machine entry: PUSH CS / POP DS ... far RETF (0CBh).
- Results: O+128 via self-location. Never hardcoded DS offsets.
- Loader: sentinel -1. Never count-based.
- Reserved word trap: ON is reserved. Use ONES.
- Delivery format: terse line-number diffs/insertions, NOT full listings.

## Frozen anchors

- T2: last verified capture core. Byte-frozen, offset 0. Re-verify per its
  protocol if transport behavior is suspect.
- IRPING: run FIRST if IR transport is suspect.

## Meta observations for next LLM

1. This session ran too long and the assistant emitted protocol advice that
   silently contradicted an established, stored fact. The error was not a new
   hallucination — it was a recall failure on already-known constraints.
2. Before emitting test-protocol or design advice, re-check the active
   constraints. One contradiction invalidates trust faster than one unknown.
3. Keep the next session narrow. Define scope up front. Stop when scope is
   done. Do not extend.

## WAIT1 diff (against LAYA5)

Replace line 30:

    30 I=0:O=0:X$="":D=0:EF=0:PL=0

Replace lines 150-187:

    150 EF=PEEK(VARPTR(A(0))+128)+256*PEEK(VARPTR(A(0))+129)
    160 PL=PEEK(VARPTR(A(0))+130)+256*PEEK(VARPTR(A(0))+131)
    170 PRINT "edge_flag=";EF;" poll_count=";PL
    180 IF EF=0 AND PL=30000 THEN PRINT "STAGE WAIT1 IDLE PASS":GOTO 190
    185 IF EF=1 AND PL<30000 THEN PRINT "STAGE WAIT1 STIM PASS":GOTO 190
    187 PRINT "STAGE WAIT1 FAIL"

Replace lines 1000-1060:

    1000 DATA &H0E,&H1F,&H55,&HE8,&H00,&H00,&H5D,&H8D,&HAE,&H7A
    1010 DATA &H00,&H31,&HF6,&HB6,&H00,&H8A,&H56,&HB9,&HEC,&H24
    1020 DATA &H40,&H88,&HC3,&H8B,&H4E,&HBA,&HEC,&H24,&H40,&H46
    1030 DATA &H3A,&HC3,&H75,&H0C,&HE2,&HF6,&H31,&HC0,&H89,&H46
    1040 DATA &H00,&H89,&H76,&H02,&HEB,&H09,&HB8,&H01,&H00,&H89
    1050 DATA &H46,&H00,&H89,&H76,&H02,&H5D,&HCB,&H62,&H30,&H75
    1060 DATA -1

Loaded = 60 bytes.

## Recovery rules

- Hang = cold power-cycle only.
- Suspect transport = IRPING first.
- Never: CALL ABSOLUTE, USR0, CGA planar code, OUT 61h toggles, IBM PC ROM
  addresses, count-based loaders, hardcoded DS result offsets, variables
  created after VARPTR(A(0)).
