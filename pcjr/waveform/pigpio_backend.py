"""pigpio waveform backend: pulse playback and edge capture.

All comment/logic here is transport-generic. Device-specific framing and
timing policy (FSK thresholds, IR framing, inter-burst gaps) lives above
this module in ``pcjr.cassette`` and ``pcjr.ir``.

A pulse is ``(level, duration_us)`` with level 1 meaning pin high.
"""

from __future__ import annotations

import logging
from queue import Empty, SimpleQueue
from time import sleep
from typing import Callable, Iterable, Iterator

import pigpio

logger = logging.getLogger(__name__)

# pigpio sends each pulse as 12 bytes and caps command extensions at 64 KiB,
# so keep waves safely below the resulting ~5460-pulse socket limit.
MAX_WAVE_PULSES: int = 4000


def open_pigpio() -> pigpio.pi:
    """Connect to pigpiod, raising if unavailable."""
    logger.info("pigpio: connecting to pigpiod")
    pi = pigpio.pi()
    logger.debug("open_pigpio pi.connected=%r", pi.connected)
    if not pi.connected:
        raise RuntimeError("cannot connect to pigpio")
    return pi


def _to_gpio_pulses(
    tx_pin: int,
    pulses: Iterable[tuple[int, int]],
) -> list[pigpio.pulse]:
    mask = 1 << tx_pin
    return [
        pigpio.pulse(
            mask if level else 0,
            0 if level else mask,
            duration_us,
        )
        for level, duration_us in pulses
    ]


