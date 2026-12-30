# PCjr display buffer and BLOAD behavior

Documentary findings on how the PCjr display works and what the available
sources say about loading memory images into screen RAM. These are corpus
findings, not yet a record of live hardware observations. Citation IDs in
brackets refer to the source index used by the local `pcjr-rag` corpus.
For the SSH/IR/cassette commands used to run hardware checks and recover
the control box, see
[`../pcjrduino-command-guide.md`](../pcjrduino-command-guide.md).

## Key findings

### The PCjr has no separate video RAM

The display buffer is ordinary main RAM. The PCjr divides its RAM into 16K
pages and uses two registers to map it:

- The **CRT page register** selects the 16K page being displayed.
- The **processor page register** selects the 16K page aliased at `B8000`.

> “The 8088 can access the memory by reading from and writing to address
> locations hex 00000 to 1FFFF … or by reading from or writing to the
> 16K-byte region starting at address hex B8000. The page affected by a
> read or write operation is determined by the processor's page register …
> The page that the video information is taken from is determined by the
> CRT page register.” `[techref:000228, p. 73 / 2-47]`

The PCjr redirects CGA-style `B8000` accesses to a RAM page rather than
providing CGA's dedicated memory:

> “The IBM PCjr has special hardware to redirect hex B8000 addressing to
> any specific 16K-byte block of its user memory.” `[techref:001393,
> p. 331 / 4-15]`

After a BIOS mode set, both registers normally select the high end of RAM:

- 128K system: page 7, `1C000`–`1FFFF`.
- 64K system: page 3, `0C000`–`0FFFF`.

Some software can change these registers independently, so `B800:0` is not
guaranteed to be the displayed page unless the CRT page and processor page
still agree. `CRT_START` can also give a nonzero start offset inside the
displayed page. `[BIOS listing 3145–3164, 3224–3242; techref:000228–000229,
p. 73]`

`B000` is not a PCjr monochrome buffer. The PCjr does not support IBM PC
monochrome display addressing, and its memory map reserves the region below
`B8000` for future video rather than a second display buffer.
`[techref:000124, p. 46; 000205, p. 69; 001393–001405, pp. 331–334]`

In the 32K graphics modes, `B800` reaches only the first 16K. The BIOS uses
a page-derived segment (normally `1800H`) to access the full 32K buffer:

> “IN MODES USING A 32K REGEN (9 AND A), ACCESS THROUGH THE CPU REGISTER BY
> USE OF B800H SEGMENT VALUE ONLY REACHES THE FIRST 16K.” `[BIOS listing
> 2847–2852]`

### Supported modes and buffer sizes

| BIOS mode | Display | Buffer used | Organization |
|---|---|---:|---|
| 0, 1 | 40×25 text | 2,048 bytes | Two bytes per cell |
| 2, 3 | 80×25 text | 4,096 bytes | Two bytes per cell; 128K required |
| 4, 5 | 320×200, 4 colors | 16,384 bytes | Two banks of 8,000 bytes |
| 6 | 640×200, 2 colors | 16,384 bytes | Two banks of 8,000 bytes |
| 8 | 160×200, 16 colors | 16,384 bytes | Two banks of 8,000 bytes |
| 9 | 320×200, 16 colors | 32,768 bytes | Four banks of 8,000 bytes; 128K required |
| A | 640×200, 4 colors | 32,768 bytes | Four banks of 8,000 bytes; 128K required |

On a 64K system, the BIOS falls back to mode 0 for modes requiring 128K.
`[BIOS listing 2971–2982, 3025–3041]`

## Text mode

Each character cell is two bytes, character first and attribute second:

> “Every display-character position in the alphanumeric mode is defined by
> two bytes in the system read/write memory … Display Character Code Byte |
> Attribute Byte.” `[techref:000252–000253, p. 80]`

The BIOS computes the offset as:

```text
offset = (row * columns + column) * 2
```

for zero-based row and column. `[BIOS listing 6555–6564]`

| Width | Bytes per row | Used bytes | Page size |
|---|---:|---:|---:|
| 40 columns | 80 | 2,000 (`0x7D0`) | 2,048 (`0x800`) |
| 80 columns | 160 | 4,000 (`0xFA0`) | 4,096 (`0x1000`) |

The remaining 48 or 96 bytes are padding at the end of the page and are not
displayed. A 16K block holds eight 40-column pages or four 80-column pages.
`[BIOS listing 2972–2975, 3224–3242]`

An offset is a linear byte offset, not a fresh screen origin:

- At `B800:100` in 80-column mode, `256 = 160 + 96`, so the first byte is on
  screen row 2, column 49 in one-based coordinates.
- At `B800:100` in 40-column mode, `256 = 3 × 80 + 16`, so it starts at row
  4, column 9.
