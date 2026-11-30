"""Acquisition engine: excitation pin sequence in -> 1-bit ui[3] stream out, for one board state.

One exact discrete-time loop (C, with a numpy fallback) advances the whole board netlist at the
decision instants (one per clk): excitation x reference level, VREF, DAC feedback with its
fractional delay and clock jitter, then the comparator decides. Every op-amp's output voltage,
first-stage slew indicator and output current are tracked as min/max.

Noise from every resistor and op-amp is linear and Gaussian, so it is added at the comparator
node as one synthesised sequence whose PSD is the exact (aliased) sum of each source through its
transfer function (noise.py). Reference noise is applied in the time domain (it multiplies the
excitation and DAC levels). Large-signal limits are checked, not applied: a violation means the
result is not trustworthy and is reported as such.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from . import board as B
from . import noise as NZ
from . import timing as T
from .circuit import Direct, Modal, StateSpace
from .dut import DUT, Fixture

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.environ.get("AFE_BUILD", os.path.join(HERE, "..", "..", "build", "sim"))
CHUNK = 1 << 15

_lib = None


def _load_lib():
    global _lib
    if _lib is not None:
        return _lib or None
    src = os.path.join(HERE, "_loop.c")
    tag = hashlib.sha1(open(src, "rb").read()).hexdigest()[:10]
    os.makedirs(BUILD, exist_ok=True)
    so = os.path.join(BUILD, f"_loop_{tag}.so")
    try:
        if not os.path.exists(so):
            subprocess.run(["cc", "-O3", "-march=native", "-shared", "-fPIC", "-o", so, src],
                           check=True, capture_output=True)
        lib = ctypes.CDLL(so)
        lib.board_loop.restype = None
        _lib = lib
    except Exception:
        _lib = False
    return _lib or None


def _p(a, t=ctypes.c_double):
    return a.ctypes.data_as(ctypes.POINTER(t))


@dataclass
class Prepared:
    st: B.State
    ckt: object
    ss: StateSpace
    dz: Direct
    cols: np.ndarray
    colnames: List[str]
    cv: np.ndarray            # comparator row (node - VMID): state part
    cdu: np.ndarray           # comparator row: input feedthrough (all inputs)
    Cy: np.ndarray            # op-amp rows (v, dv_a/dt, i_out)
    Dy: np.ndarray
    opamps: Dict[str, dict]
    loop: dict
    noise_fg: np.ndarray
    noise_S: np.ndarray


class Engine:
    def __init__(self, cfg: dict, dut: Optional[DUT], fixture: Fixture):
        self.cfg, self.dut, self.fixture = cfg, dut, fixture
        self.tm = T.analyze(cfg)
        self.h = self.tm.h
        self.fs = 1 / self.h
        self.vref = float(cfg["supplies"]["vref"])
        self._prep: Dict[B.State, Prepared] = {}
        s = cfg["supplies"]
        en, fc = float(s["ref_noise"]), float(s["ref_noise_fc"])
        self.ref_fg, self.ref_S = NZ.aliased(lambda f: en ** 2 / (1 + (f / fc) ** 2), self.fs, 1.0, K=0)

    # -------------------------------------------------------------- preparation
    def prepare(self, st: B.State) -> Prepared:
        if st in self._prep:
            return self._prep[st]
        ckt = B.build(self.cfg, st, self.dut, self.fixture)
        ss = StateSpace(ckt)
        phi = {"exc": self.tm.exc_phi, "dac": self.tm.dac_phi, "dacn": self.tm.dac_phi}
        colnames = [k for k in ("exc", "vref", "const1") if k in ss.inputs]
        dacnames = [k for k in ("dac", "dacn") if k in ss.inputs]
        dz = Direct(ss, self.h, phi, only=colnames + dacnames)
        cols = np.array([ss.inputs[k] for k in colnames])
        cx_c, du_c = ss.out([ckt.meta["cmp_node"]])
        cx_m, du_m = ss.out(["VMID"])
        cv, cdu = cx_c[0] - cx_m[0], du_c[0] - du_m[0]
        rows_cx, rows_du, opamps = [], [], {}
        for name, lim in ckt.meta["limits"].items():
            cxo, duo = ss.out([lim["out"]])
            cxb, dub = ss.out([lim["internal"]])
            cxa, _ = ss.out([f"OA_{name}_a"])
            gout = 1.0 / lim["rout"]
            base = len(rows_cx)
            rows_cx += [cxo[0], cxa[0] @ ss.A, gout * (cxb[0] - cxo[0])]
            rows_du += [duo[0], cxa[0] @ ss.B, gout * (dub[0] - duo[0])]
            opamps[name] = dict(lim, rows=(base, base + 1, base + 2))
        Cy, Dy = np.array(rows_cx), np.array(rows_du)
        loop = {}
        sgn = np.zeros(ss.m)
        if "dac" in ss.inputs:
            sgn[ss.inputs["dac"]] = 1.0
            if "dacn" in ss.inputs:
                sgn[ss.inputs["dacn"]] = -1.0
            xd = -np.linalg.solve(ss.A, ss.B @ sgn)
            loop = dict(sgn=sgn, ge=dz.GE @ sgn, gl=dz.GL @ sgn,
                        gj=dz.edge_gain(self.tm.dac_phi * self.h, ss.B @ sgn),
                        xd=xd, g_dc=float(cv @ xd + cdu @ sgn), dy=Dy @ sgn, dv=float(cdu @ sgn))
        modal = Modal(ss, self.h, None, check=False)   # eigen-form only for noise transfer functions
        nm = ckt.meta.get("noise", {})
        fg, S = NZ.aliased(lambda f: NZ.modal_psd(modal, cv, cdu, nm, f), self.fs, 10.0, npts=800)
        p = Prepared(st, ckt, ss, dz, cols, colnames, cv, cdu, Cy, Dy, opamps, loop, fg, S)
        self._prep[st] = p
        return p

    # -------------------------------------------------------------- acquisition
    def acquire(self, st: B.State, r: np.ndarray, seed: int = 0, noise: bool = True,
                force_py: bool = False, keep_v: bool = False, check_from: int = 0) -> dict:
        """r: uo[1] level after each chip edge (0/1), length N. Returns ui3 per edge and checks."""
        p = self.prepare(st)
        rng = np.random.default_rng(seed)
        N = len(r)
        h, vref = self.h, self.vref
        P = self.cfg["parts"]["comparator"]
        nref = NZ.synth(N, self.fs, self.ref_fg, self.ref_S, rng) if noise else np.zeros(N)
        lvl = vref + nref
        n_e = self.tm.exc_n
        rr = np.asarray(r, float)
        if n_e > 0:
            w_r = np.concatenate([np.full(n_e, rr[0]), rr[:N - n_e]])
        elif n_e < 0:
            w_r = np.concatenate([rr[-n_e:], np.full(-n_e, rr[-1])])
        else:
            w_r = rr

        def wcols(i0, i1):
            W = np.empty((i1 - i0, len(p.cols)))
            for c, k in enumerate(p.colnames):
                W[:, c] = (w_r[i0:i1] * lvl[i0:i1]) if k == "exc" else (lvl[i0:i1] if k == "vref" else 1.0)
            return W

        # operating point before the record; the DAC sits at the level that balances the input
        W0 = wcols(0, 1)[0]
        u0 = np.zeros(p.ss.m)
        u0[p.cols] = W0
        L = p.loop
        if L:
            u0[p.ss.inputs["dac"]] = vref / 2
            if "dacn" in p.ss.inputs:
                u0[p.ss.inputs["dacn"]] = vref / 2
        x = p.ss.steady(u0)
        dbar = 0.0
        if L:
            v0 = float(p.cv @ x + p.cdu @ u0)
            dbar = float(np.clip((float(P["offset"]) - v0) / L["g_dc"], -vref / 2, vref / 2))
            x = x + L["xd"] * dbar
        # the DAC inputs are constant VREF/2 in the deterministic forcing; the loop adds deltas
        dac_base = np.zeros(p.ss.n)
        dac_du_y = np.zeros(p.Cy.shape[0])
        dac_du_v = 0.0
        if L:
            ub = np.zeros(p.ss.m)
            for k in ("dac", "dacn"):
                if k in p.ss.inputs:
                    ub[p.ss.inputs[k]] = vref / 2
            dac_base = (p.dz.GL + p.dz.GE) @ ub
            dac_du_y = p.Dy @ ub
            dac_du_v = float(p.cdu @ ub)
        vn = NZ.synth(N, self.fs, p.noise_fg, p.noise_S, rng) if noise else np.zeros(N)
        if p.ckt.meta["typ"] == "dither":
            dd = self.cfg["modulator"]["dither"]
            ph = ((np.arange(N) + 1) * h * float(dd["f"])) % 1.0
            vn = vn - float(dd["amp"]) * (4 * np.abs(ph - 0.5) - 1)
        cmpn = rng.standard_normal(N) * float(P["noise_rms"]) if noise else np.zeros(N)
        jit = rng.standard_normal(N) * float(self.cfg["timing"]["jitter_rms"]) if noise else np.zeros(N)
        ny = p.Cy.shape[0]
        ymin, ymax = np.full(ny, np.inf), np.full(ny, -np.inf)
        q = np.zeros(N, np.int8)
        d = np.zeros(N)
        vout = np.zeros(N)
        GLc, GEc = p.dz.GL[:, p.cols], p.dz.GE[:, p.cols]
        Dyc, cduc = p.Dy[:, p.cols], p.cdu[p.cols]
        ge = L.get("ge", np.zeros(p.ss.n))
        gl = L.get("gl", np.zeros(p.ss.n))
        gj = L.get("gj", np.zeros(p.ss.n))
        dy = L.get("dy", np.zeros(ny))
        dv = L.get("dv", 0.0)
        lib = None if force_py else _load_lib()
        Phi = np.ascontiguousarray(p.dz.Phi)
        Cy = np.ascontiguousarray(p.Cy)
        cv = np.ascontiguousarray(p.cv)
        wprev = W0
        x = np.ascontiguousarray(x)
        thr, hyst, nd = float(P["offset"]), float(P["hyst"]), self.tm.dac_n
        for i0 in range(0, N, CHUNK):
            i1 = min(N, i0 + CHUNK)
            W = wcols(i0, i1)
            Wp = np.vstack([wprev[None, :], W[:-1]])
            wprev = W[-1]
            F = np.ascontiguousarray(W @ GLc.T + Wp @ GEc.T + dac_base[None, :])
            YD = np.ascontiguousarray(W @ Dyc.T + dac_du_y[None, :])
            vd = np.ascontiguousarray(W @ cduc + dac_du_v)
            if lib is not None:
                lib.board_loop(ctypes.c_int(i0), ctypes.c_int(i1), ctypes.c_int(p.ss.n), ctypes.c_int(ny),
                               _p(Phi), _p(x), _p(F), _p(ge), _p(gl), _p(gj), _p(Cy), _p(YD), _p(dy),
                               _p(cv), _p(vd), ctypes.c_double(dv), _p(vn), _p(lvl), _p(cmpn), _p(jit),
                               ctypes.c_double(thr), ctypes.c_double(hyst), ctypes.c_double(vref / 2),
                               ctypes.c_int(nd), ctypes.c_int(1), ctypes.c_double(dbar),
                               ctypes.c_int(1 if L else 0), ctypes.c_int(check_from), _p(q, ctypes.c_int8), _p(d), _p(ymin),
                               _p(ymax), _p(vout))
            else:
                self._py_loop(i0, i1, Phi, x, F, ge, gl, gj, Cy, YD, dy, cv, vd, dv, vn, lvl, cmpn, jit,
                              thr, hyst, vref / 2, nd, dbar, bool(L), check_from, q, d, ymin, ymax, vout)
        checks = self._checks(p, ymin, ymax)
        ui3 = T.capture(q, self.tm, rng)
        out = dict(q=q, ui3=ui3, checks=checks, ok=all(c["ok"] for c in checks.values()),
                   ones=float(q.mean()), dbar=dbar)
        if keep_v:
            out["v"] = vout
        return out

    @staticmethod
    def _py_loop(k0, k1, Phi, x, F, ge, gl, gj, Cy, YD, dy, cv, vd, dv, vn, lvl, cmpn, jit,
                 thr, hyst, vhalf, nd, dbar, loop, kcheck, q, d, ymin, ymax, vout):
        for k in range(k0, k1):
            kc = k - k0
            late = early = 0.0
            if loop:
                late = d[k - 1 - nd] if k - 1 - nd >= 0 else dbar
                early = d[k - 2 - nd] if k - 2 - nd >= 0 else dbar
            xn = Phi @ x + F[kc]
            if loop:
                xn += ge * early + gl * late + gj * ((early - late) * jit[k])
            x[:] = xn
            if k >= kcheck:
                y = Cy @ x + YD[kc] + dy * late
                np.minimum(ymin, y, out=ymin)
                np.maximum(ymax, y, out=ymax)
            v = cv @ x + vd[kc] + dv * late + vn[k]
            vout[k] = v
            qprev = q[k - 1] if k > 0 else int(dbar > 0)
            th = thr + (-0.5 * hyst if qprev else 0.5 * hyst)
            qk = 1 if (v - th) + cmpn[k] > 0 else 0
            q[k] = qk
            d[k] = qk * lvl[k] - vhalf

    def _checks(self, p: Prepared, vmin, vmax) -> dict:
        res = {}
        for name, o in p.opamps.items():
            rv, rd, ri = o["rows"]
            sl = max(abs(vmin[rd]), abs(vmax[rd]))
            io = max(abs(vmin[ri]), abs(vmax[ri]))
            ok = (vmin[rv] >= o["vmin"]) and (vmax[rv] <= o["vmax"]) and sl <= o["sr"] and io <= o["iout"]
            res[name] = dict(part=o.get("part", ""), vmin=float(vmin[rv]), vmax=float(vmax[rv]),
                             slew=float(sl), iout=float(io), sr=o["sr"], iout_max=o["iout"],
                             lo=o["vmin"], hi=o["vmax"], ok=bool(ok))
        return res

    # -------------------------------------------------------------- frequency-domain helpers
    def transfer(self, st: B.State, f, node: str, inp: str = "exc"):
        p = self.prepare(st)
        H = p.ss.transfer(f, inp, [node, "VMID"])
        return H[:, 0] - H[:, 1]

    def noise_psd(self, st: B.State):
        p = self.prepare(st)
        return p.noise_fg, p.noise_S
