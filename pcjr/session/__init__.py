"""Session/control layer: PCjr BASIC prompts and save/load orchestration."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from time import sleep
from typing import Callable, Iterable, Iterator

from ..cassette.framing import (
    KIND_ASCII,
    KIND_BINARY,
    TxSegment,
    assemble_file,
    build_header,
    chunk_file,
    decode_burst,
    encode_blocks,
)
from ..cassette.modem import edges_to_bits, segments_duration_us
from ..waveform.raw import raw_ticks_to_deltas

_PROMPT_SETTLE_S = 0.5

logger = logging.getLogger(__name__)


def _save_prompt(args) -> str:
    """Return the BASIC text to type for live save capture."""
    if args.payload is not None:
        prompt = args.payload
        if not prompt.endswith(("\n", "\r")):
            prompt += "\n"
        return prompt
    suffix = "" if args.mode == "token" else f", {args.mode}"
    return f'SAVE "{args.name}"{suffix}\n'


def _load_prompt(args) -> str:
    """Return the BASIC text to type for live load transmission."""
    if not args.binary:
        return 'LOAD "CAS1:"\n'
    return (
        f"DEF SEG=&H{args.seg:04X}\n"
        f'BLOAD "CAS1:",{args.offset}\n'
    )


def open_edge_source(args) -> Iterator[int]:
    """Open an edge-delta source for ``cmd_save``."""
    if args.input is not None:
        logger.info("save: replaying raw ticks from %s", args.input)
        logger.debug("open_edge_source replay input=%s", args.input)
        if not args.input.endswith(".raw"):
            raise ValueError("save --input must be a .raw tick log")
        return raw_ticks_to_deltas(args.input)

    from ..ir.emulator import PCjrEmulator
    from ..cassette.transport import PigpioRadio

    def live_edges() -> Iterator[int]:
        logger.debug(
            "open_edge_source live rx_pin=%d name=%r mode=%r payload=%r "
            "timeout=%s",
            args.rx_pin, args.name, args.mode, args.payload, args.timeout,
        )
        logger.info("save: connecting PCjr emulator and pigpio radio")
        emu = PCjrEmulator()
        emu.connect()
        try:
            radio = PigpioRadio(rx_pin=args.rx_pin)
            prompt = _save_prompt(args)
            logger.debug("open_edge_source prompt=%r", prompt)
            logger.info(
                "save: sending %s prompt and waiting for capture",
                "custom payload" if args.payload is not None else "SAVE",
            )
            yield from radio.capture_edges(
                args.timeout,
                on_armed=lambda: emu.send_text(prompt),
            )
            logger.info("save: capture complete")
            logger.debug("open_edge_source capture complete")
        finally:
            logger.info("save: closing PCjr emulator")
            logger.debug("open_edge_source closing emulator")
            emu.close()

    return live_edges()


def open_tx_sink(args) -> Callable[[Iterable[TxSegment]], None]:
    """Open a transmission sink for ``cmd_load``."""
    from ..ir.emulator import PCjrEmulator
    from ..cassette.transport import PigpioRadio

    def live_transmit(segments: Iterable[TxSegment]) -> None:
        logger.debug("open_tx_sink live tx_pin=%d", args.tx_pin)
        logger.info("load: connecting PCjr emulator and pigpio radio")
        emu = PCjrEmulator()
        emu.connect()
        try:
            radio = PigpioRadio(tx_pin=args.tx_pin)
            logger.debug(
                "open_tx_sink radio ready connected=%r",
                getattr(radio.pi, "connected", None),
            )
            prompt = _load_prompt(args)
            logger.info(
                "load: sending %s prompt", "BLOAD" if args.binary else "LOAD"
            )
            logger.debug("open_tx_sink prompt=%r", prompt)
            emu.send_text(prompt)
            logger.debug("open_tx_sink settle_s=%s", _PROMPT_SETTLE_S)
            sleep(_PROMPT_SETTLE_S)
            logger.info("load: transmitting encoded cassette audio")
            logger.debug("open_tx_sink transmit start")
            radio.transmit(segments)
            logger.info("load: transmission complete")
            logger.debug("open_tx_sink transmit complete")
        finally:
            logger.info("load: closing PCjr emulator")
            logger.debug("open_tx_sink closing emulator")
            emu.close()

    return live_transmit


def cmd_save(args) -> None:
    """Capture cassette audio edges and stream decoded blocks to disk."""
    logger.debug("cmd_save start output=%s", args.output)
    source = open_edge_source(args)
    blocks = [
        block
        for burst in edges_to_bits(source)
        for block in decode_burst(burst)
    ]
    logger.debug("cmd_save decoded blocks=%d", len(blocks))
    result = assemble_file(blocks)
    header = result["header"]
    logger.debug(
        "cmd_save header name=%r kind=0x%02x size=%d flags=%s payload=%d",
        header["name"], header["kind"], header["size"],
        result["flags"], len(result["payload"]),
    )
    for flag in result["flags"]:
        print(f"warning: {flag}", file=sys.stderr)
    logger.info(
        "save: decoded %d block(s), %d payload byte(s)",
        len(blocks), len(result["payload"]),
    )
    Path(args.output).write_bytes(result["payload"])
    logger.info("save: wrote %s", args.output)
    logger.debug(
        "cmd_save wrote output=%s bytes=%d",
        args.output, len(result["payload"]),
    )


def cmd_load(args) -> None:
    """Chunk a file, encode blocks, and transmit them to the cassette port."""
    data = Path(args.input).read_bytes()
    if not args.binary:
        data = data.replace(b"\r\n", b"\r").replace(b"\n", b"\r")
    name = args.name or Path(args.input).stem
    logger.debug(
        "cmd_load input=%s bytes=%d name=%r binary=%r seg=%r offset=%r",
        args.input, len(data), name, args.binary, args.seg, args.offset,
    )
    if args.binary:
        if len(data) > 0xFFFF:
            raise ValueError(
                "binary load payload exceeds 65535-byte header limit"
            )
        kind = KIND_BINARY
        header = build_header(
            name, kind, size=len(data), seg=args.seg, offset=args.offset
        )
    else:
        kind = KIND_ASCII
        header = build_header(name, kind)
    bodies = list(chunk_file(data, binary=args.binary))
    groups = (
        [[header], bodies]
        if args.binary
        else [[header], *[[body] for body in bodies]]
    )
    logger.info(
        "load: encoding %s (%d byte(s), %d data block(s)) as %s",
        args.input, len(data), len(bodies),
        "binary" if args.binary else "ASCII",
    )
    logger.debug(
        "cmd_load header_kind=0x%02x bodies=%d body_sizes=%s",
        kind, len(bodies), [len(body) for body in bodies],
    )
    segments = list(encode_blocks(groups))
    logger.info("load: encoded %d segment(s)", len(segments))
    logger.info(
        "load: estimated transmit time %.3f s",
        segments_duration_us(segments) / 1_000_000,
    )
    open_tx_sink(args)(segments)
    logger.info("load: done")
    logger.debug("cmd_load done")