- At `B800:160` in 80-column mode, it starts at row 2, column 1.
- An odd offset shifts character/attribute pairing and is unsuitable for a
  text-cell-aligned test.

Loading a multi-cell image from a nonzero offset continues linearly through
subsequent cells and rows; the hardware does not realign it to a row or
column boundary.

## Graphics modes

### 16K modes

Modes 4, 5, 6, and 8 use two banks of 8,000 bytes, with 80 bytes per
scanline:

- `0000`–`1F3F`: even scanlines 0, 2, …, 198.
- `2000`–`3F3F`: odd scanlines 1, 3, …, 199.
- `1F40`–`1FFF` and `3F40`–`3FFF`: unused gaps.

The upper-left pixel is at offset `0000`. For a byte offset `k`:

```text
bank 0, k < 0x1F40:
    scanline = 2 * (k // 80)
    byte in line = k % 80

bank 1, 0x2000 <= k < 0x3F40:
    relative = k - 0x2000
    scanline = 2 * (relative // 80) + 1
    byte in line = relative % 80
```

Thus `B800:100` in a 16K graphics mode is scanline 6, byte 16 of that line,
not a text row. `[techref:000288–000291, pp. 86–87]`

Pixel packing depends on the mode:

- 160×200×16: two 4-bit pixels per byte, high nibble first.
- 320×200×4: four 2-bit pixels per byte, bits 7–6 first.
- 640×200×2: eight 1-bit pixels per byte, MSB first.

### 32K modes

Modes 9 and A use four banks of 8,000 bytes and a 160-byte scanline:

- Bank 0: scanlines 0, 4, 8, …
- Bank 1 at `2000`: scanlines 1, 5, 9, …
- Bank 2 at `4000`: scanlines 2, 6, 10, …
- Bank 3 at `6000`: scanlines 3, 7, 11, …

`B800` exposes only the first two banks of these modes. Modes 9 and A encode
two 4-bit pixels per byte or eight 4-color pixels per even/odd byte pair,
respectively. `[techref:000270–000271, 000283–000294, pp. 84–88; BIOS
listing 2847–2852]`

## Refresh and live-write behavior

The display is continuously scanned from shared RAM, not filled by a DMA
copy from hidden video memory:

- A 6845 CRT controller and Video Gate Array generate video timing and
  addresses.
- The gate array cycles RAM and arbitrates CRT/processor contention.
- The PCjr has no DMA capability.
- CPU RAM accesses incur wait states but are permitted at any time without
  adversely affecting video information, including through `B8000`.
  `[techref:000103, p. 39; 000117, p. 43; 000219, p. 71; 000228–000234,
  pp. 73–75; 001384, pp. 329–330]`

Consequences:

- Direct writes change the displayed image as the raster scans the same
  memory. There is no staging copy to flush.
- The sources do not document CGA-style snow or require waiting for
  horizontal retrace before writing RAM.
- A multi-byte load is not atomic: the image may be visible progressively
  while being written.
- Changing page registers mid-frame can split the display between pages;
  page changes for clean animation and palette changes are recommended
  during vertical retrace.
- Mode changes reset the Video Gate Array and clear the regeneration area;
  they must happen before loading an image intended to remain displayed.
  `[techref:000228–000229, p. 73; 000357, p. 98; BIOS listing 3224–3242]`

## BASIC BLOAD semantics and caveats

The corpus does **not** contain the PCjr-specific BASIC manual. The BASIC
evidence below comes from IBM PC BASIC references, which explicitly warn
PCjr users to use the PCjr BASIC book instead. Treat these as likely but
not PCjr-proven until observed on hardware. `[basic:000001, p. 4]`

The documented generic BASIC rules are:

- `BLOAD filespec [,offset]` loads at the current `DEF SEG` segment plus
  the explicit offset.
- If the offset is omitted, BASIC uses the location recorded by BSAVE.
- The saved-file/BSAVE header is read and discarded; it does not redirect
  the current segment.
- BASIC does not bounds-check the destination.
- Cassette `CAS1:` selects the next `.M` image, and the cassette motor is
  enabled automatically.
  `[basic:000041–000048, pp. 28–30; 000157–000158, pp. 79–80; 000975,
  p. 424]`

The generic disk BASIC discussion also describes a seven-byte BSAVE memory
header. That is not evidence that the PCjr cassette wrapper requires an
extra seven-byte header inside the payload: the cassette format has its
own header block carrying kind, size, segment, and offset. The corpus does
not establish the PCjr-specific relationship between the cassette header
and BLOAD destination; the hardware test below shows that an explicit
BLOAD offset overrides the header's segment and offset.

