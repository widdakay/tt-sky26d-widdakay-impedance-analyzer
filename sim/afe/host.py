"""Host (MCU) measurement algorithms on top of the chip + board.

The host can only see what a real MCU sees: the chip's I/Q integration results (and the uo[4]
ready pin). It controls relays/mux/range/PGA, FWORD, WIN_SHIFT, CFG and when control writes land.

Chip v2 (ID 0xA2) integrates 256 * 2^win_shift samples (win_shift 0..8, up to 65,536 clk =
3.28 ms at 20 MHz) into 21-bit accumulators, read back with one 7-byte burst. The NCO period is
P = 65536 / 2^tz(F) clk (tz = trailing zero bits of FWORD), so win_shift = log2(P/256) makes one
integration span whole NCO periods for any FWORD. Strategies:
  full   : (default) win_shift chosen so each integration spans whole NCO periods; the start of
           each integration is not synchronised to the chip (async host, random extra latency up
           to host.async_jitter_clk). Each integration is a complete estimate on its own.
  tile   : v1 method, win_shift 0. Enable + phase clear once, then start windows Ds = 256*m clk
           apart (m odd, Ds >= window + SPI readout). Start phases step by 256*m mod P and visit
           every 256-clk tile of the period: needs SPI locked to the chip clock (ASSUMPTION).
  single : win_shift 0, phase clear + start for every window (control 7): every window sees phase
           0..255 only and the analog chain restarts each time. Wrong below 78 kHz; kept to show why.
  random : win_shift 0, start offsets not controlled: unbiased only on average.

CFG (sim/boards/ref.yaml `chip:`): sine_corr selects the 5-bit sine correlation weights; dac_en
the delta-sigma sine excitation (0, 1 or auto = on while clk/f >= host.dac_osr_min); adc_neg the ui[3]
capture edge (timing.py). The 3f/5f harmonic correction is only applied with a square drive and
rectangular weights, the one combination it is derived for.

Results are normalised to rectangular-equivalent counts per 256 samples: raw / (2^win_shift * w),
w = 1 (rectangular) or 9.875 (mean sine weight), so thresholds in counts mean the same in any mode.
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
    """FWORD near f with as many trailing zero bits as possible within +-tol (shorter period)."""
    f0 = f * 65536 / fclk
    lo, hi = max(1, math.floor(f0 * (1 - tol))), max(1, math.ceil(f0 * (1 + tol)))
    best = max(1, round(f0))
    for F in range(lo, hi + 1):
        if F > 0x8000:
            break
        if abs(F - f0) > tol * f0:           # the integer range can overshoot at tiny FWORD
            continue
        if (tz(F), -abs(F - f0)) > (tz(best), -abs(best - f0)):
            best = F
    return best


def nco_period(F: int) -> int:
    return 65536 >> tz(F) if F else 1


def ws_full(F: int) -> int:
    """Smallest win_shift whose integration spans whole NCO periods."""
    return max(0, min(chip.WS_MAX, (nco_period(F) // N_WIN).bit_length() - 1))


def sem_complex(z) -> float:
    """Standard error of the mean of complex samples: sqrt(sum |z - mean|^2 / (n - 1) / n)."""
    z = np.asarray(z, complex)
    n = len(z)
    if n < 2:
        return float("nan")
    return float(math.sqrt((np.abs(z - z.mean()) ** 2).sum() / (n - 1) / n))


def spi_readout_clk(cfg: dict) -> int:
    """Dead time per integration: 7-byte burst read of the results + 2-byte start write."""
    hc = cfg["host"]
    bit = 2 * int(hc["sck_half_clk"])
    ovh = int(hc["spi_overhead_clk"])
    return (7 * 8 * bit + ovh) + (2 * 8 * bit + ovh)


@dataclass
class Acq:
    X: complex                # mean I + jQ (normalised counts per 256 samples)
    sem: float                # standard error of the mean of |X| (counts)
    I: np.ndarray             # normalised, one entry per integration
    Q: np.ndarray
    clocks: int               # record length in clk (= time on the real board)
    ok: bool                  # all analog headroom/slew checks passed
    fails: List[str]
    ones: float
    n_win: int = 0            # record length in 256-sample windows
    ws: int = 0               # win_shift used


class Host:
    def __init__(self, cfg: dict, strategy: str = "full", seed: int = 1):
        self.cfg = cfg
        self.fclk = float(cfg["clock"]["f"])
        self.strategy = strategy
        self.seed = seed
        self._seed_ctr = 0
        self.gap = spi_readout_clk(cfg) + 4
        self.cal_cache: Dict[tuple, complex] = {}
        hc = cfg["host"]
        cc = cfg.get("chip", {})
        self.settle = int(float(hc["settle_us"]) * 1e-6 * self.fclk)
        self.e0 = 64
        self.sine_corr = int(cc.get("sine_corr", 0))
        self.dac_cfg = cc.get("dac_en", 0)
        self.ws_cfg = cc.get("win_shift", "auto")
        self.min_int = int(hc.get("min_integrations", 2))
        self.jitter = int(hc.get("async_jitter_clk", 64))

    def _seed(self):
        self._seed_ctr += 1
        return self.seed * 1000003 + self._seed_ctr

    # -------------------------------------------------------------- chip configuration
    def dac_en(self, F: int) -> int:
        if str(self.dac_cfg) == "auto":
            return int(F > 0 and 65536 / F >= float(self.cfg["host"].get("dac_osr_min", 64)))
        return int(self.dac_cfg)

    def win_shift(self, F: int) -> int:
        if self.strategy != "full":
            return 0
        if str(self.ws_cfg) == "auto":       # whole periods, and long enough to hide SPI dead time
            return max(ws_full(F), min(chip.WS_MAX, int(self.cfg["host"].get("win_shift_min", 0))))
        return min(int(self.ws_cfg), chip.WS_MAX)

    def chip_cfg(self, F: int) -> dict:
        return dict(fword=F, win_shift=self.win_shift(F), dac_en=self.dac_en(F), sine_corr=self.sine_corr)

    # -------------------------------------------------------------- one record
    def settle_clk(self, st: Optional[B.State]) -> int:
        """Wait after enabling: host.settle_us, and at least host.settle_tau time constants of
        the selected excitation filter (the record starts from the excitation switched off)."""
        n = self.settle
        if st is not None:
            fc = B.lpf_corners(self.cfg, st.amp)[st.lpf]
            if math.isfinite(fc) and fc > 0:
                n = max(n, int(float(self.cfg["host"].get("settle_tau", 10)) / (2 * math.pi * fc) * self.fclk))
        return n

    def schedule(self, F: int, n_win: int, rng: np.random.Generator, st: Optional[B.State] = None):
        P = nco_period(F)
        ws = self.win_shift(F)
        n_s = chip.n_samples(ws)
        s0 = self.e0 + self.settle_clk(st)
        if self.strategy == "full":
            n_int = max(1, n_win >> ws)
            gaps = n_s + self.gap + rng.integers(0, self.jitter + 1, n_int)
            starts = s0 + np.concatenate([[0], np.cumsum(gaps[:-1])])
            clears = [self.e0]
        else:
            m = math.ceil((N_WIN + self.gap) / N_WIN)
            if m % 2 == 0:
                m += 1
            ds = N_WIN * m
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
        n_edges = int(starts[-1] + n_s + 8)
        return np.asarray(starts, np.int64), clears, n_edges, ws

    def acquire(self, eng: Engine, st: B.State, F: int, n_win: int, noise=True) -> Acq:
        seed = self._seed()
        rng = np.random.default_rng(seed)
        starts, clears, n_edges, ws = self.schedule(F, n_win, rng, st)
        dac = self.dac_en(F)
        phase, en = chip.nco(n_edges, F, clears, self.e0)
        exc = chip.excitation(phase, en, dac)
        res = eng.acquire(st, exc, seed=seed, noise=noise, check_from=int(starts[0]))
        Ir, Qr = chip.integrate(res["ui3"], phase, starts, ws, self.sine_corr)
        norm = (1 << ws) * chip.weight_gain(self.sine_corr)
        I, Q = Ir / norm, Qr / norm
        X = complex(I.mean(), Q.mean())
        # 256-sample windows differ by design within one tile set (each covers a different part of
        # the NCO period), so the standard error comes from the spread of complete tile-set
        # averages; a full-period integration is a complete estimate by itself
        if self.strategy in ("tile", "single"):
            nt = max(1, nco_period(F) // N_WIN)
        else:
            nt = 1
        z = (I + 1j * Q)
        ns = len(z) // nt
        zs = z[:ns * nt].reshape(ns, nt).mean(axis=1)
        sem = sem_complex(zs)
        fails = [k for k, c in res["checks"].items() if not c["ok"]]
        return Acq(X, sem, I, Q, n_edges, res["ok"], fails, res["ones"], len(I) << ws, ws)

    def n_windows(self, F: int, n_min: int) -> int:
        """Record length in 256-sample windows: whole integrations (full) or tile sets."""
        if self.strategy == "full":
            unit = 1 << self.win_shift(F)
            return unit * max(self.min_int, math.ceil(n_min / unit))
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
        has_lo = "lo" in self.cfg["excitation"]["div"]
        ladder = ([("lo", 0)] if has_lo else []) + [("hi", k) for k in range(nr)]
        pga_hi = 10 if self.cfg["host"].get("pga", True) else 1
        log = []
        clocks = 0
        choice, pga_i = ladder[-1], 1
        for amp, k in ladder:
            st = B.State(pos="dut", rng=k, amp=amp, lpf=lpf, mux="i", pga=1)
            a = self.acquire(eng, st, F, n_quick)
            clocks += a.clocks
            log.append((amp, k, round(abs(a.X), 1)))
            if abs(a.X) >= lo_c:
                choice = (amp, k)
                break
        else:
            pga_i = pga_hi
        amp, k = choice
        stv = B.State(pos="dut", rng=k, amp=amp, lpf=lpf, mux="v", pga=1)
        av = self.acquire(eng, stv, F, n_quick)
        clocks += av.clocks
        pga_v = pga_hi if abs(av.X) < lo_c else 1
        log.append(("v", round(abs(av.X), 1)))
        return dict(rng=k, amp=amp, pga_i=pga_i, pga_v=pga_v, log=log, clocks=clocks)

    # -------------------------------------------------------------- impedance
    def channel_pair(self, eng: Engine, pos: str, s: dict, lpf: int, F: int, n_win: int,
                     harmonics=(), noise=True):
        """X_V and X_I (harmonic-corrected if requested) at one relay position.

        host.mid_subtract: also measure the mux 'mid' channel (VMID into the PGA) and subtract it
        from both. The modulator DAC is ground-referenced, so VMID ripple from the excitation
        divider's load current enters every channel 1:1 at the modulator input; the mid channel
        measures exactly that term (10 ohm at 1.2 kHz: +13 % without it)."""
        out = {}
        acqs = []
        target = float(self.cfg["host"].get("target_unc", 0.0))
        max_win = int(self.cfg["host"].get("max_windows", n_win))
        n_used = {}
        for ch, pga in (("v", s["pga_v"]), ("i", s["pga_i"])):
            st = B.State(pos=pos, rng=s["rng"], amp=s["amp"], lpf=lpf, mux=ch, pga=pga)
            a1 = self.acquire(eng, st, F, n_win, noise)
            acqs.append(a1)
            recs = [a1]

            def combine(recs):
                n = np.array([r.n_win for r in recs], float)
                Xr = np.array([r.X for r in recs])
                Xm = complex((Xr * n).sum() / n.sum())
                se = np.array([r.sem for r in recs])
                if np.all(np.isfinite(se)):
                    sem = float(np.sqrt(((se * n) ** 2).sum()) / n.sum())
                elif len(recs) >= 2:      # one tile set per record: spread of record means
                    sem = sem_complex(Xr)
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
            n_used[ch] = n_tot
            out[ch] = (X, sem)
        if self.cfg["host"].get("mid_subtract", False):
            # as long as the longer channel record, so its noise adds at most as much again
            n_mid = self.n_windows(F, max(n_used.values()))
            am = self.acquire(eng, B.State(pos=pos, rng=s["rng"], amp=s["amp"], lpf=lpf, mux="mid", pga=1),
                              F, n_mid, noise)
            acqs.append(am)
            Xmid, smid = am.X, (am.sem if math.isfinite(am.sem) else 0.0)
        else:
            Xmid, smid = 0j, 0.0
        for ch, pga in (("v", s["pga_v"]), ("i", s["pga_i"])):
            st = B.State(pos=pos, rng=s["rng"], amp=s["amp"], lpf=lpf, mux=ch, pga=pga)
            X, sem = out[ch]
            X = X - Xmid
            var = (sem ** 2 + smid ** 2) / max(abs(X), 1e-9) ** 2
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

    def cal_settings(self, s: dict, XV: complex, XI: complex):
        """Settings for the on-board standard of range s['rng']. The gains stay as for the DUT so
        they cancel in K = Rc * X_I / X_V, but a DUT much larger than the standard was ranged with
        PGA gain 10, which can drive the standard's I channel into modulator overload (a 1-bit
        modulator in overload averages towards 0 rather than pinning, so the host cannot see it).
        Predict the standard's counts from the DUT's: same drive, so X_Ic ~ X_I * |Z_dut| / Rc and
        X_Vc ~ X_V * Rc / |Z_dut| (capped at X_V * 10 for a DUT much smaller than Rc). If either
        exceeds host.cal_fs_counts, measure the standard at the low amplitude (cancels in K)."""
        fs = float(self.cfg["host"].get("cal_fs_counts", 150.0))
        if "lo" not in self.cfg["excitation"]["div"] or s["amp"] == "lo":
            return s
        Rf = float(self.cfg["tia"]["rf"][s["rng"]])
        Rc = B.cal_r(self.cfg, s["rng"])
        z_est = abs(XV / XI) * Rf * s["pga_i"] / s["pga_v"] if abs(XI) > 0 else math.inf
        xi_c = abs(XI) * z_est / Rc
        xv_c = abs(XV) * min(Rc / max(z_est, 1e-12), 10.0)
        if max(xi_c, xv_c) > fs:
            return dict(s, amp="lo")
        return s

    def measure(self, eng: Engine, f: float, n_min: int = 64, harmonics=None, cal=True,
                settings: Optional[dict] = None, noise=True, open_short=None) -> dict:
        if harmonics is None:
            harmonics = tuple(int(k) for k in self.cfg["host"].get("harmonics", ()))
        F = choose_fword(f, self.fclk)
        ccfg = self.chip_cfg(F)
        if ccfg["dac_en"] or ccfg["sine_corr"]:
            harmonics = ()           # correction derived for square drive x rectangular weights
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
            s_cal = self.cal_settings(s, XV, XI)
            key = (s["rng"], s_cal["amp"], s["pga_v"], s["pga_i"], lpf, F, tuple(harmonics),
                   self.strategy, tuple(sorted(ccfg.items())))
            if key not in self.cal_cache:
                c, cc, cf, _ = self.channel_pair(eng, f"cal{s['rng']}", s_cal, lpf, F, n_win, harmonics, noise)
                Rc = B.cal_r(self.cfg, s["rng"])
                if self.cfg["host"].get("cal_model_cpar", False):
                    # the standard as the host knows it: R in parallel with its pad capacitance
                    Rc = Rc / (1 + 2j * math.pi * fa * Rc * float(self.cfg["positions"]["cal_c_par"]))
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
                    n_win=n_win, chip=ccfg, harmonics=list(harmonics), clocks=int(clocks), time_s=clocks / self.fclk,
                    autorange_s=float(s.get("clocks", 0)) / self.fclk, fails=fails,
                    XV=complex(XV), XI=complex(XI))


def overloaded(a: Acq) -> bool:
    """What the host can see of modulator overload: integrations pinned near full scale (the v2
    chip has no overload flag; see docs/todo.md item 5)."""
    return bool(np.mean(np.maximum(np.abs(a.I), np.abs(a.Q)) >= 250) > 0.25)


def errors(Z: complex, Zt: complex) -> Tuple[float, float]:
    """(|Z| error %, phase error deg)."""
    return (abs(Z) / abs(Zt) - 1) * 100, math.degrees(np.angle(Z / Zt))
