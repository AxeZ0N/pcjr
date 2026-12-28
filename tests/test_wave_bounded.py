"""Resource-bound waveform playback tests."""

from __future__ import annotations

import pigpio
import pytest

from pcjr.cassette.framing import chunk_file, encode_burst
from pcjr.cassette.modem import bits_to_pulses
from pcjr.cassette.transport import PigpioRadio
from pcjr.waveform import pigpio_backend
from pcjr.waveform.pigpio_backend import MAX_WAVE_PULSES, WaveManager

# Limits reported by the PCjr Pi's pigpiod.
MAX_CBS = 25016
MAX_PULSES = 12000


class _BoundedPi:
    """Pigpio fake with one finite pool and synchronous wave handover."""

    def __init__(
        self,
        *,
        max_cbs: int = MAX_CBS,
        max_pulses: int = MAX_PULSES,
        fail_on_create: int | None = None,
    ) -> None:
        self.max_cbs = max_cbs
        self.max_pulses = max_pulses
        self.fail_on_create = fail_on_create
        self.connected = True

        self._pending: list[pigpio.pulse] = []
        self._next_id = 3
        self._creates = 0
        self._reserved_cbs: dict[int, int] = {}
        self._wave_data: dict[int, list[pigpio.pulse]] = {}
        self._sent_ids: set[int] = set()
        self._segments: list[tuple[int, int, int]] = []
        self._end_by_wave: dict[int, int] = {}
        self._now_us = 0
        self._last_end_us = 0

        self.peak_live_cbs = 0
        self.played: list[tuple[int, int]] = []
        self.gaps: list[tuple[int, int]] = []
        self.violations: list[str] = []

    def _work(self, microseconds: int) -> None:
        self._now_us += microseconds

    def sleep(self, seconds: float) -> None:
        self._now_us += int(seconds * 1_000_000)

    def _reserve(self, cbs: int, data: list[pigpio.pulse]) -> int:
        self._work(1000)
        self._creates += 1
        if self._creates == self.fail_on_create:
            raise pigpio.error("wave creation failed on purpose")
        if len(data) > self.max_pulses:
            raise pigpio.error("No more pulses for waveform")
        if sum(self._reserved_cbs.values()) + cbs > self.max_cbs:
            raise pigpio.error("No more CBs for waveform")

        wave_id = self._next_id
        self._next_id += 1
        self._reserved_cbs[wave_id] = cbs
        self._wave_data[wave_id] = data
        self.peak_live_cbs = max(
            self.peak_live_cbs, sum(self._reserved_cbs.values())
        )
        self._pending = []
        return wave_id

    def wave_add_generic(self, pulses) -> int:
        if len(self._pending) + len(pulses) > MAX_WAVE_PULSES:
            raise pigpio.error("waveform exceeds socket command limit")
        self._pending.extend(pulses)
        return len(self._pending)

    def wave_add_new(self) -> None:
        self._pending = []

    def wave_create(self) -> int:
        return self._reserve(len(self._pending), list(self._pending))

    def wave_create_and_pad(self, percent: int) -> int:
        if not 0 <= percent <= 100:
            raise ValueError("percent must be 0..100")
        reserved = self.max_cbs * percent // 100
        if reserved < len(self._pending):
            raise pigpio.error("No more CBs for waveform")
        return self._reserve(reserved, list(self._pending))

    def wave_get_max_cbs(self) -> int:
        return self.max_cbs

    def wave_get_max_pulses(self) -> int:
        return self.max_pulses

    def _data(self, wave_id: int) -> list[tuple[int, int]]:
        if wave_id not in self._wave_data:
            raise pigpio.error("unknown wave id")
        return [
            (1 if pulse.gpio_on else 0, pulse.delay)
            for pulse in self._wave_data[wave_id]
        ]

    def _schedule(self, wave_id: int, start_us: int) -> None:
        self._work(100)
        if self._segments and start_us > self._last_end_us:
            self.gaps.append((self._last_end_us, start_us))
        data = self._data(wave_id)
        end_us = start_us + sum(delay for _, delay in data)
        self._segments.append((start_us, end_us, wave_id))
        self._end_by_wave[wave_id] = max(
            self._end_by_wave.get(wave_id, 0), end_us
        )
        self._sent_ids.add(wave_id)
        self._last_end_us = max(self._last_end_us, end_us)
        self.played.extend(data)

    def wave_send_once(self, wave_id: int) -> int:
        self._schedule(wave_id, self._now_us)
        return len(self._wave_data[wave_id])

    def wave_send_using_mode(self, wave_id: int, mode: int) -> int:
        if mode in (
            pigpio.WAVE_MODE_ONE_SHOT,
            pigpio.WAVE_MODE_REPEAT,
        ):
            self._schedule(wave_id, self._now_us)
        elif mode in (
            pigpio.WAVE_MODE_ONE_SHOT_SYNC,
            pigpio.WAVE_MODE_REPEAT_SYNC,
        ):
            self._schedule(wave_id, max(self._now_us, self._last_end_us))
        else:
            raise pigpio.error("bad wave mode")
        return len(self._wave_data[wave_id])

    def wave_chain(self, chain: list[int]) -> None:
        block: list[int] = []
        loop_start: int | None = None
        index = 0
        while index < len(chain):
            item = chain[index]
            if item >= 0:
                self._schedule(item, max(self._now_us, self._last_end_us))
                if loop_start is not None:
                    block.append(item)
                index += 1
            elif item == 255 and chain[index + 1] == 0:
                loop_start = index
                block = []
                index += 2
            elif item == 255 and chain[index + 1] == 1:
                count = chain[index + 2] | chain[index + 3] << 8
                for _ in range(count - 1):
                    for wave_id in block:
                        self._schedule(
                            wave_id, max(self._now_us, self._last_end_us)
                        )
                loop_start = None
                block = []
                index += 4
            elif item == 255 and chain[index + 1] == 2:
                index += 4
            else:
                raise pigpio.error("unsupported chain command")

    def wave_tx_at(self) -> int:
        for start_us, end_us, wave_id in reversed(self._segments):
            if start_us <= self._now_us < end_us:
                return wave_id
        return pigpio.NO_TX_WAVE

    def wave_tx_busy(self) -> int:
        return int(self.wave_tx_at() != pigpio.NO_TX_WAVE)

    def wave_tx_stop(self) -> None:
        self._segments = []
        self._end_by_wave.clear()
        self._last_end_us = self._now_us

    def wave_delete(self, wave_id: int) -> None:
        self._work(100)
        if wave_id in self._wave_data and wave_id not in self._sent_ids:
            self.violations.append(f"deleted unsent wave {wave_id}")
        if self._end_by_wave.get(wave_id, 0) > self._now_us:
            self.violations.append(f"deleted active wave {wave_id}")
        self._reserved_cbs.pop(wave_id, None)
        self._wave_data.pop(wave_id, None)

    def wave_clear(self) -> None:
        self.violations.append("cleared the global waveform store")