Direct-mode cassette BLOAD can print skipped/found filename messages on the
display; those messages are suppressed when BLOAD runs from a BASIC program.
In direct mode, returning to the prompt also prints `Ok`, which can overwrite
cells in a freshly loaded screen image. `[basic:000045–000048, pp. 29–30]`

Sending the same address in both the BLOAD command and cassette header, as
the current `pcjr-cassio --binary` implementation does, avoids having to
choose between them for normal use. Hardware tests found that an explicit
`BLOAD` offset uses the command's `DEF SEG` segment and offset, ignoring the
cassette header's segment/offset fields; an omitted offset uses the
cassette header's segment and offset. The header supplies the payload size
in both cases; see the hardware observations below.

## Practical testing implications

- Establish the active text mode and width before loading; changing mode
  afterward clears the buffer.
- Confirm that `B800` maps to the displayed page and that `CRT_START` is
  zero before trusting an offset test.
- For 80×25 text, a 4,000-byte character/attribute image fills the active
  screen. The extra 96 bytes of a 4,096-byte image are outside the displayed
  area.
- Keep text offsets even. Use offset 160 for a row-aligned test at row 2,
  column 1, or offset 256 for the less obvious row 2, column 49 position.
- To avoid status messages, `Ok`, and the prompt modifying the test image,
  run BLOAD from a BASIC program. A persistent loop afterward is only
  needed when the image occupies cells the returned prompt would overwrite;
  BASIC does not repaint the entire buffer.
- Observe both direct-mode and program-mode BLOAD separately. Record what
  appears during the load and what remains afterward; the live display may
  show partial writes.
- Screen results are observational until hardware establishes consistent
  behavior. Arbitrary-memory writes can provide a deterministic check by
  loading into a reserved non-display buffer and reading the bytes back.
- Do not use character/attribute patterns to infer graphics-mode behavior.
  A graphics check needs a pattern appropriate to the bank and pixel layout.

## Source notes

- `techref`: IBM PCjr Technical Reference. PCjr-specific.
- `BIOS listing`: PCjr BIOS listing. PCjr-specific.
- `basic`: IBM BASIC Reference. Generic IBM PC documentation, not the
  PCjr-specific manual.
- Some extracted PDF text contains OCR errors. Ambiguous readings were
  resolved only where surrounding text made the intended value clear.

## Hardware observations so far (2026-12-28)

These are direct observations on the test PCjr, separate from the
documentary findings above.

- `WIDTH 40 : CLS : SCREEN 0` is the preferred reset sequence before screen
  tests.
- Direct-mode `POKE` through `DEF SEG=&HB800` does change the active display.
- Forty-column text mode is active. Writing characters at offsets
  `80*N` for consecutive `N` produces consecutive text rows, confirming the
  80-byte row stride and the cell-offset formula above.
- The POKEs must be grouped in one execution unit, such as a single-line
  `FOR` loop or a program. Entering each POKE as a separate direct command
  staggers the apparent result because the intervening prompts, cursor
  movement, and possible scrolling change the screen between writes.
- BASIC redraws only the cells needed by its own draw operations rather
  than repainting the whole buffer. A program that stays in a loop after
  BLOAD is therefore only needed when the loaded image occupies cells that
  the returned prompt or `Ok` would otherwise overwrite.
- The default display after the reset sequence is white text on a black
  background, matching ordinary typed BASIC text. A white-on-black pattern
  therefore does not by itself prove attribute-byte placement.
- BLOAD writes visibly to the screen while the cassette data is being
  received. A 16-row image appeared progressively from left to right and
  top to bottom, 40 characters per line.
- BLOAD offsets are zero-based byte offsets. In 40-column text, offset 1200
  started at row 16, column 1; 1202 shifted the image one character cell to
  the right; 1280 shifted it one row down.
- BLOAD honors the header's payload size. An 80-byte image wrote one
  80-byte row; it did not write the 176 bytes used to pad the cassette
  block to 256 bytes.
- Direct-mode BLOAD displayed the typed commands and a cassette message
  naming the `.M` file. After the load returned to BASIC, `Ok` overwrote the
  first three cells of the loaded row at the cursor position. The rest of
  the loaded region remained intact, confirming that BASIC repaints only
  affected cells.
- Program-mode BLOAD produced no cassette message, `Ok`, or prompt. A
  program looping after BLOAD preserved the full image; the progressive
  fill was visible throughout playback.
- Loading a byte-sequence image into the non-displayed next text page at
  offset 2048 produced no visible screen change. `PEEK` read back the
  expected `0, 1, 2, 128, 255`, confirming byte-exact loading at the
  explicit segment and offset.
