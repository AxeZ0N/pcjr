"""PigpioRadio: cassette FSK transport over the generic waveform backend."""

from __future__ import annotations

import logging
from time import sleep
from typing import Callable, Iterable, Iterator

import pigpio
from bitstring import Bits

from ..waveform.pigpio_backend import (
    WaveManager,
    capture_edge_deltas,
    open_pigpio,
)
from .framing import TxSegment
from .modem import GAP_US, TX_GAP_US, bits_to_pulses

logger = logging.getLogger(__name__)


class PigpioRadio:
    """pigpio-backed edge capture and FSK transmission."""

    def __init__(self, rx_pin: int = 3, tx_pin: int = 4) -> None:
        logger.debug(
            "PigpioRadio.connect start rx_pin=%d tx_pin=%d", rx_pin, tx_pin
        )
        logger.info("radio: connecting to pigpiod")
        self.pi = open_pigpio()
        self.rx_pin = rx_pin
        self.tx_pin = tx_pin
        rc_rx = self.pi.set_mode(rx_pin, pigpio.INPUT)
        logger.debug(
            "PigpioRadio.connect set_mode(%d, INPUT) -> %r", rx_pin, rc_rx
        )
        rc_tx = self.pi.set_mode(tx_pin, pigpio.OUTPUT)
        logger.debug(
            "PigpioRadio.connect set_mode(%d, OUTPUT) -> %r", tx_pin, rc_tx
        )
        rc_w = self.pi.write(tx_pin, 0)
        logger.debug("PigpioRadio.connect write(%d, 0) -> %r", tx_pin, rc_w)
        logger.info("radio: ready rx=GPIO%d tx=GPIO%d", rx_pin, tx_pin)

    def capture_edges(
        self,
        timeout_s: float = 2.0,
        *,
        on_armed: Callable[[], None] | None = None,
    ) -> Iterator[int]:
        """Yield edge deltas until the burst gap, then a gap sentinel."""
        yield from capture_edge_deltas(
            self.pi, self.rx_pin, timeout_s, on_armed=on_armed
        )
        logger.debug(
            "PigpioRadio.capture_edges timeout -> gap sentinel %d",
            GAP_US + 1,
        )
        yield GAP_US + 1

    def transmit(self, segments: Iterable[TxSegment]) -> None:
        """Modulate each segment to FSK pulses and send it through pigpio."""
        ones = bits_to_pulses(Bits("0b1"))
        for index, segment in enumerate(segments):
            if index:
                logger.info(
                    "transmit: waiting %.3f s inter-burst gap",
                    TX_GAP_US / 1_000_000,
                )
                sleep(TX_GAP_US / 1_000_000)

            total = len(segment)
            lead = 0
            # leading 1-run: pilot, plus any body 1s
            while lead < total and segment[lead]:
                lead += 1
            trail = 0
            # trailing 1-run from the end, never crossing lead
            while trail < total - lead and segment[total - 1 - trail]:
                trail += 1

            core = segment[lead:total - trail]
            core_pulses = bits_to_pulses(core)
            logger.info(
                "transmit: segment %d: %d bit(s), %d core pulse(s)",
                index + 1, total, len(core_pulses),
            )
            logger.debug(
                "PigpioRadio.transmit segment=%d bits=%d lead=%d trail=%d "
                "core_bits=%d core_pulses=%d",
                index, total, lead, trail, len(core), len(core_pulses),
            )

            manager = WaveManager(self.pi, self.tx_pin)
            if lead:
                manager.add_loop(ones, lead)
            if core:
                manager.add(core_pulses)
            if trail:
                manager.add_loop(ones, trail)
            manager.finish()
            logger.info("transmit: segment %d complete", index + 1)
            logger.debug("PigpioRadio.transmit segment=%d done", index)
