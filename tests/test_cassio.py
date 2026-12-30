"""Tests for the PCjr cassette wire, radio, and CLI layers."""

from pathlib import Path

import pigpio
import pytest
from bitstring import Bits

from pcjr.cassette.framing import (
    KIND_BINARY,
    SYNC_PATTERN,
    assemble_file,
    build_binary_block,
    build_data_block,
    build_header,
    chunk_file,
    crc16,
    crc16_ccitt,
    data_block_content,
    decode_burst,
    encode_blocks,
    encode_burst,
)
from pcjr.cassette.modem import (
    GAP_US,
    ONE_HALF_US,
    TX_GAP_US,
    ZERO_HALF_US,
    bits_duration_us,
    bits_to_pulses,
    classify_half_bit,
    edges_to_bits,
    segments_duration_us,
)
from pcjr.cli import _save_prompt, build_parser, main
from pcjr.session import _load_prompt, open_tx_sink
from pcjr.waveform.pigpio_backend import MAX_WAVE_PULSES, WaveManager
from pcjr.waveform.raw import raw_ticks_to_deltas


FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_NAMES = tuple(
    sorted(path.parent.name for path in FIXTURES.glob("*/*.raw"))
)


class _FakePi:
    def __init__(self) -> None:
        self.added = []
        self.chain = None
        self.deleted = []
        self.tx_wave = None
        self._next_id = 3

    def wave_add_generic(self, pulses) -> int:
        self.added.append(list(pulses))
        return len(pulses)

    def wave_add_new(self) -> None:
        pass

    def wave_create(self) -> int:
        wave_id = self._next_id
        self._next_id += 1
        return wave_id

    def wave_create_and_pad(self, percent) -> int:
        return self.wave_create()

    def wave_get_max_cbs(self) -> int:
        return 25016

    def wave_get_max_pulses(self) -> int:
        return 12000

    def wave_send_using_mode(self, wave_id, mode) -> int:
        self.tx_wave = wave_id
        return 0

    def wave_chain(self, chain) -> None:
        self.chain = list(chain)

    def wave_tx_at(self) -> int:
        return self.tx_wave if self.tx_wave is not None else pigpio.NO_TX_WAVE

    def wave_tx_busy(self) -> int:
        return 0

    def wave_tx_stop(self) -> None:
        self.tx_wave = None

    def wave_delete(self, wave_id) -> None:
        self.deleted.append(wave_id)


def _fixture_blocks(name: str) -> list:
    path = next((FIXTURES / name).glob("*.raw"))
    deltas = raw_ticks_to_deltas(path)
    return [
        block
        for burst in edges_to_bits(deltas)
        for block in decode_burst(burst)
    ]


def _segments_to_edge_deltas(segments: list[Bits]) -> list[int]:
    deltas: list[int] = []
    for index, segment in enumerate(segments):
        if index:
            deltas.append(GAP_US)
        deltas.extend(duration for _, duration in bits_to_pulses(segment))
    return deltas


def test_crc16_ccitt() -> None:
    """Wire CRC matches the reference value and verification residue."""
    assert crc16(b"123456789") == bytes.fromhex("d64e")
    assert crc16_ccitt(b"123456789") == 0xD64E


def test_wire_roundtrip() -> None:
    """encode_blocks -> decode_burst preserves payloads and rejects bad CRCs."""
    body = bytes(range(256))
    seg = encode_burst([body])
    assert [b.data for b in decode_burst(seg)] == [body]

    chain = list(encode_blocks([[body], [body, body]]))
    assert len(chain) == 2
    assert [b.data for b in decode_burst(chain[1])] == [body, body]

    flip = Bits("0b0") if seg[2048 + len(SYNC_PATTERN)] else Bits("0b1")
    pos = 2048 + len(SYNC_PATTERN)
    bad = seg[:pos] + flip + seg[pos + 1:]
    assert list(decode_burst(bad)) == []


def test_decode_burst_unaligned() -> None:
    """decode_burst finds sync after leading noise / arbitrary alignment."""
    body = b"a" * 256
    noisy = Bits(uint=0x1FFF, length=13) + encode_burst([body])
    assert [b.data for b in decode_burst(noisy)] == [body]


