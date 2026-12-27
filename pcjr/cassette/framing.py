"""Wire-level framing, CRC, and block codecs for the PCjr cassette format.

Stage 1 construct: ``BlockStruct`` (sync + 256-byte data + trailing CRC).
Stage 2 constructs: ``Header`` / ``DataBlock`` / ``BinaryBlock`` (256-byte
schema layouts only; CRC and sync belong to stage 1).

Pilot and trail runs are framing artifacts, not fixed bit counts: any run of
leading 1s before sync (pilot) and any trailing 1s after a block (trail) is
ignored by decoders.
"""

from __future__ import annotations

from typing import Iterable, Iterator, TypeAlias

from bitstring import Bits, Reader
from construct import (
    Bitwise,
    BitsInteger,
    Bytes,
    Bytewise,
    Checksum,
    ChecksumError,
    Const,
    Padding,
    Struct,
    this,
)
import construct as cs

# --- Wire constants --------------------------------------------------------

BLOCK_SIZE: int = 519
SYNC_PATTERN: Bits = Bits("0b0, 0x16")

SYNC_BITS: int = len(SYNC_PATTERN)
DATA_BYTES: int = 256
CRC_BITS: int = 16

# A transmitted segment: framed wire bits ready to be FSK-modulated.
TxSegment: TypeAlias = Bits

# --- CRC -------------------------------------------------------------------

def crc16(data: bytes) -> bytes:
    """Return the complemented, big-endian CRC-16-CCITT of data (reference)."""
    rem = 0xFFFF
    for byte in data:
        m = ((rem >> 8) ^ byte) & 0xFF
        m ^= m >> 4
        rem = ((rem << 8) ^ (m << 12) ^ (m << 5) ^ m) & 0xFFFF
    return (~rem & 0xFFFF).to_bytes(2, "big")


def crc16_ccitt(data: bytes) -> int:
    """Return the wire CRC-16-CCITT value as an int (same bytes as crc16)."""
    return int.from_bytes(crc16(data), "big")


# --- Stage 1: wire frame ---------------------------------------------------

BlockStruct: cs.Construct = Bitwise(
    Struct(
        "sync" / Const(SYNC_PATTERN.uint, BitsInteger(SYNC_BITS)),
        "data" / Bytewise(Bytes(DATA_BYTES)),
        "crc" / Checksum(Bytewise(Bytes(2)), crc16, this.data),
        "pad" / Padding(7),  # frames are 2073 bits; Bitwise needs byte total
    )
)

BODY_BITS: int = (DATA_BYTES + 2) * 8
FRAME_BITS: int = SYNC_BITS + BODY_BITS
PILOT_BITS: int = 2048
TRAIL_BITS: int = 30


# --- Stage 2: payload layouts ----------------------------------------------

Header = Struct(
    "flag" / Bytes(1),
    "name" / Bytes(8),
    "kind" / Bytes(1),
    "size" / Bytes(2),
    "seg" / Bytes(2),
    "offset" / Bytes(2),
    "reserved" / Bytes(1),
    "payload" / Bytes(239),
)

DataBlock = Struct(
    "size" / Bytes(1),
    "data" / Bytes(255),
)

BinaryBlock = Struct(
    "data" / Bytes(256),
)

HEADER_FLAG: int = 0xA5
KIND_BINARY: int = 0x01
KIND_ASCII: int = 0x40
KIND_TOKEN: int = 0x80
KIND_PROTECTED: int = 0xA0


def data_block_content(data: bytes) -> bytes:
    """Extract content from a 256-byte DataBlock body.

    size 0 means 255 content bytes; size n >= 1 yields n - 1 bytes
    (size 1 is the stop byte alone, i.e. empty).
    """
    size = data[0]
    used = 255 if size == 0 else size - 1
    return data[1:1 + used]


def build_data_block(content: bytes, fill: int = 0) -> bytes:
    """Build a 256-byte DataBlock body with single-byte fill padding."""
    used = len(content)
    if used > 255:
        raise ValueError("data block content exceeds 255 bytes")
    size = 0 if used == 255 else used + 1
    body = content.ljust(255, bytes([fill]))
    return bytes([size]) + body


def build_binary_block(content: bytes) -> bytes:
    """Build a 256-byte BinaryBlock; short chunks repeat their last byte."""
    if len(content) > 256:
        raise ValueError("binary block content exceeds 256 bytes")
    pad = content[-1:] or b"\x00"
    return content.ljust(256, pad)


def build_header(
    name: str,
    kind: int,
    size: int = 0,
    seg: int = 0,
    offset: int = 0,
) -> bytes:
    """Build a 256-byte Header body; 2-byte fields are little-endian."""
    name_bytes = name.encode()[:8].ljust(8, b" ")
    return (
        bytes([HEADER_FLAG]) + name_bytes + bytes([kind])
        + size.to_bytes(2, "little")
        + seg.to_bytes(2, "little")
        + offset.to_bytes(2, "little")
        + b"\x00" + b"\x01" * 239
    )


