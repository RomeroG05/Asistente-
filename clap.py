"""Detector de doble aplauso.

Un aplauso es un impulso corto, fuerte y rico en agudos; dos aplausos separados
entre GAP_MIN y GAP_MAX segundos cuentan como "despertar".
"""

from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger("clap_wake.clap")

PEAK_MIN = 0.25  # pico mínimo (escala 0..1) para considerar un golpe
FLOOR_RATIO = 6.0  # el golpe debe superar N veces el ruido de fondo (RMS)
HF_RATIO_MIN = 0.45  # rms(diff)/rms: los aplausos son ricos en agudos
DECAY_WINDOW = 0.20  # s: el sonido debe apagarse en este tiempo
DECAY_FACTOR = 0.30  # ...hasta bajar a este % del RMS del golpe
GAP_MIN, GAP_MAX = 0.15, 0.90  # separación válida entre los dos aplausos
# Con música sonando, los golpes de batería se parecen a aplausos: se exige más.
STRICT_PEAK_MIN = 0.55
STRICT_FLOOR_RATIO = 10.0


def block_stats(x: np.ndarray) -> tuple[float, float, float]:
    rms = float(np.sqrt(np.mean(x * x)) + 1e-9)
    peak = float(np.max(np.abs(x)))
    hf = float(np.sqrt(np.mean(np.diff(x) ** 2)) / rms)
    return rms, peak, hf


class ClapDetector:
    """Máquina de estados que convierte bloques de audio en dobles aplausos."""

    def __init__(self) -> None:
        self.floor = 0.01
        self.strict = False  # True mientras suena música
        self.reset()

    def reset(self) -> None:
        self.candidate: tuple[float, float] | None = None  # (t_inicio, rms)
        self.busy_until = 0.0
        self.last_clap: float | None = None

    def feed(self, x: np.ndarray, now: float) -> bool:
        rms, peak, hf = block_stats(x)

        if self.candidate is not None:
            t0, rms0 = self.candidate
            if rms < rms0 * DECAY_FACTOR:
                self.candidate = None
                return self._register_clap(t0)
            if now - t0 > DECAY_WINDOW:
                # Sonido sostenido (voz, música): no es un aplauso.
                self.candidate = None
                self.busy_until = now + 0.3
            return False

        if now < self.busy_until:
            return False

        peak_min = STRICT_PEAK_MIN if self.strict else PEAK_MIN
        floor_ratio = STRICT_FLOOR_RATIO if self.strict else FLOOR_RATIO
        if peak >= peak_min and rms >= floor_ratio * self.floor and hf >= HF_RATIO_MIN:
            self.candidate = (now, rms)
            return False

        # Ruido de fondo: media lenta, sólo con bloques "tranquilos".
        self.floor = 0.98 * self.floor + 0.02 * min(rms, self.floor * 3)
        self.floor = max(self.floor, 0.002)
        return False

    def _register_clap(self, t: float) -> bool:
        log.debug("aplauso @ %.2f", t)
        if self.last_clap is not None and GAP_MIN <= t - self.last_clap <= GAP_MAX:
            self.last_clap = None
            return True
        self.last_clap = t
        return False