def test_edges_to_bits_phase_slip_and_glitch() -> None:
    """Phase slip re-aligns; gap flushes without partial bits."""
    deltas = [250, 250, 250, 500, 500, GAP_US, 250]
    bursts = list(edges_to_bits(deltas))
    assert bursts == [Bits("0b01")]
    assert classify_half_bit(250) == 0
    assert classify_half_bit(500) == 1
    assert classify_half_bit(GAP_US) is None


def test_fixture_bursts_sync_after_pilot() -> None:
    """Every hardware fixture burst hits sync right after the pilot."""
    raw_files = sorted(FIXTURES.glob("*/*.raw"))
    assert raw_files
    for path in raw_files:
        deltas = raw_ticks_to_deltas(path)
        bursts = list(edges_to_bits(deltas))
        assert bursts, path
        for burst in bursts:
            sync = burst.find("0b000010110")
            assert sync == 2048, path
            assert burst[2048:2057] == Bits("0b000010110")


def test_data_block_edges() -> None:
    """DataBlock size 0 = 255 bytes; size 1 = empty; chunking fills."""
    for content in (b"", b"a" * 254, b"a" * 255):
        body = build_data_block(content)
        assert len(body) == 256
        assert data_block_content(body) == content

    assert build_data_block(b"")[0] == 1
    assert build_data_block(b"a" * 255)[0] == 0

    bodies = list(chunk_file(b"x" * 300))
    assert [data_block_content(b) for b in bodies] == [
        b"x" * 255, b"x" * 45,
    ]
    assert bodies[1][0] == 46
    assert set(bodies[1][46:]) == {0}

    bin_bodies = list(chunk_file(b"ab", binary=True))
    assert len(bin_bodies) == 1
    assert bin_bodies[0][:2] == b"ab"
    assert set(bin_bodies[0][2:]) == {ord("b")}


@pytest.mark.parametrize(
    ("size", "expected_lengths"),
    [
        (0, [0]),
        (254, [254]),
        (255, [255, 0]),
        (256, [255, 1]),
        (510, [255, 255, 0]),
    ],
)
def test_chunk_file_appends_empty_terminator(
    size: int, expected_lengths: list[int]
) -> None:
    """Full final text chunks get an empty terminator block."""
    data = b"x" * size
    bodies = list(chunk_file(data))
    assert [len(data_block_content(body)) for body in bodies] == expected_lengths
    assert [body[0] for body in bodies] == [
        0 if length == 255 else length + 1 for length in expected_lengths
    ]
    assert b"".join(data_block_content(body) for body in bodies) == data


def test_assemble_fixtures() -> None:
    """Fixture payloads match evidence; residual metadata flags fire."""
    ascii_file = assemble_file(_fixture_blocks("ascii"))
    assert ascii_file["payload"] == b'10 PRINT("Hello world!")\r'
    assert ascii_file["flags"] == []

    empty_file = assemble_file(_fixture_blocks("empty"))
    assert empty_file["payload"] == b""
    assert empty_file["flags"] == []

    assert len(assemble_file(_fixture_blocks("full"))["payload"]) == 256
    assert len(assemble_file(_fixture_blocks("full-1"))["payload"]) == 255
    assert len(assemble_file(_fixture_blocks("full-2"))["payload"]) == 254
    assert len(assemble_file(_fixture_blocks("full+1"))["payload"]) == 257
    assert len(assemble_file(_fixture_blocks("multi"))["payload"]) == 750

    full_flags = assemble_file(_fixture_blocks("full"))["flags"]
    assert any("size 4096" in f for f in full_flags)

    token_file = assemble_file(_fixture_blocks("token"))
    assert len(token_file["payload"]) == 16
    assert any("size 23" in f for f in token_file["flags"])

    binary_file = assemble_file(_fixture_blocks("binary"))
    assert len(binary_file["payload"]) == 4096
    assert binary_file["flags"] == []