def chunk_file(
    data: bytes,
    payload_size: int = 255,
    *,
    binary: bool = False,
) -> Iterator[bytes]:
    """Yield 256-byte DataBlock or BinaryBlock bodies for data.

    Text chunks use ``payload_size`` bytes; empty input yields one empty
    block, and a full final chunk is followed by an empty terminator.
    Binary chunks are fixed 256 bytes; empty input yields one zero-filled
    block and a short final chunk repeats its last byte.
    """
    if binary:
        chunks = [
            data[i:i + 256]
            for i in range(0, len(data), 256)
        ] or [b""]
        for chunk in chunks:
            yield build_binary_block(chunk)
        return

    if not 1 <= payload_size <= 255:
        raise ValueError("payload_size must be 1..255")
    chunks = [
        data[i:i + payload_size]
        for i in range(0, len(data), payload_size)
    ] or [b""]
    if len(chunks[-1]) == payload_size:
        chunks.append(b"")
    for chunk in chunks:
        yield build_data_block(chunk)


# --- Codec stubs -----------------------------------------------------------

def find_sync(stream: Reader) -> bool:
    """Advance ``stream`` past ``SYNC_PATTERN``.

    Returns True if the sync pattern was found (stream now positioned at the
    start of the body), False if the stream is exhausted.
    """
    return stream.seek_past(SYNC_PATTERN)


def _parse_body(body: Bits) -> cs.Container:
    """Parse one sync-less 258-byte body via BlockStruct."""
    frame = SYNC_PATTERN + body
    frame += Bits.from_zeros(-len(frame) % 8)
    return BlockStruct.parse(frame.tobytes())


def decode_burst(burst: Bits) -> Iterator[cs.Container]:
    """Yield stage-1 body containers from a demodulated burst.

    Finds sync, then greedily parses 258-byte bodies (chained without sync in
    binary bursts) until the CRC fails or fewer than 2064 bits remain, then
    resumes scanning for the next sync.
    """
    reader = Reader(burst)
    while find_sync(reader):
        # Greedy chain until a body fails CRC or runs past the burst end.
        while len(burst) - reader.pos >= BODY_BITS:
            body = burst[reader.pos:reader.pos + BODY_BITS]
            try:
                parsed = _parse_body(body)
            except ChecksumError:
                break

            yield parsed
            reader.pos += BODY_BITS


def encode_burst(bodies: Iterable[bytes]) -> TxSegment:
    """Frame 256-byte bodies into one burst: pilot + sync + bodies + trail."""
    parts = [
        Bits("0b" + "1" * PILOT_BITS),
        SYNC_PATTERN,
    ]

    for body in bodies:
        frame = BlockStruct.build({
            "sync": SYNC_PATTERN.uint,
            "data": body,
            "crc": crc16(body),
        })
        parts.append(Bits.from_bytes(frame)[SYNC_BITS:FRAME_BITS])

    parts.append(Bits("0b" + "1" * TRAIL_BITS))
    return Bits().join(parts)


def encode_blocks(
    groups: Iterable[Iterable[bytes]],
) -> Iterator[TxSegment]:
    """Frame each group of 256-byte bodies as its own burst segment."""
    for bodies in groups:
        yield encode_burst(bodies)


def assemble_file(blocks: Iterable[cs.Container]) -> dict:
    """Interpret decoded stage-1 blocks as a file, flagging anomalies.

    Header metadata is exposed as evidence, never trusted to trim payload.
    """
    blocks = list(blocks)
    if not blocks:
        raise ValueError("no blocks to assemble")

    h = Header.parse(blocks[0].data)
    kind = h.kind[0]
    size = int.from_bytes(h.size, "little")
    seg = int.from_bytes(h.seg, "little")
    offset = int.from_bytes(h.offset, "little")
    header = {
        "flag": h.flag[0],
        "name": h.name.rstrip(b" ").decode("ascii", "replace"),
        "kind": kind,
        "size": size,
        "seg": seg,
        "offset": offset,
        "reserved": h.reserved[0],
        "payload": h.payload,
    }
    flags = []
    if header["flag"] != HEADER_FLAG:
        flags.append(f"unexpected flag 0x{header['flag']:02x}")

    if kind == KIND_BINARY:
        # Raw chunks untrimmed; header size may reflect padding/alignment.
        payload = b"".join(b.data for b in blocks[1:])
        if size != len(payload):
            flags.append(
                f"binary header size {size} != observed {len(payload)}"
            )
        if len(payload) % 256:
            flags.append("binary payload not a whole number of blocks")
    elif kind in (KIND_ASCII, KIND_TOKEN, KIND_PROTECTED):
        payload = b"".join(
            data_block_content(b.data) for b in blocks[1:]
        )
        if size:
            flags.append(f"nonzero header size {size} (residual metadata)")
        if seg or offset:
            flags.append(f"nonzero seg/offset {seg:#x}/{offset:#x}")
    else:
        flags.append(f"unknown kind 0x{kind:02x}")
        payload = b""

    return {"header": header, "payload": payload, "flags": flags}
