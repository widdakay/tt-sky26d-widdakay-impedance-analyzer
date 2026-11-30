"""Linear lumped-circuit engine (nodal analysis -> state space -> exact ZOH discretisation).

Adapted from the SFE1 system co-simulation (asic/sfe1/integration/system/circuit.py): same
element set (C, G, Norton sources, VCCS), plus independent current-source inputs (noise),
gyrator inductors, Kron reduction of capacitor-less nodes, fractional input delays and a modal
(eigen) propagator that runs long input sequences through scipy.signal.lfilter.

Ground is node "0" (0 V absolute). Every node with a capacitor is a state; nodes without one are
eliminated algebraically. Dynamic nodes also get C_NODE_MIN so floating capacitors (e.g. a TIA Cf
between two otherwise capacitor-less nodes) do not make the capacitance matrix singular.

Discretisation. Inputs are piecewise constant. Input j changes value at a fixed fraction phi_j of
each step (a pad or gate delay that is not a whole number of steps), so over step i it holds the
"early" value w_j[i-1] on [0, phi_j h) and the "late" value w_j[i] on [phi_j h, h). This is exact.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
from scipy.linalg import expm
from scipy.signal import lfilter

C_NODE_MIN = 1e-15   # F, added to every dynamic node (keeps Cm invertible); ~board-trace scale
G_LEAK = 1e-12      # S, every node to ground (1 Tohm board leakage): no floating nodes

Ctl = Union[str, Tuple[str, str]]  # node name, or ("in", input name)


class Circuit:
    def __init__(self):
        self.nodes: Dict[str, int] = {}
        self.inputs: Dict[str, int] = {}
        self.caps: List[Tuple[str, str, float]] = []
        self.conds: List[Tuple[str, str, float]] = []
        self.srcs: List[Tuple[str, str, float]] = []        # (node, input, g): g*(u - v) into node
        self.isrcs: List[Tuple[str, str, str, float]] = []  # (a, b, input, k): k*u from b into a
        self.vccs: List[Tuple[str, Ctl, Ctl, float]] = []   # gm*(v_p - v_n) into out
        self.meta: Dict[str, dict] = {}                     # free-form annotations (op-amps, ...)

    # ---------------------------------------------------------------- construction
    def node(self, name: str) -> str:
        if name != "0" and name not in self.nodes:
            self.nodes[name] = len(self.nodes)
        return name

    def inp(self, name: str) -> Tuple[str, str]:
        if name not in self.inputs:
            self.inputs[name] = len(self.inputs)
        return ("in", name)

    def C(self, a: str, b: str, c: float):
        if c > 0:
            self.node(a), self.node(b)
            self.caps.append((a, b, float(c)))

    def G(self, a: str, b: str, g: float):
        if g > 0:
            self.node(a), self.node(b)
            self.conds.append((a, b, float(g)))

    def R(self, a: str, b: str, r: float):
        if r <= 0:
            raise ValueError(f"R({a},{b}) must be > 0, got {r}")
        self.G(a, b, 1.0 / r)

    def src(self, node: str, inp: str, g: float):
        """Norton equivalent of voltage source u_inp behind resistance 1/g, into node."""
        self.node(node)
        self.inp(inp)
        self.srcs.append((node, inp, float(g)))

    def V(self, node: str, inp: str, r: float = 1e-3):
        """Voltage source u_inp (to ground) with series resistance r into node."""
        self.src(node, inp, 1.0 / r)

    def I(self, a: str, b: str, inp: str, k: float = 1.0):
        """Current k*u_inp flowing from node b through the source into node a."""
        self.node(a), self.node(b)
        self.inp(inp)
        self.isrcs.append((a, b, inp, float(k)))

    def gm(self, out: str, p: Ctl, n: Ctl, gm: float):
        self.node(out)
        for c in (p, n):
            if isinstance(c, tuple):
                self.inp(c[1])
            else:
                self.node(c)
        self.vccs.append((out, p, n, float(gm)))

    def L(self, a: str, b: str, l: float, tag: str):
        """Inductor between a and b as a gyrator (g = 1 S) loaded by C = l: exact for linear AC."""
        if l <= 0:
            return
        x = self.node(f"L_{tag}")
        self.C(x, "0", l)          # i_L is represented by v_x (1 V = 1 A)
        # v_x' = (v_a - v_b)/L  :  current (v_a - v_b) into x
        self.gm(x, a, b, 1.0)
        # inductor current v_x flows a -> b
        self.gm(a, "0", x, 1.0)    # -v_x into a
        self.gm(b, x, "0", 1.0)    # +v_x into b

    # ---------------------------------------------------------------- matrices
    def matrices(self):
        n, m = len(self.nodes), len(self.inputs)
        Cm = np.zeros((n, n))
        Gm = np.zeros((n, n))
        Bm = np.zeros((n, m))
        ix = self.nodes

        def stamp2(M, a, b, v):
            ia, ib = ix.get(a), ix.get(b)
            if ia is not None:
                M[ia, ia] += v
            if ib is not None:
                M[ib, ib] += v
            if ia is not None and ib is not None:
                M[ia, ib] -= v
                M[ib, ia] -= v

        for a, b, c in self.caps:
            stamp2(Cm, a, b, c)
        for a, b, g in self.conds:
            stamp2(Gm, a, b, g)
        Gm[np.diag_indices(n)] += G_LEAK
        for nd, u, g in self.srcs:
            Gm[ix[nd], ix[nd]] += g
            Bm[ix[nd], self.inputs[u]] += g
        for a, b, u, k in self.isrcs:
            if a in ix:
                Bm[ix[a], self.inputs[u]] += k
            if b in ix:
                Bm[ix[b], self.inputs[u]] -= k
        for out, pp, nn, g in self.vccs:
            if out not in ix:
                continue
            io = ix[out]
            for c, sgn in ((pp, 1.0), (nn, -1.0)):
                if isinstance(c, tuple):
                    Bm[io, self.inputs[c[1]]] += sgn * g
                elif c != "0":
                    Gm[io, ix[c]] -= sgn * g
        return Cm, Gm, Bm

    # ---------------------------------------------------------------- AC (truth / checks)
    def ac(self, f, u: Dict[str, complex], nodes: Sequence[str]) -> np.ndarray:
        """Phasor node voltages, shape (len(f), len(nodes)), for input phasors u."""
        Cm, Gm, Bm = self.matrices()
        uu = np.zeros(len(self.inputs), complex)
        for k, v in u.items():
            if k in self.inputs:
                uu[self.inputs[k]] = v
        rhs = Bm @ uu
        idx = [self.nodes[nm] for nm in nodes]
        f = np.atleast_1d(np.asarray(f, float))
        out = np.empty((len(f), len(nodes)), complex)
        for i, fi in enumerate(f):
            x = np.linalg.solve(1j * 2 * np.pi * fi * Cm + Gm, rhs)
            out[i] = x[idx]
        return out

    def dc(self, u: Dict[str, float]) -> Dict[str, float]:
        Cm, Gm, Bm = self.matrices()
        uu = np.zeros(len(self.inputs))
        for k, v in u.items():
            if k in self.inputs:
                uu[self.inputs[k]] = v
        x = np.linalg.solve(Gm, Bm @ uu)
        return {k: x[i] for k, i in self.nodes.items()}


class StateSpace:
    """Continuous state space of a Circuit after Kron reduction: x' = A x + B u,
    y_node = Cx[node] x + Du[node] u for every node."""

    def __init__(self, ckt: Circuit):
        Cm, Gm, Bm = ckt.matrices()
        n = Cm.shape[0]
        dyn = np.where(np.abs(Cm).sum(axis=1) > 0)[0]
        alg = np.setdiff1d(np.arange(n), dyn)
        Cd = Cm[np.ix_(dyn, dyn)] + C_NODE_MIN * np.eye(len(dyn))
        Gdd, Gda = Gm[np.ix_(dyn, dyn)], Gm[np.ix_(dyn, alg)]
        Gad, Gaa = Gm[np.ix_(alg, dyn)], Gm[np.ix_(alg, alg)]
        Bd, Ba = Bm[dyn], Bm[alg]
        if len(alg):
            Gaa_inv_Gad = np.linalg.solve(Gaa, Gad)
            Gaa_inv_Ba = np.linalg.solve(Gaa, Ba)
            Gr = Gdd - Gda @ Gaa_inv_Gad
            Br = Bd - Gda @ Gaa_inv_Ba
        else:
            Gaa_inv_Gad = np.zeros((0, len(dyn)))
            Gaa_inv_Ba = np.zeros((0, Bm.shape[1]))
            Gr, Br = Gdd, Bd
        self.A = -np.linalg.solve(Cd, Gr)
        self.B = np.linalg.solve(Cd, Br)
        self.n, self.m = len(dyn), Bm.shape[1]
        self.inputs = dict(ckt.inputs)
        self.node_names = list(ckt.nodes)
        # output maps for every node
        self._Cx: Dict[str, np.ndarray] = {}
        self._Du: Dict[str, np.ndarray] = {}
        dpos = {int(k): i for i, k in enumerate(dyn)}
        apos = {int(k): i for i, k in enumerate(alg)}
        for name, k in ckt.nodes.items():
            if k in dpos:
                c = np.zeros(self.n)
                c[dpos[k]] = 1.0
                self._Cx[name] = c
                self._Du[name] = np.zeros(self.m)
            else:
                i = apos[k]
                self._Cx[name] = -Gaa_inv_Gad[i]
                self._Du[name] = Gaa_inv_Ba[i]

    def out(self, nodes: Sequence[str]):
        Cx = np.array([self._Cx[nm] if nm != "0" else np.zeros(self.n) for nm in nodes])
        Du = np.array([self._Du[nm] if nm != "0" else np.zeros(self.m) for nm in nodes])
        return Cx.reshape(len(nodes), self.n), Du.reshape(len(nodes), self.m)

    def ivec(self, u: Dict[str, float]) -> np.ndarray:
        uu = np.zeros(self.m)
        for k, v in u.items():
            if k in self.inputs:
                uu[self.inputs[k]] = v
        return uu

    def steady(self, u: np.ndarray) -> np.ndarray:
        """DC operating point for constant input u."""
        return -np.linalg.solve(self.A, self.B @ u)

    def transfer(self, f, inp: str, nodes: Sequence[str]) -> np.ndarray:
        """Continuous transfer from input `inp` to node voltages, shape (len(f), len(nodes))."""
        Cx, Du = self.out(nodes)
        b = self.B[:, self.inputs[inp]]
        d = Du[:, self.inputs[inp]]
        f = np.atleast_1d(np.asarray(f, float))
        res = np.empty((len(f), len(nodes)), complex)
        I = np.eye(self.n)
        for i, fi in enumerate(f):
            x = np.linalg.solve(1j * 2 * np.pi * fi * I - self.A, b)
            res[i] = Cx @ x + d
        return res


def _phi_integrals(a: np.ndarray, t: float):
    """(exp(a t) - 1)/a, safe for a -> 0 (complex a allowed)."""
    at = a * t
    small = np.abs(at) < 1e-8
    out = np.empty_like(at, dtype=complex)
    out[~small] = np.expm1(at[~small]) / a[~small]
    out[small] = t * (1 + at[small] / 2)
    return out


class Modal:
    """Exact discretisation at step h with per-input fractional delays, in modal coordinates.

    Propagate with run(); every input sequence is the per-step "late" value w[i] (see module doc).
    """

    def __init__(self, ss: StateSpace, h: float, phi: Optional[Dict[str, float]] = None,
                 check: bool = True):
        self.ss, self.h = ss, h
        phi = phi or {}
        self.phi = np.array([float(phi.get(name, 0.0)) for name in sorted(ss.inputs, key=ss.inputs.get)])
        if np.any((self.phi < 0) | (self.phi >= 1)):
            raise ValueError("fractional delays must be in [0, 1)")
        lam, V = np.linalg.eig(ss.A)
        self.lam_c = lam
        self.V = V
        self.Vinv = np.linalg.inv(V)
        self.cond = np.linalg.cond(V)
        if check:
            err = np.abs(V @ np.diag(lam) @ self.Vinv - ss.A).max() / max(np.abs(ss.A).max(), 1e-30)
            self.recon_err = err
            if err > 1e-6 or self.cond > 1e12:
                raise np.linalg.LinAlgError(f"ill-conditioned modal decomposition (cond={self.cond:.2e}, err={err:.1e})")
        self.lam = np.exp(lam * h)                       # discrete poles
        bt = self.Vinv @ ss.B                            # (n, m)
        self.bt = bt
        self.tau = self.phi * h
        tau = self.phi * h                               # (m,)
        # late part over [tau, h): integral = (e^{a(h-tau)}-1)/a
        late = np.stack([_phi_integrals(lam, h - t) for t in tau], axis=1)          # (n, m)
        early = np.stack([np.exp(lam * (h - t)) * _phi_integrals(lam, t) for t in tau], axis=1)
        self.GL = late * bt
        self.GE = early * bt

    def to_modal(self, x: np.ndarray) -> np.ndarray:
        return self.Vinv @ x

    def run(self, W: np.ndarray, x0: np.ndarray, w_prev: Optional[np.ndarray] = None,
            nodes: Sequence[str] = (), rows=None, cols=None, z0=None):
        """Propagate N steps. W: (N, len(cols)) late input values per step for input columns
        `cols` (default: all inputs; the others are zero). Outputs at the END of each step use the
        input value W[i]; give them as node names or as rows=(Cx, Du) (Du over all inputs).
        Returns (Y (N, ny), z_end modal state, x_end)."""
        N = W.shape[0]
        cols = np.arange(self.ss.m) if cols is None else np.asarray(cols)
        if w_prev is None:
            w_prev = W[0]
        Wp = np.vstack([w_prev[None, :], W[:-1]])
        F = W @ self.GL[:, cols].T + Wp @ self.GE[:, cols].T      # (N, n) complex
        if z0 is None:
            z0 = self.to_modal(x0)
        if rows is None:
            rows = self.ss.out(nodes)
        Cx, Du = rows
        ny = Cx.shape[0]
        Cm = Cx @ self.V                                 # (ny, n)
        Y = np.zeros((N, ny))
        z_end = np.empty(self.ss.n, complex)
        for k in range(self.ss.n):
            zk, _ = lfilter([1.0], [1.0, -self.lam[k]], F[:, k], zi=[self.lam[k] * z0[k]])
            z_end[k] = zk[-1]
            if ny:
                Y += np.real(np.outer(zk, Cm[:, k]))
        if ny:
            Y += W @ Du[:, cols].T
        x_end = np.real(self.V @ z_end)
        return Y, z_end, x_end


class Direct:
    """Same discretisation in real state coordinates (the production propagator: exact and
    numerically robust for the stiff, widely spread poles of a board netlist).
    Only the inputs named in `only` (default: all) get input matrices; the rest stay zero."""

    def __init__(self, ss: StateSpace, h: float, phi: Optional[Dict[str, float]] = None,
                 only: Optional[Sequence[str]] = None):
        self.ss, self.h = ss, h
        phi = phi or {}
        n, m = ss.n, ss.m
        names = sorted(ss.inputs, key=ss.inputs.get)
        use = set(names if only is None else only)
        self.Phi = expm(ss.A * h)
        self.GL = np.zeros((n, m))
        self.GE = np.zeros((n, m))
        cache = {}

        def integ(t):
            """(e^{A t}, int_0^t e^{A s} ds B) for all inputs, cached per t."""
            key = round(t / h, 12)
            if key not in cache:
                M = np.zeros((n + m, n + m))
                M[:n, :n] = ss.A * t
                M[:n, n:] = ss.B * t
                E = expm(M)
                cache[key] = (E[:n, :n], E[:n, n:])
            return cache[key]

        for j, name in enumerate(names):
            if name not in use:
                continue
            t = float(phi.get(name, 0.0)) * h
            P2, G2 = integ(h - t)
            self.GL[:, j] = G2[:, j]
            if t > 0:
                _, G1 = integ(t)
                self.GE[:, j] = P2 @ G1[:, j]
        self._integ = integ

    def edge_gain(self, tau: float, bvec: np.ndarray) -> np.ndarray:
        """State change per second of transition-time shift at fraction tau (s) of a step,
        per unit input step: e^{A (h - tau)} b."""
        P2, _ = self._integ(self.h - tau)
        return P2 @ bvec

    def run(self, W, x0, w_prev=None, nodes=()):
        """Python reference loop (tests). W: (N, m) late input values for all inputs."""
        N = W.shape[0]
        if w_prev is None:
            w_prev = W[0]
        Wp = np.vstack([w_prev[None, :], W[:-1]])
        F = W @ self.GL.T + Wp @ self.GE.T
        Cx, Du = self.ss.out(nodes)
        Y = np.zeros((N, len(nodes)))
        x = x0.copy()
        for i in range(N):
            x = self.Phi @ x + F[i]
            if len(nodes):
                Y[i] = Cx @ x
        if len(nodes):
            Y += W @ Du.T
        return Y, None, x