def test_chunk_roundtrip() -> None:
    """chunk_file -> encode -> decode -> assemble preserves text/binary."""
    text = b"10 PRINT \"HI\"\r" * 30
    header = build_header("T", 0x40)
    bodies = list(chunk_file(text))
    segs = list(encode_blocks([[header], *[[body] for body in bodies]]))
    assert len(segs) == len(bodies) + 1
    blocks = [
        block
        for seg in segs
        for block in decode_burst(seg)
    ]
    result = assemble_file(blocks)
    assert result["payload"] == text
    assert result["flags"] == []

    blob = bytes(range(256)) * 3 + b"\xaa" * 100
    header = build_header("B", 0x01, size=len(blob))
    bodies = list(chunk_file(blob, binary=True))
    segs = list(encode_blocks([[header], bodies]))
    blocks = [
        block
        for seg in segs
        for block in decode_burst(seg)
    ]
    result = assemble_file(blocks)
    # Binary assembler keeps all chunk bytes; header size flags mismatch.
    assert result["payload"][:len(blob)] == blob
    assert any("header size" in f for f in result["flags"])


def test_radio_fsk_roundtrip() -> None:
    """bits_to_pulses -> deltas -> edges_to_bits round-trips a bit burst."""
    assert bits_to_pulses(Bits("0b01")) == [
        (1, ZERO_HALF_US),
        (0, ZERO_HALF_US),
        (1, ONE_HALF_US),
        (0, ONE_HALF_US),
    ]
    assert bits_to_pulses(Bits()) == []

    for bits in (Bits("0b01101001"), Bits("0b1") * 17):
        deltas = [duration for _, duration in bits_to_pulses(bits)]
        assert list(edges_to_bits(deltas)) == [bits]

    frame = encode_burst([bytes(256)])
    assert len(bits_to_pulses(frame)) == 2 * len(frame)


def test_wave_manager_chunking() -> None:
    """Chunk waves and free wave ids without allocating during add."""
    assert MAX_WAVE_PULSES * 12 < 1 << 16
    pi = _FakePi()
    manager = WaveManager(pi, tx_pin=5)
    pulses = [
        (1 if i % 2 == 0 else 0, 250)
        for i in range(MAX_WAVE_PULSES + 1)
    ]
    manager.add(pulses)
    assert pi.added == []
    manager.finish()

    assert [len(wave) for wave in pi.added] == [
        MAX_WAVE_PULSES, 1,
    ]
    assert pi.deleted == [3, 4]
    first = pi.added[0][0]
    assert (first.gpio_on, first.gpio_off, first.delay) == (
        1 << 5, 0, 250,
    )
    second = pi.added[0][1]
    assert (second.gpio_on, second.gpio_off) == (0, 1 << 5)

    pi = _FakePi()
    manager = WaveManager(pi, tx_pin=5)
    manager.add_loop([(1, 500), (0, 500)], 2048)
    manager.add([(1, 250), (0, 250)])
    manager.add_loop([(1, 500), (0, 500)], 30)
    manager.finish()

    assert [len(wave) for wave in pi.added] == [4000, 158]
    assert pi.deleted == [3, 4]

    pi = _FakePi()
    WaveManager(pi, tx_pin=5).finish()
    assert pi.added == []
    assert pi.deleted == []


def test_wave_manager_splits_two_block_segment() -> None:
    """Two-block segment streams as bounded waves with expanded loops."""
    pi = _FakePi()
    manager = WaveManager(pi, tx_pin=4)
    ones = [(1, 500), (0, 500)]
    manager.add_loop(ones, 2048)
    manager.add([(1, 500), (0, 500)] * 4137)
    manager.add_loop(ones, 30)
    manager.finish()

    assert [len(wave) for wave in pi.added] == [4000, 4000, 4000, 430]
    assert all(len(wave) * 12 < 1 << 16 for wave in pi.added)
    assert pi.deleted == [3, 4, 5, 6]


def test_end_to_end_pipeline() -> None:
    """chunk_file -> encode_blocks -> radio FSK -> edges_to_bits -> decode_burst."""
    text = b'10 PRINT "E2E"\r' * 30
    header = build_header("E2E", 0x40)
    bodies = list(chunk_file(text))
    segments = list(encode_blocks([[header], *[[body] for body in bodies]]))
    assert len(segments) == len(bodies) + 1

    bursts = list(edges_to_bits(_segments_to_edge_deltas(segments)))
    assert len(bursts) == len(segments)

    blocks = [block for burst in bursts for block in decode_burst(burst)]
    result = assemble_file(blocks)
    assert result["payload"] == text
    assert result["flags"] == []


