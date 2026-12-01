"""Board <-> chip timing: where the modulator samples, when excitation and DAC edges land, and
whether the returned 1-bit stream meets the chip's ui[3] input flop.

Time origin: a chip-internal rising clk edge. The simulation grid points are the comparator
decision instants, theta after each chip edge:
    theta = d_ck - t_cmp
d_ck is the DFF clock edge after the chip edge (forwarded uo[5], or the shared oscillator) and
t_cmp is the comparator delay (the DFF latches what the comparator saw t_cmp earlier).

ui[3] capture edge (chip CFG.adc_neg): 0 = rising clk edge; 1 = falling edge half a clk earlier
(re-timed inside the chip and used at the next rising edge; `latency` counts that rising edge);
"auto" picks the edge with the larger worst-case margin, as a host would at bring-up.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

import numpy as np


@dataclass
class Timing:
    h: float            # clk period
    theta: float        # decision instant after the chip edge
    exc_n: int          # whole-step delay of uo[1] edges relative to the grid
    exc_phi: float      # fractional delay (0..1)
    dac_n: int
    dac_phi: float
    latency: int        # chip edges between a decision and the edge that captures it (>= 1)
    arrival: float      # ui[3] arrival after the chip edge that follows its decision instant
    setup_margin: float  # worst case (incl. chip_unc), s
    hold_margin: float
    p_error: float      # probability that a capture violates setup/hold (jitter, Gaussian)
    sigma: float        # rms arrival spread used for p_error
    adc_neg: int = 0    # capture edge used (CFG.adc_neg)

    def as_dict(self):
        return asdict(self)


def analyze(cfg: dict) -> Timing:
    t = cfg["timing"]
    h = 1.0 / float(cfg["clock"]["f"])
    lg = cfg["parts"]["logic"]
    t_cmp = float(cfg["parts"]["comparator"]["tpd"])
    tco = float(lg["dff"]["tco"])
    tbuf = float(lg["buf"]["tpd"])
    if cfg["clock"]["source"] == "uo5":
        d_ck = float(t["d_uo5"])
    elif cfg["clock"]["source"] == "board":
        d_ck = float(t["d_board_ck"]) - float(t["d_clk_in"])
    else:
        raise ValueError(cfg["clock"]["source"])
    theta = d_ck - t_cmp
    d_exc = float(t["d_uo"]) + tbuf - theta
    exc_n = math.floor(d_exc / h)
    exc_phi = d_exc / h - exc_n
    d_dac = t_cmp + tco + tbuf
    dac_n = math.floor(d_dac / h)
    dac_phi = d_dac / h - dac_n
    # ui[3] arrival measured from the chip edge whose decision instant precedes it
    a = d_ck + tco + float(t["d_ui"])
    setup, hold, unc = float(t["chip_setup"]), float(t["chip_hold"]), float(t["chip_unc"])
    sigma = math.sqrt(float(t["jitter_rms"]) ** 2 + (unc / 3) ** 2)
    from math import erf, sqrt

    def q(x):
        return 0.5 * (1 - erf(x / (sigma * sqrt(2)))) if sigma > 0 else float(x < 0)

    def edge(neg):
        off = 0.5 * h if neg else 0.0          # capture instant of "edge L" is L*h - off
        L = max(1, math.ceil((a + setup + off) / h))
        # if the value arrives before the edge L-1 hold window closes it is captured by edge L-1
        setup_m = L * h - off - a - setup
        hold_m = a - ((L - 1) * h - off) - hold
        return L, setup_m, hold_m

    sel = cfg.get("chip", {}).get("adc_neg", 0)
    if str(sel) == "auto":
        cand = [(min(edge(n)[1:]), -n, n) for n in (0, 1)]
        neg = max(cand)[2]
    else:
        neg = int(sel)
    L, setup_m, hold_m = edge(neg)
    sm, hm = setup_m - unc, hold_m - unc
    p = q(setup_m) + q(hold_m)
    return Timing(h, theta, exc_n, exc_phi, dac_n, dac_phi, L, a, sm, hm, min(p, 1.0), sigma, neg)


def capture(q: np.ndarray, tm: Timing, rng: np.random.Generator) -> np.ndarray:
    """ui[3] at chip edge m (array over edges, same length as q). Decision k is made at the grid
    point theta after edge k+1 and is captured at edge k + 1 + tm.latency. Captures that violate
    timing take a random value of the two candidate decisions."""
    L = tm.latency + 1
    ui = np.zeros_like(q)
    ui[L:] = q[:-L]
    if tm.p_error > 1e-12:
        bad = rng.random(len(ui)) < tm.p_error
        if bad.any():
            alt = np.roll(ui, 1)
            pick = rng.random(len(ui)) < 0.5
            ui = np.where(bad & pick, alt, ui)
    return ui
