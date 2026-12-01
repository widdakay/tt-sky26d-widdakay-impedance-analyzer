"""Studies: each returns plain data (dicts/lists) that report.py renders and cli.py saves as JSON.

Cells of the maps and Monte Carlo runs are independent and run in a process pool.
"""
from __future__ import annotations

import copy
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Dict, List, Optional, Sequence

import numpy as np

from . import board as B
from . import dut as D
from . import host as H
from . import timing as T
from .engine import Engine

WORKERS = int(os.environ.get("AFE_WORKERS", os.cpu_count() or 4))


def _pool(fn, jobs):
    if WORKERS <= 1 or len(jobs) <= 1:
        return [fn(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=min(WORKERS, len(jobs))) as ex:
        return list(ex.map(fn, jobs))


def point(cfg, dut: D.DUT, fixture: D.Fixture, f: float, n_min=64, strategy="full", seed=1,
          harmonics=None, open_short=False, settings=None) -> dict:
    """Full host measurement of one DUT at one frequency, with truth and diagnostics."""
    t0 = time.time()
    eng = Engine(cfg, dut, fixture)
    host = H.Host(cfg, strategy=strategy, seed=seed)
    osc = None
    if open_short:
        # as an LCR meter: range the DUT first, then measure open and short on that same range
        if settings is None:
            settings = host.autorange(eng, host_f(host, f), H.choose_fword(f, host.fclk),
                                      host.lpf_for(host_f(host, f)))
        osc = open_short_comp(cfg, fixture, f, n_min, seed, harmonics,
                              settings if cfg["host"].get("os_same_range", True) else None)
    m = host.measure(eng, f, n_min=n_min, harmonics=harmonics, open_short=osc, settings=settings)
    zt = complex(dut.z(m["f"])[0])
    em, ep = H.errors(m["Z"], zt)
    s = m["settings"]
    return dict(dut=dut.name, f=m["f"], fword=m["fword"], Z=[m["Z"].real, m["Z"].imag],
                Zt=[zt.real, zt.imag], err_mag=em, err_ph=ep, rel_unc=m["rel_unc"],
                rng=s["rng"], amp=s["amp"], pga_v=s["pga_v"], pga_i=s["pga_i"], lpf=m["lpf"],
                n_win=m["n_win"], ws=m["chip"]["win_shift"], mode=mode_str(m["chip"]),
                time_s=m["time_s"], autorange_s=m["autorange_s"], fails=m["fails"], wall=time.time() - t0,
                fit_err=float(np.abs(dut.fit_error([m["f"]])[0])) if any(
                    e[0].upper() in ("CPE", "COLE") for e in dut.elements) else 0.0)


def mode_str(c: dict) -> str:
    return (f"ws{c['win_shift']} {'sinW' if c['sine_corr'] else 'rectW'}"
            f" {'dac' if c['dac_en'] else 'sq'}")


def host_f(host, f):
    return H.choose_fword(f, host.fclk) * host.fclk / 65536


def open_short_comp(cfg, fixture, f, n_min, seed, harmonics, settings=None):
    """Measure the fixture open and short (as an LCR meter's open/short correction). With
    `settings` (the DUT's range, amplitude and gains) the open is measured on the DUT's range;
    the short always autoranges (on a high range it would be all noise)."""
    res = []
    for pos in ("open", "short"):
        eng = Engine(cfg, None, fixture)
        host = H.Host(cfg, seed=seed + 17)
        # measure() always uses position 'dut'; map it to the fixture state via a wrapper engine
        eng2 = _PosEngine(eng, pos)
        m = host.measure(eng2, f, n_min=n_min, harmonics=harmonics,
                         settings=settings if pos == "open" else None)
        res.append(m["Z"])
    return tuple(res)


class _PosEngine:
    """Engine proxy that replaces relay position 'dut' with 'open' or 'short'."""

    def __init__(self, eng, pos):
        self.eng, self.pos = eng, pos

    def acquire(self, st, *a, **k):
        if st.pos == "dut":
            st = st.with_(pos=self.pos)
        return self.eng.acquire(st, *a, **k)

    def __getattr__(self, k):
        return getattr(self.eng, k)


def _point_job(a):
    cfg, dspec, fx, f, kw = a
    try:
        return point(cfg, D.load(dspec), D.fixture_from(fx), f, **kw)
    except Exception as e:  # report, never hide
        return dict(dut=str(dspec), f=f, error=repr(e))


def sweep(cfg, dspec: dict, fixture: dict, freqs: Sequence[float], **kw) -> List[dict]:
    return _pool(_point_job, [(cfg, dspec, fixture, f, kw) for f in freqs])


def feasibility_map(cfg, zs: Sequence[float], freqs: Sequence[float], fixture: dict,
                    kind: str = "r", **kw) -> List[dict]:
    """|Z| x f grid. kind r: resistors |Z|; c: capacitors with |Z| at each f; rc: R || C with
    45 deg phase at f (R = sqrt2 |Z|)."""
    jobs = []
    for z in zs:
        for f in freqs:
            fa = H.choose_fword(f, float(cfg["clock"]["f"])) * float(cfg["clock"]["f"]) / 65536
            if kind == "r":
                d = dict(kind="r", r=z)
            elif kind == "c":
                d = dict(kind="c", c=1 / (2 * math.pi * fa * z))
            else:
                d = dict(kind="rc_par", r=z * math.sqrt(2), c=1 / (2 * math.pi * fa * z * math.sqrt(2)))
            jobs.append((cfg, d, fixture, f, kw))
    out = _pool(_point_job, jobs)
    i = 0
    for z in zs:
        for f in freqs:
            out[i]["zcell"], out[i]["fcell"], out[i]["kind"] = z, f, kind
            i += 1
    return out


# ------------------------------------------------------------------ Monte Carlo
TOL = {  # relative 1-sigma spreads (uniform for resistors' tolerance band), ASSUMPTION-level
    "res_rel": 0.001 / math.sqrt(3),      # 0.1 % resistors (uniform +-0.1 %)
    "cap_rel": 0.05 / math.sqrt(3),       # 5 % C0G caps
    "gbw_rel": 0.2,
    "ron_rel": 0.3,
    "delay_abs": 1.5e-9,
    "offset_abs": 1e-3,
}


def perturb(cfg: dict, rng: np.random.Generator) -> dict:
    c = copy.deepcopy(cfg)

    def rel(v, s):
        return float(v) * (1 + s * rng.standard_normal())

    for name, op in c["parts"]["opamp"].items():
        op["gbw"] = rel(op["gbw"], TOL["gbw_rel"])
        op["vos"] = 0.5e-3 * rng.standard_normal()
    for sw in c["parts"]["switch"].values():
        sw["ron"] = abs(rel(sw["ron"], TOL["ron_rel"]))
    for k in ("rf",):
        c["tia"][k] = [rel(v, TOL["res_rel"]) for v in c["tia"][k]]
    c["tia"]["cf"] = [rel(v, TOL["cap_rel"]) for v in c["tia"]["cf"]]
    c["positions"]["cal_r"] = list(c["positions"]["cal_r"])   # standards keep their nominal value:
    # the host uses the nominal; give them their tolerance as a true-value error
    c["_cal_true"] = [rel(v, TOL["res_rel"]) for v in c["positions"]["cal_r"]]
    c["excitation"]["lpf_c"] = [rel(v, TOL["cap_rel"]) for v in c["excitation"]["lpf_c"]]
    for k in ("r_in", "r_fb", "c1"):
        c["modulator"][k] = rel(c["modulator"][k], TOL["res_rel"] if k[0] == "r" else TOL["cap_rel"])
    for k in ("d_uo", "d_uo5", "d_ui"):
        c["timing"][k] = max(0.5e-9, float(c["timing"][k]) + TOL["delay_abs"] * rng.standard_normal())
    c["parts"]["comparator"]["offset"] = TOL["offset_abs"] * rng.standard_normal()
    c["vsense"]["r"] = rel(c["vsense"]["r"], TOL["res_rel"])
    return c


def _mc_job(a):
    cfg, dspec, fx, f, seed, kw = a
    rng = np.random.default_rng(seed)
    c = perturb(cfg, rng)
    # the board's real standards differ from nominal; the host still assumes nominal values
    cal_true = c.pop("_cal_true")
    c["positions"]["cal_r"] = cal_true
    host_cfg = copy.deepcopy(c)
    host_cfg["positions"]["cal_r"] = list(cfg["positions"]["cal_r"])
    try:
        eng = Engine(c, D.load(dspec), D.fixture_from(fx))
        host = H.Host(host_cfg, seed=seed)
        m = host.measure(eng, f, **kw)
        zt = complex(D.load(dspec).z(m["f"])[0])
        em, ep = H.errors(m["Z"], zt)
        tm = T.analyze(c)
        return dict(seed=seed, err_mag=em, err_ph=ep, rel_unc=m["rel_unc"], fails=m["fails"],
                    setup=tm.setup_margin, hold=tm.hold_margin)
    except Exception as e:
        return dict(seed=seed, error=repr(e))


def monte_carlo(cfg, dspec, fixture, f, n=24, seed0=100, **kw) -> List[dict]:
    return _pool(_mc_job, [(cfg, dspec, fixture, f, seed0 + i, kw) for i in range(n)])


# ------------------------------------------------------------------ noise / averaging
def averaging(cfg, dspec, fixture, f, n_list=(8, 16, 32, 64, 128, 256), reps=6, **kw) -> List[dict]:
    jobs = []
    for n in n_list:
        for r in range(reps):
            jobs.append((cfg, dspec, fixture, f, dict(kw, n_min=n, seed=500 + r * 7 + n)))
    res = _pool(_point_job, jobs)
    out = []
    for n in n_list:
        sel = res[n_list.index(n) * reps:(n_list.index(n) + 1) * reps]
        em = np.array([x["err_mag"] for x in sel if "error" not in x])
        ep = np.array([x["err_ph"] for x in sel if "error" not in x])
        out.append(dict(n_min=n, n_win=sel[0].get("n_win"), time_s=float(np.mean([x["time_s"] for x in sel])),
                        std_mag=float(em.std(ddof=1)), mean_mag=float(em.mean()),
                        std_ph=float(ep.std(ddof=1)), mean_ph=float(ep.mean()),
                        unc=float(np.nanmean([x["rel_unc"] for x in sel])) * 100))
    return out


def noise_budget(cfg, dspec, fixture, st: B.State) -> dict:
    """Comparator-node noise PSD (aliased) and per-source rms contributions (top 12)."""
    from . import noise as NZ
    from .circuit import Modal
    eng = Engine(cfg, D.load(dspec), D.fixture_from(fixture))
    p = eng.prepare(st)
    modal = Modal(p.ss, eng.h, None, check=False)
    nm = p.ckt.meta.get("noise", {})
    contrib = []
    fs = eng.fs
    for k, fun in nm.items():
        fg, S = NZ.aliased(lambda f, k=k: NZ.modal_psd(modal, p.cv, p.cdu, {k: fun}, f), fs, 10.0, npts=300)
        contrib.append((k, NZ.rms(fg, S, 10.0, fs / 2)))
    contrib.sort(key=lambda x: -x[1])
    return dict(fg=p.noise_fg.tolist(), S=p.noise_S.tolist(), top=contrib[:12],
                total=NZ.rms(p.noise_fg, p.noise_S, 10.0, fs / 2))


# ------------------------------------------------------------------ variants
def compare_variants(cfg, variants: Dict[str, dict], dspec, fixture, freqs, **kw) -> Dict[str, List[dict]]:
    jobs, keys = [], []
    for name, ov in variants.items():
        c = B.merge(cfg, ov.get("cfg", {}))
        kk = dict(kw, **ov.get("kw", {}))
        for f in freqs:
            jobs.append((c, dspec, fixture, f, kk))
            keys.append(name)
    res = _pool(_point_job, jobs)
    out: Dict[str, List[dict]] = {k: [] for k in variants}
    for k, r in zip(keys, res):
        out[k].append(r)
    return out


def timing_sweep(cfg, key="d_uo5", values=None) -> List[dict]:
    values = values if values is not None else np.arange(0, 41e-9, 2e-9)
    out = []
    for v in values:
        c = copy.deepcopy(cfg)
        c["timing"][key] = float(v)
        tm = T.analyze(c)
        out.append(dict(value=float(v), **tm.as_dict()))
    return out


def timing_edges(cfg, key="d_uo5", values=None) -> List[dict]:
    """Setup/hold margins with each ui[3] capture edge (CFG.adc_neg 0 / 1) vs a delay."""
    values = values if values is not None else np.arange(0, 41e-9, 2e-9)
    out = []
    for v in values:
        row = dict(value=float(v))
        for neg in (0, 1):
            c = copy.deepcopy(cfg)
            c["timing"][key] = float(v)
            c.setdefault("chip", {})["adc_neg"] = neg
            tm = T.analyze(c)
            row[f"setup{neg}"], row[f"hold{neg}"], row[f"lat{neg}"] = tm.setup_margin, tm.hold_margin, tm.latency
        out.append(row)
    return out
