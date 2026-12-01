"""Macromodels stamped into a Circuit.

Every block registers its noise sources in ckt.meta["noise"] as {input_name: psd(f)} (one-sided,
V^2/Hz for voltage inputs, A^2/Hz for current inputs) and its large-signal limits in
ckt.meta["limits"] so the engine can check rail headroom, slew rate and output current.
"""
from __future__ import annotations

import math
from typing import Dict

import numpy as np

from .circuit import Circuit

KB = 1.380649e-23


def _reg(ckt: Circuit, key: str, name: str, val):
    ckt.meta.setdefault(key, {})[name] = val


def noise_src(ckt: Circuit, a: str, b: str, name: str, psd):
    """Current-noise input between a and b with one-sided PSD psd(f) [A^2/Hz]."""
    inp = f"n:{name}"
    ckt.I(a, b, inp)
    _reg(ckt, "noise", inp, psd)


def resistor(ckt: Circuit, a: str, b: str, r: float, name: str, T: float = 300.0, noise=True):
    ckt.R(a, b, r)
    if noise:
        s = 4 * KB * T / r
        noise_src(ckt, a, b, f"R:{name}", lambda f, s=s: np.full_like(np.asarray(f, float), s))


def opamp(ckt: Circuit, name: str, p: str, n: str, out: str, par: Dict):
    """Two-pole voltage-feedback op-amp.

    par: a0 (V/V), gbw (Hz), p2 (Hz, second pole), rout (ohm), cin_cm (F), cin_diff (F),
         en (V/rtHz), en_fc (Hz, 1/f corner), in (A/rtHz), sr (V/s), iout (A),
         vout_min/vout_max (V, absolute swing limits), vos (V, input offset)
    """
    a0, gbw = float(par["a0"]), float(par["gbw"])
    ca = 1e-12
    gm1 = 2 * math.pi * gbw * ca
    ra = a0 / gm1
    na, nb = f"OA_{name}_a", f"OA_{name}_b"
    en_inp = f"n:OA:{name}:en"
    ckt.gm(na, p, n, gm1)
    ckt.gm(na, ckt.inp(en_inp), "0", gm1)      # en in series with +input
    vos = float(par.get("vos", 0.0))
    if vos:
        ckt.gm(na, ckt.inp("const1"), "0", gm1 * vos)
    ckt.G(na, "0", 1.0 / ra)
    ckt.C(na, "0", ca)
    g2 = 1e-3
    ckt.gm(nb, na, "0", g2)
    ckt.G(nb, "0", g2)
    ckt.C(nb, "0", g2 / (2 * math.pi * float(par["p2"])))
    gout = 1.0 / float(par["rout"])
    ckt.gm(out, nb, "0", gout)
    ckt.G(out, "0", gout)
    ckt.C(p, "0", float(par.get("cin_cm", 0)))
    ckt.C(n, "0", float(par.get("cin_cm", 0)))
    ckt.C(p, n, float(par.get("cin_diff", 0)))
    en, fc = float(par.get("en", 0)), float(par.get("en_fc", 0))
    _reg(ckt, "noise", en_inp, lambda f, en=en, fc=fc: en ** 2 * (1 + fc / np.maximum(np.asarray(f, float), 1e-3)))
    inn = float(par.get("in", 0))
    if inn > 0:
        noise_src(ckt, p, "0", f"OA:{name}:inp", lambda f, s=inn ** 2: np.full_like(np.asarray(f, float), s))
        noise_src(ckt, n, "0", f"OA:{name}:inn", lambda f, s=inn ** 2: np.full_like(np.asarray(f, float), s))
    _reg(ckt, "limits", name, dict(kind="opamp", out=out, internal=nb, rout=float(par["rout"]),
                                    vmin=float(par.get("vout_min", -1e9)), vmax=float(par.get("vout_max", 1e9)),
                                    sr=float(par.get("sr", 1e30)), iout=float(par.get("iout", 1e30)),
                                    part=par.get("part", "")))


def switch(ckt: Circuit, a: str, b: str, on: bool, par: Dict, name: str):
    """Analog switch / relay contact: Ron when on, Coff when off, plus Cs/Cd to ground."""
    if on:
        resistor(ckt, a, b, float(par["ron"]), f"SW:{name}", noise=False)
    else:
        ckt.C(a, b, float(par.get("coff", 0)))
    ckt.C(a, "0", float(par.get("cs", 0)))
    ckt.C(b, "0", float(par.get("cd", 0)))


def driven(ckt: Circuit, out: str, inp: str, tau: float, rout: float, tag: str):
    """Voltage u_inp through a first-order edge-rate filter (tau) and output resistance rout."""
    if tau <= 0:
        ckt.src(out, inp, 1.0 / rout)
        return
    f = ckt.node(f"F_{tag}")
    ckt.src(f, inp, 1.0)
    ckt.C(f, "0", tau)                 # 1 S into tau farad: time constant tau
    ckt.gm(out, f, "0", 1.0 / rout)
    ckt.G(out, "0", 1.0 / rout)
