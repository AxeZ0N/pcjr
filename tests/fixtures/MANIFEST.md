# Fixture Manifest

| Fixture | Path & Files | Command / Payload | Header (`name/type/size/seg/off`) | Blocks & Payload | Fill | Notes |
|---|---|---|---|---|---|---|
| `empty` | `fixtures/empty/` (`empty.raw`, `source.bas`) | `SAVE "EMPTY", A` | `EMPTY/0x40/0/0/0` | 2 blocks; 0 B (`len 0x01`) | `0x31` | `FIX-01`; defaults (`150/5000/15.0`) unverified |
| `ascii` | `fixtures/ascii/` (`ascii.raw`, `source.bas`) | `SAVE "ASCII", A` | `ASCII/0x40/0/0/0` | 2 blocks; 25 B `10 PRINT("Hello world!")\r` | `0x49` | 25 B paren form is truth; defaults unverified |
| `token` | `fixtures/token/` (`token.raw`, `source.bas`) | `SAVE "TOKEN"` | `TOKEN/0x80/23/0x0060/0x12fc` | 2 blocks; opaque | `0x0a` | `0x11` length vs `23` size open |
| `protected` | `fixtures/protected/` (`protect.raw`, `source.bas`) | `SAVE "PROTECT", P` | `PROTECT/0xa0/23/0x0060/0x12fc` | 2 blocks; 189 B opaque | `0x0a` | `protect.raw` filename; `0xa0` outside `FileType` |
| `full-2` | `fixtures/full-2/` (`full-2.raw`, `source.bas`) | `SAVE "FULL-2", A` | `FULL-2/0x40/0/0/0` | 2 blocks; 254 B | `0x53` | Confirmed on `150/5000/15.0` defaults |
| `full-1` | `fixtures/full-1/` (`full-1.raw`, `source.bas`) | `SAVE "FULL-1", A` | `FULL-1/0x40/0/0/0` | 3 blocks; 255 B + empty final | `0x31` | Confirmed on `150/5000/15.0` defaults |
| `full` | `fixtures/full/` (`full.raw`, `source.bas`) | `SAVE "FULL", A` | `FULL/0x40/0/0/0` | 3 blocks; 255 + 1 B | `0x30` | Confirmed on `150/5000/15.0` defaults; offset-140 diff vs source (`FIX-02`) |
| `full+1` | `fixtures/full+1/` (`full+1.raw`, `source.bas`) | `SAVE "FULL+1", A` | `FULL+1/0x40/0/0/0` | 3 blocks; 255 + 2 B | `0x20` | Confirmed on `150/5000/15.0` defaults; offset-140 diff vs source (`FIX-03`) |
| `multi` | `fixtures/multi/` (`multi.raw`, `multi.bas`) | `SAVE "MULTI", A` | `MULTI/0x40/0/0/0` | 4 blocks; 255 + 255 + 240 = 750 B | `0x68` | `FIX-04`; `multi.bas` vs `source.bas`; defaults unverified |
| `binary` | `fixtures/binary/` (`binary.raw` = `binary-recheck` `0xB800`, `source.bas`) | `--payload $'def seg= &hb800\nbsave "BINARY", 0, &h1000'` | `BINARY/0x01/4096/0xB800/0` | 1 header + 16-chunk frame (`[256 B + 2 CRC] x 16`) | — | Needs rename to golden baseline; legacy `0xB806` provenance separate; churning runs in `a_b_tests/` |

## Additional Capture & Screening Evidence

- `&HB800` (color graphics, 16K) vs `&HB000` (monochrome, 4K) screen-memory notes: `BSAVE` payloads vary across captures depending on active VRAM contents, so byte-exact payload diffs are not a reliable standalone pass/fail check without segment/chunk context.
- `binre1..4.raw`: 4/4 clean trailer checks (`SHA-256` tracked in scratch notes); confirms `150/5000/15.0` capture stability across repeated runs.
- `fullb2`: exhibits a trailing `505, 320` us tail; absorbed under `DEC-04` trailer handling rather than treated as a framing failure.
- `full*` headers carry residual `size=0x1000`/`seg=0xb800` from prior `BSAVE` runs even though they are ASCII `SAVE` files; `size/seg/offset` are not payload lengths for these kinds. `binary.raw` likewise holds BSAVE metadata, and its chunk padding vs page alignment is unresolved.