@pytest.mark.parametrize("fixture", FIXTURE_NAMES)
def test_end_to_end_fixtures(fixture: str) -> None:
    """Each captured fixture payload survives encode -> FSK -> decode."""
    captured = _fixture_blocks(fixture)
    original = assemble_file(captured)
    header = original["header"]
    payload = original["payload"]
    rebuilt = build_header(
        header["name"],
        header["kind"],
        size=header["size"],
        seg=header["seg"],
        offset=header["offset"],
    )
    bodies = list(
        chunk_file(payload, binary=header["kind"] == KIND_BINARY)
    )
    if header["kind"] == KIND_BINARY:
        assert bodies == [block.data for block in captured[1:]]
    else:
        assert [data_block_content(body) for body in bodies] == [
            data_block_content(block.data) for block in captured[1:]
        ]
        assert [body[0] for body in bodies] == [
            block.data[0] for block in captured[1:]
        ]
    groups = (
        [[rebuilt], bodies]
        if header["kind"] == KIND_BINARY
        else [[rebuilt], *[[body] for body in bodies]]
    )
    segments = list(encode_blocks(groups))
    bursts = list(edges_to_bits(_segments_to_edge_deltas(segments)))
    blocks = [block for burst in bursts for block in decode_burst(burst)]
    result = assemble_file(blocks)
    assert result["payload"] == payload
    assert result["header"] == header
    assert result["flags"] == original["flags"]


def test_cli_save_raw_replay(tmp_path: Path) -> None:
    """CLI save replays .raw ticks through decode and writes the payload."""
    text = b'10 PRINT "CLI"\r' * 25
    header = build_header("CLI", 0x40)
    bodies = list(chunk_file(text))
    segments = list(encode_blocks([[header], *[[body] for body in bodies]]))

    ticks = [0]
    for index, segment in enumerate(segments):
        if index:
            ticks.append(ticks[-1] + GAP_US)
        for _, duration in bits_to_pulses(segment):
            ticks.append(ticks[-1] + duration)

    raw = tmp_path / "capture.raw"
    raw.write_text("".join(f"{tick},0\n" for tick in ticks), encoding="ascii")
    output = tmp_path / "out.txt"

    assert main(["save", "-i", str(raw), "-o", str(output)]) == 0
    assert output.read_bytes() == text


def test_cli_debug_flag(tmp_path: Path, capsys) -> None:
    """--debug accepts both subcommands and logs replay diagnostics."""
    parser = build_parser()
    for argv in (
        ["save", "-i", "capture.raw", "-o", "out.txt", "--debug"],
        ["load", "out.txt", "--debug"],
    ):
        assert parser.parse_args(argv).debug is True

    raw = FIXTURES / "ascii" / "ascii.raw"
    output = tmp_path / "out.txt"
    assert main(["save", "-i", str(raw), "-o", str(output), "--debug"]) == 0
    captured = capsys.readouterr()
    assert "DEBUG" in captured.err
    assert "edges_to_bits" in captured.err
    assert "cmd_save" in captured.err
    assert output.read_bytes() == b'10 PRINT("Hello world!")\r'


def test_cli_default_info_logging(tmp_path: Path, capsys) -> None:
    """Default CLI run emits INFO progress steps to stderr."""
    raw = FIXTURES / "ascii" / "ascii.raw"
    output = tmp_path / "out.txt"
    assert main(["save", "-i", str(raw), "-o", str(output)]) == 0
    captured = capsys.readouterr()
    assert "INFO" in captured.err
    assert "save: replaying raw ticks" in captured.err
    assert "save: decoded" in captured.err
    assert "save: wrote" in captured.err
    assert "DEBUG" not in captured.err


def test_segment_duration_includes_inter_burst_gaps() -> None:
    """TX estimate sums bit air times and one gap between segments."""
    assert bits_duration_us(Bits("0b0")) == 2 * ZERO_HALF_US
    assert bits_duration_us(Bits("0b1")) == 2 * ONE_HALF_US
    assert bits_duration_us(Bits("0b101")) == (
        2 * ONE_HALF_US * 2 + 2 * ZERO_HALF_US
    )
    assert segments_duration_us([]) == 0
    assert segments_duration_us([Bits("0b1")]) == 2 * ONE_HALF_US
    assert segments_duration_us([Bits("0b1"), Bits("0b0")]) == (
        2 * ONE_HALF_US + TX_GAP_US + 2 * ZERO_HALF_US
    )