- Mismatched-address test: header `B810:3072`, payload size 4, bytes
  `17, 34, 51, 68`; command `DEF SEG=&HB800` + `BLOAD "CAS1:",2048`.
  Four candidate locations in the non-displayed pages were prefilled with
  distinct sentinels (`2048`→170, `2304`→187, `3072`→204, `3328`→221).
  After loading, `PEEK` read `17, 34, 51, 68` at 2048..2051 while 2304,
  3072, and 3328 still held their sentinels. The explicit command segment
  and offset therefore control the destination; the cassette header
  segment and offset do not override them (the header still supplies the
  payload size, as above).
- Omitted-offset test: header `BA00:3072`, payload size 4, bytes
  `17, 34, 51, 68`; command `DEF SEG=&HB900` + `BLOAD "CAS1:"` with no
  offset. Four candidates in `B800`-relative non-displayed memory were
  prefilled: 4096→11, 7168→22, 8192→33, 11264→44. Reading with
  `DEF SEG=&HB800` after the load showed `17, 34, 51, 68` at 11264..11267
  (physical `BA00:3072`), while 4096, 7168, and 8192 kept their sentinels.
  Thus the omitted offset uses both the header segment and header offset,
  not the current `DEF SEG`. The first readback was shifted because it did
  not restore `DEF SEG=&HB800` after the `DEF SEG=&HB900` command.
- Paging shadows after `WIDTH 40 : CLS : SCREEN 0`: `DEF SEG=&H40` read
  `PAGDAT=63` (`3Fh`: CRT page 7, CPU page 7, text address mode),
  `CRT_START=0`, `CRT_LEN=2048`, `ACTIVE_PAGE=0`, and `CRT_MODE` 0/1
  (40-column text).
- Visual-page switch: `PAGE1` was written into the second 2K text page at
  `B800` offset 3168 while page 0 displayed `PAGE0`. `SCREEN ,,1,1`
  displayed `PAGE1` and the shadows read `PAGDAT=63`, `CRT_START=2048`,
  `CRT_LEN=2048`, `ACTIVE_PAGE=1`. The switch therefore changes
  `CRT_START` within the same 16K bank; it did not change the CRT/CPU page
  register.

## Hardware audit checklist (5+1, pared down)

- [x] **Display mapping:** In the chosen mode, does a direct `POKE` through
  `B800` appear on the active screen at the expected cell, and what are the
  actual mode, width, page mapping, and `CRT_START`?
  - Confirmed: direct POKE is visible; 40-column mode is active; grouped
    writes at 80-byte intervals occupy consecutive rows. Read separately
    from BIOS shadows: `PAGDAT=3Fh` (CRT page 7, CPU page 7), `CRT_START=0`,
    `CRT_LEN=2048`, `ACTIVE_PAGE=0`. `SCREEN ,,1,1` displayed the
    prewritten page 1 and set `CRT_START=2048`, `ACTIVE_PAGE=1` with
    `PAGDAT` still `3Fh`.
- [ ] **Full-page text write:** Does a full character/attribute image at
  `B800:0` land correctly, and does the display reveal progressive writes
  or an apparent single update?
  - Progressive row-by-row writes are confirmed over rows 10–25, so the
    second part is answered: the display updates progressively rather than
    appearing as a single update. A complete image starting at offset 0 has
    not yet been tested.
- [x] **Direct-mode BLOAD:** What cassette messages, prompt, `Ok`, or cursor
  effects appear before, during, and after BLOAD, and do any of them alter
  the final image in RAM or only on the display?
  - Confirmed: the commands and a `<name> .M found.` message appear;
    returning to direct mode prints `Ok` and overwrites the cells at the
    cursor (three cells in this run). The cursor remained over the next
    loaded row without further writes.
- [x] **Program-mode BLOAD:** Does running BLOAD from a BASIC program that
  stays running suppress status messages and preserve the complete final
  image?
  - Confirmed: no cassette message, `Ok`, or prompt appeared, and the
    looping program preserved the full image while writes progressed
    left-to-right and top-to-bottom.
- [x] **Nonzero offset:** Does a row-sized image at a nonzero offset land at
  the calculated position without changing neighboring cells?
  - Confirmed with byte offsets 1200, 1202, and 1280: 1200 is row 16,
    column 1, 1202 shifts one cell right, and 1280 shifts one row down.
- [x] **Non-display correctness (+1):** Does an image loaded into a reserved
  non-display buffer read back byte-identical using an explicit
  segment/offset?
  - Confirmed on the non-displayed next text page at offset 2048; PEEK
    returned `0, 1, 2, 128, 255` as loaded. The mismatched-address test
    confirmed that an explicit BLOAD segment/offset controls the
    destination; header `B810:3072` and command `B800:2048` wrote at 2048,
    not 2304/3072/3328. The omitted-offset test confirmed that
    `BLOAD "CAS1:"` uses the header segment and offset (`BA00:3072` wrote
    at B800-relative 11264).