class WaveManager:
    """Stream pulse runs through two reusable padded pigpio waves."""

    def __init__(self, pi: pigpio.pi, tx_pin: int) -> None:
        """Hold the pigpio handle and queued pulse runs."""
        self.pi = pi
        self.tx_pin = tx_pin
        self._runs: list[tuple[list[tuple[int, int]], int]] = []

    def add(self, pulses: Iterable[tuple[int, int]]) -> None:
        """Queue pulses without allocating pigpio waves."""
        self._runs.append((list(pulses), 1))

    def add_loop(
        self,
        pulses: Iterable[tuple[int, int]],
        count: int,
    ) -> None:
        """Queue a pulse run repeated count times."""
        if not 1 <= count <= 0xFFFF:
            raise ValueError("count must be 1..65535")
        self._runs.append((list(pulses), count))

    def _iter_pulses(self) -> Iterator[tuple[int, int]]:
        for pulses, count in self._runs:
            for _ in range(count):
                yield from pulses

    def _iter_chunks(
        self, size: int
    ) -> Iterator[list[tuple[int, int]]]:
        chunk: list[tuple[int, int]] = []
        for pulse in self._iter_pulses():
            chunk.append(pulse)
            if len(chunk) == size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk

    def _chunk_size(self) -> int:
        max_pulses = self.pi.wave_get_max_pulses()
        max_cbs = self.pi.wave_get_max_cbs()
        size = min(MAX_WAVE_PULSES, max_pulses, max_cbs // 2)
        if size < 1:
            raise RuntimeError("pigpio has no room for a playback wave")
        return size

    def _create_wave(self, pulses: list[tuple[int, int]]) -> int:
        gpio_pulses = _to_gpio_pulses(self.tx_pin, pulses)
        logger.info(
            "wave: uploading %d pulse(s) on GPIO%d",
            len(gpio_pulses), self.tx_pin,
        )
        try:
            self.pi.wave_add_generic(gpio_pulses)
            wave_id = self.pi.wave_create_and_pad(50)
        except Exception:
            self.pi.wave_add_new()
            raise
        logger.info("wave: created padded id=%d", wave_id)
        return wave_id

    def _send(self, wave_id: int, mode: int) -> None:
        logger.debug("wave: send id=%d mode=%d", wave_id, mode)
        self.pi.wave_send_using_mode(wave_id, mode)

    def _wait_for_handoff(self, previous: int) -> None:
        while self.pi.wave_tx_at() == previous:
            sleep(0.001)

    def _delete(self, wave_id: int) -> None:
        logger.debug("wave: delete id=%d", wave_id)
        self.pi.wave_delete(wave_id)

    def finish(self) -> None:
        """Stream all queued pulses, wait for completion, free wave ids."""
        chunks = self._iter_chunks(self._chunk_size())
        first = next(chunks, None)
        if first is None:
            self._runs = []
            return

        owned: list[int] = []
        started = False
        failed = True
        try:
            current = self._create_wave(first)
            owned.append(current)
            following = next(chunks, None)

            if following is None:
                self._send(current, pigpio.WAVE_MODE_ONE_SHOT)
                started = True
            else:
                following_id = self._create_wave(following)
                owned.append(following_id)
                self._send(current, pigpio.WAVE_MODE_ONE_SHOT)
                started = True
                self._send(
                    following_id, pigpio.WAVE_MODE_ONE_SHOT_SYNC
                )
                self._wait_for_handoff(current)
                self._delete(current)
                owned.remove(current)
                current = following_id

                while True:
                    following = next(chunks, None)
                    if following is None:
                        break
                    following_id = self._create_wave(following)
                    owned.append(following_id)
                    self._send(
                        following_id, pigpio.WAVE_MODE_ONE_SHOT_SYNC
                    )
                    self._wait_for_handoff(current)
                    self._delete(current)
                    owned.remove(current)
                    current = following_id

            while self.pi.wave_tx_busy():
                sleep(0.001)
            failed = False
        finally:
            if failed and started:
                self.pi.wave_tx_stop()
            for wave_id in list(owned):
                self._delete(wave_id)
                owned.remove(wave_id)
            self._runs = []


def play_pulses_once(
    pi: pigpio.pi,
    tx_pin: int,
    pulses: list[tuple[int, int]],
) -> None:
    """Play one pulse list as a single pigpio wave, then free it."""
    if not pulses:
        raise RuntimeError("empty wave pulse list")
    gpio_pulses = _to_gpio_pulses(tx_pin, pulses)
    logger.debug(
        "play_pulses_once tx_pin=%d pulses=%d", tx_pin, len(gpio_pulses)
    )
    rc = pi.wave_clear()
    logger.debug("play_pulses_once wave_clear -> %r", rc)
    added = pi.wave_add_generic(gpio_pulses)
    logger.debug("play_pulses_once wave_add_generic -> %r", added)
    if added <= 0:
        raise RuntimeError(f"wave_add_generic failed: {added}")
    wid = pi.wave_create()
    logger.debug("play_pulses_once wave_create -> %r", wid)
    if wid < 0:
        raise RuntimeError(f"wave_create failed: {wid}")
    rc = pi.wave_send_once(wid)
    logger.debug("play_pulses_once wave_send_once(%d) -> %r", wid, rc)
    if rc < 0:
        raise RuntimeError(f"wave_send_once failed: {rc}")
    polls = 0
    while pi.wave_tx_busy():
        polls += 1
        sleep(0.005)
    logger.debug("play_pulses_once tx done polls=%d", polls)
    rc = pi.wave_delete(wid)
    logger.debug("play_pulses_once wave_delete(%d) -> %r", wid, rc)


def capture_edge_deltas(
    pi: pigpio.pi,
    rx_pin: int,
    timeout_s: float = 2.0,
    *,
    on_armed: Callable[[], None] | None = None,
) -> Iterator[int]:
    """Yield edge-to-edge deltas (us) until no edge arrives for timeout_s.

    The first edge seeds the clock and is not yielded. Callback is armed
    before ``on_armed`` is invoked; it is always cancelled on exit.
    """
    queue: SimpleQueue[int] = SimpleQueue()
    last = None

    def on_edge(gpio, level, tick):
        nonlocal last
        if last is None:
            queue.put(0)
        else:
            queue.put((tick - last) & 0xFFFFFFFF)
        last = tick

    logger.debug(
        "capture_edge_deltas arm rx_pin=%d timeout_s=%s", rx_pin, timeout_s
    )
    callback = pi.callback(rx_pin, pigpio.EITHER_EDGE, on_edge)
    try:
        logger.info("capture: armed on GPIO%d", rx_pin)
        if on_armed is not None:
            on_armed()
        logger.debug("capture_edge_deltas waiting for first edge")
        queue.get()
        logger.info("capture: first edge received")
        while True:
            try:
                delta_us = queue.get(timeout=timeout_s)
            except Empty:
                logger.info("capture: idle gap detected, capture complete")
                return
            logger.debug("capture_edge_deltas edge delta_us=%d", delta_us)
            yield delta_us
    finally:
        logger.debug("capture_edge_deltas cancel callback")
        callback.cancel()
