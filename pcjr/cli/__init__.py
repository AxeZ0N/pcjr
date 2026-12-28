"""Thin CLI for the PCjr cassette save/load primitives."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import NoReturn

from ..session import (
    _save_prompt,
    cmd_load,
    cmd_save,
    open_edge_source,
    open_tx_sink,
)

logger = logging.getLogger(__name__)


def _configure_logging(debug: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
        force=True,
    )


def _parse_hex_segment(text: str) -> int:
    """Parse a hexadecimal 16-bit segment, with optional 0x prefix."""
    digits = text[2:] if text[:2].lower() == "0x" else text
    if not digits or any(ch not in "0123456789abcdefABCDEF" for ch in digits):
        raise argparse.ArgumentTypeError("expected hexadecimal 0..FFFF")
    value = int(digits, 16)
    if value > 0xFFFF:
        raise argparse.ArgumentTypeError("expected hexadecimal 0..FFFF")
    return value


def _parse_decimal_offset(text: str) -> int:
    """Parse a decimal 16-bit offset."""
    if not text or any(ch not in "0123456789" for ch in text):
        raise argparse.ArgumentTypeError("expected decimal 0..65535")
    value = int(text, 10)
    if value > 0xFFFF:
        raise argparse.ArgumentTypeError("expected decimal 0..65535")
    return value


class _FullHelpParser(argparse.ArgumentParser):
    """Include subcommand options in help and print help on errors."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._subcommand_parsers: list[argparse.ArgumentParser] = []

    def add_subcommand(self, parser: argparse.ArgumentParser) -> None:
        self._subcommand_parsers.append(parser)

    def format_help(self) -> str:
        help_text = super().format_help().rstrip()
        if not self._subcommand_parsers:
            return help_text + "\n"
        sections = [help_text]
        for subparser in self._subcommand_parsers:
            sections.extend((
                "",
                f"{subparser.prog}:",
                subparser.format_help().rstrip(),
            ))
        return "\n".join(sections) + "\n"

    def error(self, message: str) -> NoReturn:
        self.print_help(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for the ``save`` and ``load`` subcommands."""
    parser = _FullHelpParser(prog="pcjr-cassio")
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=_FullHelpParser,
    )

    save = commands.add_parser(
        "save",
        help="capture or replay cassette audio",
        description=(
            "Decode cassette audio into a file, either by capturing a live "
            "SAVE from the PCjr or by replaying a .raw tick log."
        ),
    )
    save.add_argument(
        "-i", "--input", default=None, metavar="FILE",
        help=(
            ".raw tick log to replay instead of live capture; a NAME cannot "
            "be given with --input"
        ),
    )
    save.add_argument(
        "-o", "--output", required=True, metavar="FILE",
        help="file to write the decoded payload to",
    )
    save.add_argument(
        "name", nargs="?",
        help="cassette name for live SAVE (required unless --input or --payload is given)",
    )
    save.add_argument(
        "--payload", default=None, metavar="COMMAND",
        help=(
            "verbatim BASIC command to type instead of a generated SAVE; "
            "cannot be combined with NAME (final newline added if missing)"
        ),
    )
    save.add_argument(
        "--mode", choices=("A", "P", "token"), default="A",
        help=(
            "SAVE mode for live capture: A sends ', A' (ASCII), P sends "
            "', P' (protected), token omits the suffix (default: A)"
        ),
    )
    save.add_argument(
        "--timeout", type=float, default=2.0, metavar="SECONDS",
        help="live capture inactivity timeout in seconds (default: 2.0)",
    )
    save.add_argument(
        "--rx-pin", type=int, default=3, metavar="GPIO",
        help="GPIO pin for cassette input capture (default: 3)",
    )
    save.add_argument(
        "--debug", action="store_true",
        help="log verbose phase, pulse, and wave diagnostics to stderr",
    )

    load = commands.add_parser(
        "load",
        help="transmit a file to the cassette port",
        description=(
            "Encode a file as cassette audio and transmit it to the PCjr "
            "after issuing the matching BASIC LOAD or BLOAD command."
        ),
    )
    load.add_argument("input", metavar="FILE", help="file to transmit")
    load.add_argument(
        "--binary", action="store_true",
        help=(
            "transmit a memory image with BLOAD instead of an ASCII file "
            "(requires --seg and --offset)"
        ),
    )
    load.add_argument(
        "--seg", type=_parse_hex_segment, default=None, metavar="HEX",
        help="BLOAD segment in hexadecimal, 0..FFFF (0x prefix optional)",
    )
    load.add_argument(
        "--offset", type=_parse_decimal_offset, default=None, metavar="DEC",
        help="BLOAD offset in decimal, 0..65535",
    )
    load.add_argument(
        "--name", default=None, metavar="NAME",
        help="cassette name for the transmitted header (default: input stem)",
    )
    load.add_argument(
        "--tx-pin", type=int, default=4, metavar="GPIO",
        help="GPIO pin for cassette output transmission (default: 4)",
    )
    load.add_argument(
        "--debug", action="store_true",
        help="log verbose phase, pulse, and wave diagnostics to stderr",
    )

    parser.add_subcommand(save)
    parser.add_subcommand(load)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; parse args, dispatch subcommand, return exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.debug)
    logger.debug(
        "main command=%s args=%s", args.command,
        {key: value for key, value in vars(args).items() if key != "command"},
    )

    if args.command == "save":
        if args.input is not None:
            if not args.input.endswith(".raw"):
                parser.error("save --input must be a .raw tick log")
            if args.name is not None:
                parser.error("save NAME applies only to live capture")
            if args.payload is not None:
                parser.error("save --payload applies only to live capture")
        else:
            if args.name is not None and args.payload is not None:
                parser.error("save NAME cannot be combined with --payload")
            if args.name is None and args.payload is None:
                parser.error("live save requires NAME or --payload")
    else:
        if args.binary:
            if args.seg is None or args.offset is None:
                parser.error("load --binary requires --seg and --offset")
        elif args.seg is not None or args.offset is not None:
            parser.error("--seg and --offset require --binary")

    try:
        if args.command == "save":
            cmd_save(args)
        else:
            cmd_load(args)
    except (OSError, ValueError, RuntimeError) as exc:
        if args.debug:
            logger.exception("command failed")
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
