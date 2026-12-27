;==============================================================================
; PCJRRAW.ASM
; PCjr raw IR front-end observation routine (research track, step 1)
;
; Target   : Intel 8088, 16-bit real mode, PCjr (Model 4860)
; Syntax   : MASM/TASM
; Entry    : Far CALL from IBM Cartridge BASIC:
;              DEF SEG = machine-code segment
;              O = VARPTR(A(0))
;              CALL O
; Exit     : Far RETF (0CBh)
;
; IMPORTANT -- this is a RESEARCH routine, not an emulator feature.
;
; The goal of this first routine is ONLY to answer one question:
;   "Does the candidate raw IR input, port 62h bit 6, actually toggle
;    when a frame is received?"
;
; It samples the line in a tight 8088 polling loop and counts low->high
; (rising) and high->low (falling) transitions. It deliberately does NOT
; use the 8253 timer, because the PCjr timer port map is still unverified.
; Once port 62h bit 6 is confirmed active, the next step is to verify the
; 8253 timer ports and add edge timestamps.
;
;==============================================================================

;------------------------------------------------------------------------------
; VERIFY: The candidate raw IR input is port 62h, bit 6 (mask 40h).
; This assumption comes from BIOS OCR text and has NOT yet been directly
; observed on hardware. Confirm against:
;   IBM PCjr Technical Reference (November 1983, First Edition Revised)
; before trusting results from this routine.
;------------------------------------------------------------------------------
PORT_C   EQU 062h              ; VERIFY: PCjr raw IR input port
IR_BIT   EQU 040h              ; VERIFY: bit 6 = 40h mask

; Number of polling iterations in the capture window.
; At ~4.77 MHz this is roughly 100-200 ms, long enough to observe several
; stock frames at 50 chars/sec. Coarse on purpose; adjust after first test.
CAPTURE_LOOPS EQU 30000        ; 0x7530

; Result storage offsets.
; The machine code is POKEd at A(0). Results are stored 128 bytes past the
; start so they do not overwrite the currently executing code.
;   byte offset 128 = A(64) low  = status
;   byte offset 130 = A(65) low  = rising edge count
;   byte offset 132 = A(66) low  = falling edge count
RESULT_STATUS  EQU 080h
RESULT_RISING  EQU 082h
RESULT_FALLING EQU 084h

CODE_SEG SEGMENT PARA PUBLIC 'CODE'
    ASSUME CS:CODE_SEG, DS
