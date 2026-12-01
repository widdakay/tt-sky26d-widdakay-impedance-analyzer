"""Devices under test, fixture parasitics, and their exact impedance ("truth").

A DUT is a two-terminal network between nodes A and B. The board reaches it through a
4-terminal (Kelvin) fixture: force leads Hc->A and Lc->B carry the current, sense leads Hp->A
and Lp->B carry none.

Elements (YAML `elements:` list, or built-in `kind:`):
  [R, a, b, ohm]  [C, a, b, farad]  [L, a, b, henry]
  [CPE, a, b, Q, n]                 constant-phase element Z = 1/(Q (jw)^n)
  [COLE, a, b, R0, Rinf, tau, alpha]  Z = Rinf + (R0-Rinf)/(1 + (jw tau)^alpha)
Node names other than A/B are internal. CPE and COLE are fitted with an RC ladder (Foster form,
non-negative least squares over 300 Hz/30 .. 30 MHz) for the time-domain circuit; their truth uses
the exact formula, and the fit error is reported separately (fit_error()).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
from scipy.optimize import nnls

from .circuit import Circuit
from . import blocks

FIT_F = np.logspace(np.log10(10.0), np.log10(30e6), 200)


def _foster_fit(zfun, f=FIT_F, per_decade=4):
    """Fit Z(f) = R_inf + sum_k Rk/(1 + jw Rk Ck) (+ optional series C) with Rk >= 0, fixed taus.
    Returns (rinf, [(Rk, tauk)], c_series or None)."""
    w = 2 * np.pi * f
    z = zfun(f)
    taus = np.logspace(np.log10(1 / w.max()) - 1, np.log10(1 / w.min()) + 1,
                       int(per_decade * (np.log10(w.max() / w.min()) + 2)))
    cols = [np.ones_like(w)] + [1 / (1 + 1j * w * t) for t in taus]
    # optional series capacitor 1/(jwC): parameter is 1/C >= 0
    cols.append(1 / (1j * w))
    M = np.array(cols).T
    wt = 1 / np.abs(z)                         # relative error weighting
    Mr = np.vstack([np.real(M * wt[:, None]), np.imag(M * wt[:, None])])
    zr = np.concatenate([np.real(z * wt), np.imag(z * wt)])
    x, _ = nnls(Mr, zr, maxiter=5000)
    rinf = x[0]
    secs = [(x[i + 1], taus[i]) for i in range(len(taus)) if x[i + 1] > 1e-12 * np.abs(z).max()]
    cser = 1 / x[-1] if x[-1] > 0 else None
    return rinf, secs, cser


def _z_elem(e, f):
    w = 2 * np.pi * np.asarray(f, float)
    k = e[0].upper()
    if k == "R":
        return np.full_like(w, float(e[3]), dtype=complex)
    if k == "C":
        return 1 / (1j * w * float(e[3]))
    if k == "L":
        return 1j * w * float(e[3])
    if k == "CPE":
        return 1 / (float(e[3]) * (1j * w) ** float(e[4]))
    if k == "COLE":
        r0, rinf, tau, a = map(float, e[3:7])
        return rinf + (r0 - rinf) / (1 + (1j * w * tau) ** a)
    raise ValueError(f"unknown element {e}")


@dataclass
class DUT:
    name: str
    elements: List[list]
    description: str = ""
    _fits: dict = field(default_factory=dict)

    # ---------------------------------------------------------------- truth
    def z(self, f) -> np.ndarray:
        """Exact impedance A-B (uses exact CPE/COLE formulas)."""
        f = np.atleast_1d(np.asarray(f, float))
        out = np.empty(len(f), complex)
        for i, fi in enumerate(f):
            out[i] = self._solve(fi)
        return out

    def _solve(self, f):
        nodes = {"A": 0, "B": -1}
        for e in self.elements:
            for nd in e[1:3]:
                if nd not in nodes:
                    nodes[nd] = len([k for k in nodes if nodes[k] >= 0])
        n = len([k for k in nodes if nodes[k] >= 0])
        Y = np.zeros((n, n), complex)
        for e in self.elements:
            y = 1 / _z_elem(e, [f])[0]
            a, b = nodes[e[1]], nodes[e[2]]
            for i, j in ((a, a), (b, b)):
                if i >= 0:
                    Y[i, j] += y
            if a >= 0 and b >= 0:
                Y[a, b] -= y
                Y[b, a] -= y
        rhs = np.zeros(n, complex)
        rhs[0] = 1.0                            # 1 A into A, out of B (ground)
        v = np.linalg.solve(Y, rhs)
        return v[0]

    # ---------------------------------------------------------------- circuit
    def stamp(self, ckt: Circuit, a: str, b: str, prefix: str):
        def nm(x):
            return a if x == "A" else b if x == "B" else f"{prefix}:{x}"
        for i, e in enumerate(self.elements):
            k = e[0].upper()
            p, q = nm(e[1]), nm(e[2])
            tag = f"{prefix}:{i}"
            if k == "R":
                blocks.resistor(ckt, p, q, float(e[3]), tag)
            elif k == "C":
                ckt.C(p, q, float(e[3]))
            elif k == "L":
                ckt.L(p, q, float(e[3]), tag)
            elif k in ("CPE", "COLE"):
                rinf, secs, cser = self._fit(i, e)
                cur = p
                if rinf > 0:
                    nx = f"{tag}:r"
                    blocks.resistor(ckt, cur, nx, rinf, f"{tag}:rinf")
                    cur = nx
                if cser is not None:
                    nx = f"{tag}:c"
                    ckt.C(cur, nx, cser)
                    cur = nx
                for j, (rk, tk) in enumerate(secs):
                    nx = q if j == len(secs) - 1 else f"{tag}:s{j}"
                    blocks.resistor(ckt, cur, nx, rk, f"{tag}:{j}")
                    ckt.C(cur, nx, tk / rk)
                    cur = nx
                if not secs:
                    ckt.R(cur, q, 1e-3)
            else:
                raise ValueError(e)

    def _fit(self, i, e):
        if i not in self._fits:
            self._fits[i] = _foster_fit(lambda f: _z_elem(e, f))
        return self._fits[i]

    def z_model(self, f) -> np.ndarray:
        """Impedance of the network actually stamped (includes CPE/COLE fit error)."""
        ckt = Circuit()
        self.stamp(ckt, "A", "B", "D")
        ckt.R("B", "0", 1e-9)  # tie B to ground
        ckt.I("A", "0", "itest")
        return ckt.ac(f, {"itest": 1.0}, ["A"])[:, 0]

    def fit_error(self, f) -> np.ndarray:
        return self.z_model(f) / self.z(f) - 1


@dataclass
class Fixture:
    """Kelvin fixture/cable parasitics between the board terminals and the DUT."""
    r_force: float = 0.05      # ohm, each force lead
    l_force: float = 50e-9     # H, each force lead
    r_sense: float = 0.05
    c_ab: float = 0.3e-12      # F, stray capacitance A-B (in parallel with the DUT)
    c_ag: float = 2e-12        # F, A to ground (shield)
    c_bg: float = 2e-12

    def stamp(self, ckt: Circuit, hc, hp, lp, lc, a="DUT_A", b="DUT_B"):
        for side, f_node, s_node, node in (("A", hc, hp, a), ("B", lc, lp, b)):
            mid = f"FX_{side}_l"
            blocks.resistor(ckt, f_node, mid, self.r_force, f"FX:{side}:rf")
            if self.l_force > 0:
                ckt.L(mid, node, self.l_force, f"FX_{side}")
            else:
                ckt.R(mid, node, 1e-6)
            blocks.resistor(ckt, s_node, node, self.r_sense, f"FX:{side}:rs")
        ckt.C(a, b, self.c_ab)
        ckt.C(a, "0", self.c_ag)
        ckt.C(b, "0", self.c_bg)
        return a, b


# ---------------------------------------------------------------- library / loading
def builtin(kind: str, **p) -> DUT:
    k = kind.lower()
    if k == "r":
        return DUT(f"R {p['r']:g}", [["R", "A", "B", p["r"]]])
    if k == "c":
        return DUT(f"C {p['c']:g}", [["C", "A", "B", p["c"]]])
    if k == "rc_par":
        return DUT(f"{p['r']:g}||{p['c']:g}", [["R", "A", "B", p["r"]], ["C", "A", "B", p["c"]]])
    if k == "rc_ser":
        return DUT(f"{p['r']:g}+{p['c']:g}", [["R", "A", "m", p["r"]], ["C", "m", "B", p["c"]]])
    if k == "randles":
        return DUT("Randles", [["R", "A", "m", p["rs"]], ["R", "m", "B", p["rct"]], ["C", "m", "B", p["cdl"]]])
    if k == "coil":
        return DUT("coil", [["L", "A", "m", p["l"]], ["R", "m", "B", p["rs"]], ["C", "A", "B", p.get("cp", 1e-12)]])
    raise ValueError(kind)


def load(path_or_dict) -> DUT:
    import yaml
    d = path_or_dict
    if isinstance(d, str):
        with open(d) as fh:
            d = yaml.safe_load(fh)
    if "elements" in d:
        return DUT(d.get("name", "dut"), d["elements"], d.get("description", ""))
    p = dict(d)
    kind = p.pop("kind")
    name = p.pop("name", None)
    desc = p.pop("description", "")
    dut = builtin(kind, **{k: float(v) for k, v in p.items()})
    if name:
        dut.name = name
    dut.description = desc
    return dut


def fixture_from(d: Optional[dict]) -> Fixture:
    return Fixture(**{k: float(v) for k, v in (d or {}).items()})