def _two_level_pulses(count: int) -> list[tuple[int, int]]:
    return [(index % 2, 125) for index in range(count)]


def _use_fake_clock(monkeypatch: pytest.MonkeyPatch, pi: _BoundedPi) -> None:
    monkeypatch.setattr(pigpio_backend, "sleep", pi.sleep)


def test_wave_manager_plays_past_control_block_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A burst larger than the CB pool plays completely and stays bounded."""
    pi = _BoundedPi()
    _use_fake_clock(monkeypatch, pi)
    pulses = _two_level_pulses(MAX_CBS + 1000)
    manager = WaveManager(pi, tx_pin=4)
    manager.add(pulses)

    manager.finish()

    assert pi.played == pulses
    assert pi.gaps == []
    assert pi.peak_live_cbs <= pi.max_cbs
    assert pi.violations == []
    assert pi._reserved_cbs == {}
    assert pi._pending == []
    assert pi.wave_tx_at() == pigpio.NO_TX_WAVE


def test_transport_sixteen_block_body_exact_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The failed 16-chunk binary shape transmits byte-for-byte within limits."""
    bodies = list(chunk_file(bytes(range(256)) * 16, binary=True))
    assert len(bodies) == 16
    segment = encode_burst(bodies)

    pi = _BoundedPi()
    _use_fake_clock(monkeypatch, pi)
    radio = object.__new__(PigpioRadio)
    radio.pi = pi
    radio.rx_pin = 3
    radio.tx_pin = 4

    radio.transmit([segment])

    assert pi.played == bits_to_pulses(segment)
    assert pi.gaps == []
    assert pi.peak_live_cbs <= pi.max_cbs
    assert pi.violations == []
    assert pi._reserved_cbs == {}
    assert pi._pending == []
    assert pi.wave_tx_at() == pigpio.NO_TX_WAVE


@pytest.mark.parametrize("fail_on_create", [2, 3])
def test_wave_manager_failure_releases_owned_waves(
    monkeypatch: pytest.MonkeyPatch,
    fail_on_create: int,
) -> None:
    """A creation failure part-way through leaves no waveforms allocated."""
    pi = _BoundedPi(fail_on_create=fail_on_create)
    _use_fake_clock(monkeypatch, pi)
    manager = WaveManager(pi, tx_pin=4)

    with pytest.raises((pigpio.error, RuntimeError), match="failed"):
        manager.add(_two_level_pulses(3 * MAX_WAVE_PULSES))
        manager.finish()

    assert pi._reserved_cbs == {}
    assert pi._pending == []
    assert pi.wave_tx_at() == pigpio.NO_TX_WAVE
