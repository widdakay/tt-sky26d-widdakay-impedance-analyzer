"""Host (MCU) measurement algorithms on top of the chip + board.

The host can only see what a real MCU sees: the chip's I/Q window results (and the uo[4] ready
pin). It controls relays/mux/range/PGA, FWORD and the clk edge of each control write (the SPI is
assumed synchronous to the chip clock, e.g. RP2040 PIO driving both: ASSUMPTION, see docs/board.md).

Window scheduling (one window = 256 clk = 12.8 us at 20 MHz):
  NCO period P = 65536 / 2^tz(F) clk (tz = trailing zero bits of FWORD). A window spans whole NCO
  periods only if P <= 256 (f >= 78 kHz with a suitable FWORD). Otherwise:
  tile   : enable + phase clear once, then start windows Ds = 256*m clk apart (m odd, Ds >= window
           + SPI readout). Start phases step by 256*m mod P and so visit every 256-clk tile of the
           period: n_win = multiple of P/256 windows give an exact full-period correlation.
  single : phase clear + start for every window (control 7): every window sees phase 0..255 only
           and the analog chain restarts each time. Wrong below 78 kHz; kept to show why.
  random : start offsets not controlled (asynchronous host): unbiased only on average.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import board as B
from . import chip
from .engine import Engine

N_WIN = chip.N_WIN


def tz(v: int) -> int:
    return (v & -v).bit_length() - 1 if v else 16


def choose_fword(f: float, fclk: float, tol: float = 0.02) -> int:
    """FWORD near f with as many trailing zero bits as possible within +-tol (fewer windows)."""
    f0 = f * 65536 / fclk
    lo, hi = max(1, math.floor(f0 * (1 - tol))), max(1, math.ceil(f0 * (1 + tol)))
    best = max(1, round(f0))
    for F in range(lo, hi + 1):
        if F > 0x8000:
            break
        if (tz(F), -abs(F - f0)) > (tz(best), -abs(best - f0)):
            best = F
    return best


def nco_period(F: int) -> int:
    return 65536 >> tz(F) if F else 1


def spi_readout_clk(cfg: dict) -> int:
    hc = cfg["host"]
    per = 16 * 2 * int(hc["sck_half_clk"]) + int(hc["spi_overhead_clk"])
    return 5 * per          # start write + 4 result reads (I lo/hi, Q lo/hi); ready via uo[4]


@dataclass
class Acq:
    X: complex                # mean I + jQ (counts)
    sem: float                # standard error of the mean of |X| (counts)
    I: np.ndarray
    Q: np.ndarray
    clocks: int               # record length in clk (= time on the real board)
    ok: bool                  # all analog headroom/slew checks passed
    fails: List[str]
    ones: float


class Host:
    def __init__(self, cfg: dict, strategy: str = "tile", seed: int = 1):
        self.cfg = cfg
        self.fclk = float(cfg["clock"]["f"])
        self.strategy = strategy
        self.seed = seed
        self._seed_ctr = 0
        self.gap = spi_readout_clk(cfg) + 4
        self.cal_cache: Dict[tuple, complex] = {}
        hc = cfg["host"]
        self.settle = int(float(hc["settle_us"]) * 1e-6 * self.fclk)
        self.e0 = 64

    def _seed(self):
        self._seed_ctr += 1
        return self.seed * 1000003 + self._seed_ctr

    # -------------------------------------------------------------- one record
    def schedule(self, F: int, n_win: int, rng: np.random.Generator):
        P = nco_period(F)
        m = math.ceil((N_WIN + self.gap) / N_WIN)
        if m % 2 == 0:
            m += 1
        ds = N_WIN * m
        s0 = self.e0 + self.settle
        s0 += (-(s0 - self.e0)) % N_WIN                 # first window on a tile boundary
        if self.strategy == "tile":
            starts = s0 + ds * np.arange(n_win)
            clears = [self.e0]
        elif self.strategy == "single":
            starts = s0 + ds * np.arange(n_win)
            clears = [self.e0] + list(starts)
        elif self.strategy == "random":
            gaps = N_WIN + self.gap + rng.integers(0, max(P, 2), n_win)
            starts = s0 + np.concatenate([[0], np.cumsum(gaps[:-1])])
            clears = [self.e0]
        else:
            raise ValueError(self.strategy)
        n_edges = int(starts[-1] + N_WIN + 8)
        return np.asarray(starts, np.int64), clears, n_edges

    def acquire(self, eng: Engine, st: B.State, F: int, n_win: int, noise=True) -> Acq:
        seed = self._seed()
        rng = np.random.default_rng(seed)
        starts, clears, n_edges = self.schedule(F, n_win, rng)
        ri, rq, _ = chip.nco_refs(n_edges, F, clears, self.e0)
        res = eng.acquire(st, ri, seed=seed, noise=noise, check_from=int(starts[0]))
        I, Q = chip.windows(res["ui3"], ri, rq, starts)
        X = complex(I.mean(), Q.mean())
        # windows differ by design within one tile set (each covers a different part of the NCO
        # period), so the standard error comes from the spread of complete tile-set averages
        nt = max(1, nco_period(F) // N_WIN) if self.strategy != "random" else 1
        z = (I + 1j * Q)
        ns = len(z) // nt
        zs = z[:ns * nt].reshape(ns, nt).mean(axis=1)
        sem = float(np.abs(zs - zs.mean()).std(ddof=1) / math.sqrt(ns)) if ns > 1 else float("nan")
        fails = [k for k, c in res["checks"].items() if not c["ok"]]
        return Acq(X, sem, I, Q, n_edges, res["ok"], fails, res["ones"])

    def n_windows(self, F: int, n_min: int) -> int:
        nt = max(1, nco_period(F) // N_WIN)
        return nt * max(1, math.ceil(n_min / nt))

    # -------------------------------------------------------------- settings
    def lpf_for(self, f: float) -> int:
        corners = B.lpf_corners(self.cfg)
        ratio = float(self.cfg["host"].get("lpf_ratio", 1.5))
        ok = [(fc, i) for i, fc in enumerate(corners) if fc >= ratio * f]
        return min(ok)[1] if ok else int(np.argmax(corners))

    def autorange(self, eng: Engine, f: float, F: int, lpf: int, n_quick=None):
        """Pick amplitude / TIA range / PGA gains from quick measurements (counts only).

        A saturated modulator is not visible in phase-tiled counts (they average to ~0), so the
        host climbs a gain ladder from the least sensitive setting and stops at the first one
        whose current-channel counts reach LO; one ladder step is <= 10x, so the chosen setting
        stays below ~10*LO counts (LO = 10 -> <= ~0.5 V at the modulator input)."""
        lo_c = float(self.cfg["host"].get("autorange_lo_counts", 10.0))
        n_quick = n_quick or self.n_windows(F, 4)
        nr = len(self.cfg["tia"]["rf"])
        ladder = [("lo", 0)] + [("hi", k) for k in range(nr)]
        log = []
        choice, pga_i = ladder[-1], 1
        for amp, k in ladder:
            st = B.State(pos="dut", rng=k, amp=amp, lpf=lpf, mux="i", pga=1)
            a = self.acquire(eng, st, F, n_quick)
            log.append((amp, k, round(abs(a.X), 1)))
            if abs(a.X) >= lo_c:
                choice = (amp, k)
                break
        else:
            pga_i = 10
        amp, k = choice
        stv = B.State(pos="dut", rng=k, amp=amp, lpf=lpf, mux="v", pga=1)
        av = self.acquire(eng, stv, F, n_quick)
        pga_v = 10 if abs(av.X) < lo_c else 1
        log.append(("v", round(abs(av.X), 1)))
        return dict(rng=k, amp=amp, pga_i=pga_i, pga_v=pga_v, log=log)

    # -------------------------------------------------------------- impedance
    def channel_pair(self, eng: Engine, pos: str, s: dict, lpf: int, F: int, n_win: int,
                     harmonics=(), noise=True):
        """X_V and X_I (harmonic-corrected if requested) at one relay position."""
        out = {}
        acqs = []
        target = float(self.cfg["host"].get("target_unc", 0.0))
        max_win = int(self.cfg["host"].get("max_windows", n_win))
        for ch, pga in (("v", s["pga_v"]), ("i", s["pga_i"])):
            st = B.State(pos=pos, rng=s["rng"], amp=s["amp"], lpf=lpf, mux=ch, pga=pga)
            a1 = self.acquire(eng, st, F, n_win, noise)
            acqs.append(a1)
            recs = [a1]

            def combine(recs):
                n = np.array([len(r.I) for r in recs], float)
                Xr = np.array([r.X for r in recs])
                Xm = complex((Xr * n).sum() / n.sum())
                se = np.array([r.sem for r in recs])
                if np.all(np.isfinite(se)):
                    sem = float(np.sqrt(((se * n) ** 2).sum()) / n.sum())
                elif len(recs) >= 2:      # one tile set per record: spread of record means
                    sem = float(np.abs(Xr - Xr.mean()).std(ddof=1) / math.sqrt(len(recs)))
                else:
                    sem = float("nan")
                return Xm, int(n.sum()), sem

            X, n_tot, sem = combine(recs)
            # adaptive averaging: more windows until the relative standard error meets target
            while target > 0 and n_tot < max_win:
                rel = sem / max(abs(X), 1e-9)
                if math.isfinite(rel) and rel <= target:
                    break
                want = n_tot * ((rel / target) ** 2 - 1) if math.isfinite(rel) else n_tot
                n_more = self.n_windows(F, int(min(max_win - n_tot, max(want, n_win))))
                if n_more <= 0:
                    break
                a2 = self.acquire(eng, st, F, n_more, noise)
                acqs.append(a2)
                recs.append(a2)
                X, n_tot, sem = combine(recs)
            var = (sem / max(abs(X), 1e-9)) ** 2
            for k in harmonics:
                Fk = k * F
                if Fk >= 0x8000:
                    continue
                ak = self.acquire(eng, st, Fk, self.n_windows(Fk, max(4, n_win // 4)), noise)
                acqs.append(ak)
                Xk = ak.X if k % 4 == 1 else np.conj(ak.X)
                X = X - Xk / k ** 2
            out[ch] = (X, var)
        clocks = sum(a.clocks for a in acqs)
        fails = sorted({f for a in acqs for f in a.fails})
        return out, clocks, fails, acqs

    def measure(self, eng: Engine, f: float, n_min: int = 64, harmonics=None, cal=True,
                settings: Optional[dict] = None, noise=True, open_short=None) -> dict:
        if harmonics is None:
            harmonics = tuple(int(k) for k in self.cfg["host"].get("harmonics", ()))
        F = choose_fword(f, self.fclk)
        fa = F * self.fclk / 65536
        lpf = self.lpf_for(fa)
        s = settings or self.autorange(eng, fa, F, lpf)
        n_win = self.n_windows(F, n_min)
        dut, clocks, fails, acqs = self.channel_pair(eng, "dut", s, lpf, F, n_win, harmonics, noise)
        (XV, vV), (XI, vI) = dut["v"], dut["i"]
        ratio = XV / XI
        var = vV + vI
        K = None
        if cal:
            key = (s["rng"], s["amp"], s["pga_v"], s["pga_i"], lpf, F, tuple(harmonics))
            if key not in self.cal_cache:
                c, cc, cf, _ = self.channel_pair(eng, f"cal{s['rng']}", s, lpf, F, n_win, harmonics, noise)
                Rc = B.cal_r(self.cfg, s["rng"])
                self.cal_cache[key] = (Rc * c["i"][0] / c["v"][0], c["v"][1] + c["i"][1], cc, cf)
            K, vK, cc, cf = self.cal_cache[key]
            var += vK
            clocks += cc
            fails = sorted(set(fails) | set(cf))
            Z = K * ratio
        else:
            # uncalibrated: nominal -Rf and gains only
            Rf = float(self.cfg["tia"]["rf"][s["rng"]])
            Z = -ratio * Rf * s["pga_i"] / s["pga_v"]
        if open_short:
            Zo, Zs = open_short
            Z = (Z - Zs) / (1 - (Z - Zs) / Zo)
        return dict(f=fa, fword=F, Z=complex(Z), rel_unc=float(math.sqrt(var)), settings=s, lpf=lpf,
                    n_win=n_win, clocks=int(clocks), time_s=clocks / self.fclk, fails=fails,
                    XV=complex(XV), XI=complex(XI))


def overloaded(a: Acq) -> bool:
    """What the host can see of modulator overload: windows pinned at +-256."""
    return bool(np.mean(np.maximum(np.abs(a.I), np.abs(a.Q)) >= 250) > 0.25)


def errors(Z: complex, Zt: complex) -> Tuple[float, float]:
    """(|Z| error %, phase error deg)."""
    return (abs(Z) / abs(Zt) - 1) * 100, math.degrees(np.angle(Z / Zt))
