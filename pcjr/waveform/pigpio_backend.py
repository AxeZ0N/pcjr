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


def _build_wave(
    pi: pigpio.pi,
    tx_pin: int,
    pulses: list[tuple[int, int]],
) -> int:
    """Upload pulses as a pigpio waveform; return wave id."""
    gpio_pulses = _to_gpio_pulses(tx_pin, pulses)
    logger.info(
        "wave: uploading %d pulse(s) on GPIO%d", len(gpio_pulses), tx_pin
    )
    logger.debug(
        "_build_wave add tx_pin=%d pulses=%d", tx_pin, len(gpio_pulses)
    )
    # This part needs to be a generator, or a closure
    def wrapper():
        added = pi.wave_add_generic(gpio_pulses)
        logger.debug("_build_wave wave_add_generic -> %r", added)
        wave_id = pi.wave_create()
        logger.info("wave: created id=%d", wave_id)
        logger.debug("_build_wave wave_create -> %d", wave_id)
        return wave_id
    return wrapper


def _encode_chain_loop(wave_id: int, count: int) -> list[int]:
    """Build chain bytes repeating wave_id count times."""
    if not 1 <= count <= 0xFFFF:
        raise ValueError("count must be 1..65535")
    lo, hi = count & 0xFF, count >> 8
    chain = [255, 0, wave_id, 255, 1, lo, hi]
    logger.debug(
        "_encode_chain_loop wave_id=%d count=%d chain=%s",
        wave_id, count, chain,
    )
    return chain


class WaveManager:
    """Chunk pulses into pigpio waves and play them as one burst."""

    def __init__(self, pi: pigpio.pi, tx_pin: int) -> None:
        """Hold the pigpio handle, pulse buffer, and wave ids."""
        self.pi = pi
        self.tx_pin = tx_pin
        self._buffer: list[tuple[int, int]] = []
        self._chain: list[int] = []
        self._wave_ids: list[int] = []

    def _wave(self, pulses: list[tuple[int, int]]) -> int:
        logger.debug(
            "WaveManager._wave tx_pin=%d pulses=%d buffered_ids=%d",
            self.tx_pin, len(pulses), len(self._wave_ids),
        )
        wave_id = _build_wave(self.pi, self.tx_pin, pulses)
        self._wave_ids.append(wave_id)
        logger.debug("WaveManager._wave id=%d", wave_id)
        return wave_id

    def add(self, pulses: Iterable[tuple[int, int]]) -> None:
        """Append pulses; flush full waves at MAX_WAVE_PULSES."""
        before = len(self._buffer)
        self._buffer.extend(pulses)
        logger.debug(
            "WaveManager.add incoming=%d buffered=%d",
            len(self._buffer) - before, len(self._buffer),
        )
        while len(self._buffer) >= MAX_WAVE_PULSES:
            chunk = self._buffer[:MAX_WAVE_PULSES]
            del self._buffer[:MAX_WAVE_PULSES]
            logger.debug(
                "WaveManager.add flush chunk=%d remaining=%d",
                len(chunk), len(self._buffer),
            )

            # Don't create wave here
            self._chain.append(self._wave(chunk))
            logger.debug("WaveManager.add chain=%s", self._chain)

    def add_loop(
        self,
        pulses: Iterable[tuple[int, int]],
        count: int,
    ) -> None:
        """Add one repeated wave after flushing buffered pulses."""
        if not 1 <= count <= 0xFFFF:
            raise ValueError("count must be 1..65535")

        if self._buffer:
            logger.debug(
                "WaveManager.add_loop flush buffered=%d",
                len(self._buffer),
            )
            self._chain.append(self._wave(self._buffer))
            self._buffer = []

        pulse_list = list(pulses)
        logger.debug(
            "WaveManager.add_loop pulses=%d count=%d",
            len(pulse_list), count,
        )

        # Don't create wave here
        wave_id = self._wave(pulse_list)
        self._chain.extend(_encode_chain_loop(wave_id, count))
        logger.debug(
            "WaveManager.add_loop wave_id=%d chain=%s",
            wave_id, self._chain,
        )

    def finish(self) -> None:
        """Play chain, wait for completion, free wave ids."""
        if self._buffer:
            logger.debug(
                "WaveManager.finish flush buffered=%d",
                len(self._buffer),
            )
            self._chain.append(self._wave(self._buffer))
            self._buffer = []
        if not self._chain:
            logger.debug("WaveManager.finish empty chain")
            return

        try:
            logger.info(
                "wave: playing chain of %d wave(s)", len(self._wave_ids)
            )
            logger.debug(
                "WaveManager.finish wave_chain chain=%s wave_ids=%s "
                "connected=%s",
                self._chain, self._wave_ids,
                getattr(self.pi, "connected", None),
            )

            # Waves need to be created and deleted HERE
            # OR could convert this whole class to generators
            # call one per wave
            for wave_id in self._chain:
                rc = pi.wave_chain(wave())
                logger.info("wave: wave_chain -> %r", rc)

                polls = 0
                while self.pi.wave_tx_busy():
                    polls += 1
                    sleep(0.001)

                rc = self.pi.wave_delete(wave_id)
                logger.debug(
                    "WaveManager.finish wave_delete %d -> %r", wave_id, rc
                )
            logger.debug("WaveManager.finish wave_chain -> %r", rc)
            logger.info("wave: playback complete")
            logger.debug("WaveManager.finish tx done polls=%d", polls)
        finally:
            for wave_id in self._wave_ids:
                logger.debug("WaveManager.finish wave_delete %d", wave_id)
                rc = self.pi.wave_delete(wave_id)
                logger.debug(
                    "WaveManager.finish wave_delete %d -> %r", wave_id, rc
                )
            self._buffer = []
            self._chain = []
            self._wave_ids = []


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