def test_cli_load_logs_estimated_transmit_time(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Default load output reports the estimated cassette audio duration."""
    source = tmp_path / "blob.bin"
    source.write_bytes(bytes(range(256)) * 16)
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main([
        "load", str(source), "--binary", "--seg", "b800", "--offset", "0",
    ]) == 0

    expected = segments_duration_us(captured[0]) / 1_000_000
    err = capsys.readouterr().err
    assert "INFO" in err
    assert f"load: estimated transmit time {expected:.3f} s" in err
    assert "DEBUG" not in err


def test_cli_help_includes_subcommand_options(capsys) -> None:
    """Top-level --help lists every save/load option and exits cleanly."""
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "pcjr-cassio save:" in out
    assert "pcjr-cassio load:" in out
    for option in (
        "--output", "--payload", "--mode", "--timeout", "--rx-pin",
        "--binary", "--seg", "--offset", "--name", "--tx-pin", "--debug",
    ):
        assert option in out


@pytest.mark.parametrize(
    ("argv", "expected_error", "expected_options"),
    [
        ([], "required: command", ("--mode", "--binary")),
        (
            ["save"],
            "required: -o/--output",
            ("--mode", "--timeout", "--rx-pin"),
        ),
        (
            ["load"],
            "required: FILE",
            ("--binary", "--seg", "--offset", "--name", "--tx-pin"),
        ),
        (
            ["load", "in.bin", "--binary"],
            "load --binary requires --seg and --offset",
            ("--binary", "--seg", "--offset"),
        ),
        (
            ["load", "in.bin", "--binary", "--seg", "B800"],
            "load --binary requires --seg and --offset",
            ("--binary", "--seg", "--offset"),
        ),
        (
            ["load", "in.bin", "--binary", "--offset", "0"],
            "load --binary requires --seg and --offset",
            ("--binary", "--seg", "--offset"),
        ),
        (
            ["load", "in.bin", "--seg", "B800"],
            "--seg and --offset require --binary",
            ("--binary", "--seg", "--offset"),
        ),
        (
            ["load", "in.bin", "--offset", "0"],
            "--seg and --offset require --binary",
            ("--binary", "--seg", "--offset"),
        ),
        (
            ["save", "-i", "bad.txt", "-o", "out.txt"],
            "save --input must be a .raw tick log",
            ("--mode", "--binary"),
        ),
        (
            ["save", "-o", "out.txt"],
            "live save requires NAME or --payload",
            ("--payload",),
        ),
        (
            ["save", "NAME", "--payload", "BSAVE", "-o", "out.txt"],
            "save NAME cannot be combined with --payload",
            ("--payload",),
        ),
        (
            ["save", "-i", "in.raw", "--payload", "BSAVE", "-o", "out.txt"],
            "save --payload applies only to live capture",
            ("--payload",),
        ),
    ],
)
def test_cli_errors_print_full_help(
    capsys,
    argv: list[str],
    expected_error: str,
    expected_options: tuple[str, ...],
) -> None:
    """Parse and validation errors print full help plus the error."""
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "usage: pcjr-cassio" in captured.err
    assert expected_error in captured.err
    for option in expected_options:
        assert option in captured.err


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("b800", 0xB800),
        ("B800", 0xB800),
        ("0xB800", 0xB800),
        ("0Xb800", 0xB800),
        ("FFFF", 0xFFFF),
    ],
)
def test_cli_load_parses_hex_segment(text: str, expected: int) -> None:
    """--seg accepts hexadecimal digits with optional 0x prefix."""
    args = build_parser().parse_args([
        "load", "in.bin", "--binary", "--seg", text, "--offset", "0",
    ])
    assert args.seg == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("00010", 10),
        ("256", 256),
        ("65535", 65535),
    ],
)
def test_cli_load_parses_decimal_offset(text: str, expected: int) -> None:
    """--offset accepts decimal digits only."""
    args = build_parser().parse_args([
        "load", "in.bin", "--binary", "--seg", "B800", "--offset", text,
    ])
    assert args.offset == expected


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [
        ("--seg", "G800", "expected hexadecimal 0..FFFF"),
        ("--seg", "10000", "expected hexadecimal 0..FFFF"),
        ("--seg", "&HB800", "expected hexadecimal 0..FFFF"),
        ("--seg", "1_0", "expected hexadecimal 0..FFFF"),
        ("--seg", "-1", "expected hexadecimal 0..FFFF"),
        ("--seg", "0x", "expected hexadecimal 0..FFFF"),
        ("--offset", "0x10", "expected decimal 0..65535"),
        ("--offset", "1A", "expected decimal 0..65535"),
        ("--offset", "1_0", "expected decimal 0..65535"),
        ("--offset", "+1", "expected decimal 0..65535"),
        ("--offset", "-1", "expected decimal 0..65535"),
        ("--offset", "65536", "expected decimal 0..65535"),
    ],
)
def test_cli_load_rejects_bad_address_syntax(
    capsys, option: str, value: str, message: str
) -> None:
    """Each address option enforces its base, character set, and range."""
    argv = ["load", "in.bin", "--binary"]
    if option == "--seg":
        argv.extend(["--seg", value, "--offset", "0"])
    else:
        argv.extend(["--seg", "B800", "--offset", value])
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert message in err
    assert f"argument {option}:" in err


def test_cli_save_payload_prompt() -> None:
    """--payload overrides generated SAVE prompts and ends with Enter."""
    parser = build_parser()
    assert _save_prompt(parser.parse_args(["save", "FOO", "-o", "out"])) == (
        'SAVE "FOO", A\n'
    )
    assert _save_prompt(parser.parse_args([
        "save", "FOO", "--mode", "P", "-o", "out",
    ])) == 'SAVE "FOO", P\n'
    assert _save_prompt(parser.parse_args([
        "save", "FOO", "--mode", "token", "-o", "out",
    ])) == 'SAVE "FOO"\n'

    command = 'def seg= &hb800\nbsave "FAKE", 0, &h1000'
    parsed = parser.parse_args(["save", "--payload", command, "-o", "out"])
    assert parsed.payload == command
    assert _save_prompt(parsed) == command + "\n"
    assert _save_prompt(parser.parse_args([
        "save", "--payload", command + "\n", "-o", "out",
    ])) == command + "\n"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (
            ["load", "prog.bas"],
            'LOAD "CAS1:"\n',
        ),
        (
            ["load", "screen.bin", "--binary", "--seg", "b800",
             "--offset", "256"],
            'DEF SEG=&HB800\nBLOAD "CAS1:",256\n',
        ),
    ],
)
def test_load_prompt(argv: list[str], expected: str) -> None:
    """Binary load sets the segment and uses the BLOAD command."""
    assert _load_prompt(build_parser().parse_args(argv)) == expected


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (
            ["load", "prog.bas"],
            'LOAD "CAS1:"\n',
        ),
        (
            ["load", "screen.bin", "--binary", "--seg", "B800",
             "--offset", "256"],
            'DEF SEG=&HB800\nBLOAD "CAS1:",256\n',
        ),
    ],
)
def test_open_tx_sink_sends_load_prompt_before_live_audio(
    monkeypatch, argv: list[str], expected: str
) -> None:
    """The sink sends the prompt, settles, then transmits the audio."""
    events = []

    class FakeEmulator:
        def connect(self) -> None:
            events.append(("connect",))

        def send_text(self, text: str) -> None:
            events.append(("send", text))

        def close(self) -> None:
            events.append(("close",))

    class FakeRadio:
        def __init__(self, tx_pin: int) -> None:
            self.pi = None
            events.append(("radio", tx_pin))

        def transmit(self, segments) -> None:
            events.append(("transmit", segments))

    monkeypatch.setattr("pcjr.ir.emulator.PCjrEmulator", FakeEmulator)
    monkeypatch.setattr("pcjr.cassette.transport.PigpioRadio", FakeRadio)
    monkeypatch.setattr(
        "pcjr.session.sleep", lambda seconds: events.append(("sleep", seconds))
    )
    args = build_parser().parse_args(argv)
    segments = object()

    open_tx_sink(args)(segments)

    assert events == [
        ("connect",),
        ("radio", args.tx_pin),
        ("send", expected),
        ("sleep", 0.5),
        ("transmit", segments),
        ("close",),
    ]


def test_cli_load_frames_ascii_bodies_separately(monkeypatch) -> None:
    """ASCII load sends the header and each data body in its own burst."""
    source = FIXTURES / "full+1" / "source.bas"
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main(["load", str(source), "--name", "FULL+2"]) == 0

    assert len(captured) == 1
    segments = captured[0]
    assert len(segments) == 3
    assert [len(segment) for segment in segments] == [4151, 4151, 4151]
    assert [
        len(list(decode_burst(segment))) for segment in segments
    ] == [1, 1, 1]
    blocks = [
        block
        for segment in segments
        for block in decode_burst(segment)
    ]
    expected = source.read_bytes().replace(b"\n", b"\r")
    assert expected == assemble_file(_fixture_blocks("full+1"))["payload"]
    assert [block.data for block in blocks[1:]] == list(chunk_file(expected))
    assert assemble_file(blocks)["payload"] == expected


def test_cli_load_frames_full_minus_1_with_empty_terminator(monkeypatch) -> None:
    """ASCII load on a 255-byte source emits its empty final terminator burst."""
    source = FIXTURES / "full-1" / "source.bas"
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main(["load", str(source), "--name", "FULL-1"]) == 0

    segments = captured[0]
    assert len(segments) == 3
    assert [len(segment) for segment in segments] == [4151, 4151, 4151]
    blocks = [
        block
        for segment in segments
        for block in decode_burst(segment)
    ]
    assert [block.data[0] for block in blocks[1:]] == [0, 1]
    expected = source.read_bytes().replace(b"\n", b"\r")
    assert [data_block_content(block.data) for block in blocks[1:]] == [
        expected, b"",
    ]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"10 PRINT 1\n20 END\n", b"10 PRINT 1\r20 END\r"),
        (b"10 PRINT 1\r\n20 END\r\n", b"10 PRINT 1\r20 END\r"),
        (b"10 PRINT 1\r20 END\r", b"10 PRINT 1\r20 END\r"),
    ],
)
def test_cli_load_normalizes_ascii_line_endings(
    tmp_path: Path, monkeypatch, raw: bytes, expected: bytes
) -> None:
    """ASCII load converts host LF and CRLF endings to PCjr CR."""
    source = tmp_path / "prog.bas"
    source.write_bytes(raw)
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main(["load", str(source), "--name", "PROG"]) == 0

    blocks = [
        block
        for segment in captured[0]
        for block in decode_burst(segment)
    ]
    assert assemble_file(blocks)["payload"] == expected


def test_cli_load_chains_binary_bodies(
    tmp_path: Path, monkeypatch
) -> None:
    """Binary load chains chunks and records the BLOAD address in the header."""
    blob = bytes(range(256)) * 16
    source = tmp_path / "blob.bin"
    source.write_bytes(blob)
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main([
        "load", str(source), "--binary", "--seg", "b800",
        "--offset", "256", "--name", "BIN",
    ]) == 0

    assert len(captured) == 1
    segments = captured[0]
    assert len(segments) == 2
    assert [
        len(list(decode_burst(segment))) for segment in segments
    ] == [1, 16]
    result = assemble_file(
        block
        for segment in segments
        for block in decode_burst(segment)
    )
    assert result["header"]["kind"] == KIND_BINARY
    assert result["header"]["size"] == len(blob)
    assert result["header"]["seg"] == 0xB800
    assert result["header"]["offset"] == 256
    assert result["payload"] == blob
    assert result["flags"] == []


def test_cli_load_rejects_binary_payload_over_16_bit_size(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A payload too large for the header is rejected before transmission."""
    source = tmp_path / "huge.bin"
    source.write_bytes(b"\x00" * 65536)
    captured = []
    monkeypatch.setattr("pcjr.session.open_tx_sink", lambda args: captured.append)

    assert main([
        "load", str(source), "--binary", "--seg", "B800", "--offset", "0",
    ]) == 1
    assert captured == []
    assert "65535" in capsys.readouterr().err
