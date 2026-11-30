"""Board-level simulator CLI.  Run from the repo root (in the EDA container: tools/eda.sh ...).

  python3 -m sim.cli sweep   --dut sim/duts/randles.yaml [--fmin 300 --fmax 1e6 --n 13]
  python3 -m sim.cli map     [--kind r|c|rc] [--quick]
  python3 -m sim.cli mc      --dut sim/duts/r1k.yaml --f 10e3 [--n 24]
  python3 -m sim.cli average --dut sim/duts/r1k.yaml --f 10e3
  python3 -m sim.cli noise   --dut sim/duts/r1k.yaml [--rng 2 --mux i]
  python3 -m sim.cli timing
  python3 -m sim.cli compare --what modulator|strategy|filter|chipmode --dut ...
  python3 -m sim.cli report  [--quick]          # everything -> build/sim/report.html
Common: --board sim/boards/ref.yaml  --override extra.yaml  --out build/sim  --nmin 64
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time

import numpy as np
import yaml

from sim.afe import board as B
from sim.afe import dut as D
from sim.afe import report as R
from sim.afe import studies as S
from sim.afe import timing as T


def load(args):
    ov = None
    if args.override:
        with open(args.override) as fh:
            ov = yaml.safe_load(fh)
    return B.load_cfg(args.board, ov)


def dspec(path):
    with open(path) as fh:
        return yaml.safe_load(fh)


def fixture(args):
    if getattr(args, "fixture", None):
        with open(args.fixture) as fh:
            return yaml.safe_load(fh)
    return {}


def logf(a, b, n):
    return list(np.logspace(math.log10(a), math.log10(b), n))


def pr_points(rr):
    for r in rr:
        if "error" in r:
            print(f"  {r.get('dut')} f={r['f']:.0f}: ERROR {r['error']}")
            continue
        print(f"  {r['dut']:<22} f={r['f']:>10.1f}  |Z| err {r['err_mag']:+7.3f}%  ph err {r['err_ph']:+7.3f} deg"
              f"  unc {100 * r['rel_unc']:.3f}%  rng{r['rng']} {r['amp']} pga {r['pga_v']}/{r['pga_i']}"
              f"  lpf{r['lpf']} {r.get('mode', '')}  t={r['time_s'] * 1e3:.1f}+{r.get('autorange_s', 0) * 1e3:.0f} ms  {'LIMIT:' + ','.join(r['fails']) if r['fails'] else ''}")


# ------------------------------------------------------------------ commands
def cmd_sweep(args):
    cfg = load(args)
    d = dspec(args.dut)
    freqs = logf(args.fmin, args.fmax, args.n)
    rr = S.sweep(cfg, d, fixture(args), freqs, n_min=args.nmin, strategy=args.strategy,
                 open_short=args.open_short)
    pr_points(rr)
    name = os.path.splitext(os.path.basename(args.dut))[0]
    R.dump(f"{args.out}/sweep_{name}.json", rr)
    R.save(f"{args.out}/sweep_{name}.html", R.page(f"Sweep: {D.load(d).name}", [
        ("Result", R.img(R.fig_sweep(rr, D.load(d).name))),
        ("Points", R.table(rr, ["f", "err_mag", "err_ph", "rel_unc", "rng", "amp", "pga_v", "pga_i", "lpf",
                                "n_win", "time_s", "fails"]))]))
    return rr


MAP_Z = [10, 100, 1e3, 1e4, 1e5, 1e6]
MAP_F = [300, 1e3, 3e3, 10e3, 30e3, 100e3, 300e3, 1e6]


def cmd_map(args):
    cfg = load(args)
    zs = MAP_Z if not args.quick else [10, 1e3, 1e5, 1e6]
    fs = MAP_F if not args.quick else [1e3, 30e3, 1e6]
    t = time.time()
    rr = S.feasibility_map(cfg, zs, fs, fixture(args), kind=args.kind, n_min=args.nmin)
    print(f"map ({args.kind}) {len(rr)} cells in {time.time() - t:.0f} s")
    pr_points(rr)
    R.dump(f"{args.out}/map_{args.kind}.json", rr)
    return rr


def cmd_mc(args):
    cfg = load(args)
    rr = S.monte_carlo(cfg, dspec(args.dut), fixture(args), args.f, n=args.n, n_min=args.nmin)
    ok = [r for r in rr if "error" not in r]
    em = np.array([r["err_mag"] for r in ok])
    ep = np.array([r["err_ph"] for r in ok])
    print(f"MC n={len(ok)}: |Z| err mean {em.mean():+.3f}% sd {em.std():.3f}% worst {np.abs(em).max():.3f}%;"
          f" phase mean {ep.mean():+.3f} sd {ep.std():.3f} worst {np.abs(ep).max():.3f} deg;"
          f" limit hits {sum(bool(r['fails']) for r in ok)}; errors {len(rr) - len(ok)}")
    R.dump(f"{args.out}/mc.json", rr)
    return rr


def cmd_average(args):
    cfg = load(args)
    rr = S.averaging(cfg, dspec(args.dut), fixture(args), args.f)
    for r in rr:
        print(f"  n_min {r['n_min']:>4}  n_win {r['n_win']:>4}  t {r['time_s'] * 1e3:7.2f} ms  "
              f"sd |Z| {r['std_mag']:.3f}%  sd ph {r['std_ph']:.3f} deg  est unc {r['unc']:.3f}%")
    R.dump(f"{args.out}/averaging.json", rr)
    return rr


def cmd_noise(args):
    cfg = load(args)
    st = B.State(pos="dut", rng=args.rng, amp=args.amp, mux=args.mux, pga=args.pga, lpf=args.lpf)
    nb = S.noise_budget(cfg, dspec(args.dut), fixture(args), st)
    print(f"comparator-node noise (10 Hz..fs/2, aliased): {nb['total'] * 1e6:.1f} uV rms")
    for k, v in nb["top"]:
        print(f"  {k:<28} {v * 1e6:8.2f} uV rms")
    R.dump(f"{args.out}/noise.json", nb)
    return nb


def cmd_timing(args):
    cfg = load(args)
    tm = T.analyze(cfg)
    for k, v in tm.as_dict().items():
        print(f"  {k:<14} {v:.4g}" if isinstance(v, float) else f"  {k:<14} {v}")
    rr = S.timing_edges(cfg)
    print("  d_uo5 sweep, setup/hold margin [ns] with rising (adc_neg=0) and falling (adc_neg=1) capture:")
    for r in rr:
        print(f"  d_uo5 {r['value'] * 1e9:5.1f} ns:  rise L{r['lat0']} {r['setup0'] * 1e9:6.2f} / {r['hold0'] * 1e9:6.2f}"
              f"   fall L{r['lat1']} {r['setup1'] * 1e9:6.2f} / {r['hold1'] * 1e9:6.2f}")
    return tm, rr


VARIANTS = {
    "modulator": {
        "dsm1 (1st-order CT delta-sigma)": {"cfg": {"modulator": {"type": "dsm1"}}},
        "dsm2 (2nd-order CT delta-sigma)": {"cfg": {"modulator": {"type": "dsm2"}}},
        "dithered comparator": {"cfg": {"modulator": {"type": "dither"}}},
        "bare comparator": {"cfg": {"modulator": {"type": "comparator"}}},
    },
    "strategy": {
        "full (whole-period integrations, async host)": {"kw": {"strategy": "full"}},
        "tile (phase-tiled 256-sample windows)": {"kw": {"strategy": "tile"}},
        "random start phase": {"kw": {"strategy": "random"}},
        "single (phase clear every window)": {"kw": {"strategy": "single"}},
    },
    "filter": {   # square drive, rectangular weights (the v1 configuration)
        "2nd-order RC + harmonics 3,5": {"cfg": {"chip": {"sine_corr": 0, "dac_en": 0}}},
        "2nd-order RC, no harmonic corr.": {"cfg": {"chip": {"sine_corr": 0, "dac_en": 0},
                                                    "host": {"harmonics": []}}},
        "1st-order RC + harmonics 3,5": {"cfg": {"chip": {"sine_corr": 0, "dac_en": 0},
                                                 "excitation": {"lpf_order": 1}, "host": {"lpf_ratio": 0.4}}},
        "unfiltered square, no corr.": {"cfg": {"chip": {"sine_corr": 0, "dac_en": 0},
                                                "excitation": {"lpf_order": 1, "lpf_c": [0] * 8},
                                                "host": {"harmonics": []}}},
    },
    "chipmode": {  # v2 CFG choices, 2nd-order RC filter, no host harmonic correction
        "sine weights + sine DAC (auto)": {"cfg": {"chip": {"sine_corr": 1, "dac_en": "auto"}}},
        "sine weights, square drive": {"cfg": {"chip": {"sine_corr": 1, "dac_en": 0}}},
        "rectangular, sine DAC (auto)": {"cfg": {"chip": {"sine_corr": 0, "dac_en": "auto"}}},
        "rectangular, square drive": {"cfg": {"chip": {"sine_corr": 0, "dac_en": 0}, "host": {"harmonics": []}}},
        "sine weights, unfiltered square": {"cfg": {"chip": {"sine_corr": 1, "dac_en": 0},
                                                    "excitation": {"lpf_order": 1, "lpf_c": [0] * 8}}},
    },
}


def cmd_compare(args):
    cfg = load(args)
    freqs = logf(args.fmin, args.fmax, args.n)
    out = S.compare_variants(cfg, VARIANTS[args.what], dspec(args.dut), fixture(args), freqs, n_min=args.nmin)
    for k, rr in out.items():
        print(k)
        pr_points(rr)
    R.dump(f"{args.out}/compare_{args.what}.json", out)
    return out


def cmd_report(args):
    """The standard verification report."""
    cfg = load(args)
    q = args.quick
    t0 = time.time()
    secs = []
    tm = T.analyze(cfg)
    fx = fixture(args)
    nmin = args.nmin
    zs = MAP_Z if not q else [10, 1e3, 1e5, 1e6]
    fs = MAP_F if not q else [1e3, 30e3, 1e6]
    maps = {}
    for kind, label in (("r", "Resistors"), ("c", "Capacitors (|Z| at f)"), ("rc", "R || C at 45 deg")):
        print(f"[report] map {kind} ...", flush=True)
        maps[kind] = S.feasibility_map(cfg, zs, fs, fx, kind=kind, n_min=nmin)
        R.dump(f"{args.out}/map_{kind}.json", maps[kind])
    duts = ["sim/duts/randles.yaml", "sim/duts/cole_tissue.yaml", "sim/duts/coil.yaml", "sim/duts/rc_10k_1n.yaml"]
    sweeps = {}
    for dp in duts:
        print(f"[report] sweep {dp} ...", flush=True)
        sweeps[dp] = S.sweep(cfg, dspec(dp), fx, logf(300, 1e6, 7 if q else 13), n_min=nmin)
    print("[report] variants ...", flush=True)
    vf = logf(1e3, 1e6, 3 if q else 5)
    var_mod = S.compare_variants(cfg, VARIANTS["modulator"], dspec("sim/duts/rc_10k_1n.yaml"), fx, vf, n_min=nmin)
    var_strat = S.compare_variants(cfg, VARIANTS["strategy"], dspec("sim/duts/r1k.yaml"), fx,
                                   logf(300, 300e3, 3 if q else 6), n_min=nmin)
    var_filt = S.compare_variants(cfg, VARIANTS["filter"], dspec("sim/duts/rc_10k_1n.yaml"), fx, vf, n_min=nmin)
    var_mode = S.compare_variants(cfg, VARIANTS["chipmode"], dspec("sim/duts/rc_10k_1n.yaml"), fx, vf, n_min=nmin)
    print("[report] averaging / MC / noise ...", flush=True)
    avg = S.averaging(cfg, dspec("sim/duts/r1k.yaml"), fx, 10e3, n_list=(8, 32, 128) if q else (8, 16, 32, 64, 128, 256),
                      reps=4 if q else 6)
    mc = S.monte_carlo(cfg, dspec("sim/duts/rc_10k_1n.yaml"), fx, 10e3, n=8 if q else 24, n_min=nmin)
    nb = S.noise_budget(cfg, dspec("sim/duts/r1k.yaml"), fx, B.State(rng=1, mux="i", lpf=3))
    tsw = S.timing_sweep(cfg)
    tedge = S.timing_edges(cfg)
    R.dump(f"{args.out}/report_data.json", dict(sweeps=sweeps, var_mod=var_mod, var_strat=var_strat,
                                                var_filt=var_filt, var_mode=var_mode, avg=avg, mc=mc, timing=tsw, timing_edges=tedge))

    # ---------------- assemble
    def summary(rr):
        ok = [r for r in rr if "error" not in r]
        good = [r for r in ok if abs(r["err_mag"]) <= 1 and abs(r["err_ph"]) <= 0.6 and not r["fails"]]
        return len(good), len(rr)

    verdict = "<div class='verdict'><ul>"
    for kind, label in (("r", "resistors"), ("c", "capacitors"), ("rc", "R||C at 45 deg")):
        g, n = summary(maps[kind])
        verdict += f"<li>{label}: {g}/{n} grid points within 1 % / 0.6 deg with no analog limit hit</li>"
    verdict += (f"<li>ui[3] timing ({'falling' if tm.adc_neg else 'rising'} capture edge): latency {tm.latency} clk, worst setup margin {tm.setup_margin * 1e9:.1f} ns, "
                f"hold {tm.hold_margin * 1e9:.1f} ns (with assumed TT pad delays)</li></ul></div>")
    secs.append(("Verdict", verdict + "<p class='muted'>All numbers are simulated with the board in "
                 "<code>sim/boards/ref.yaml</code>; values tagged ASSUMPTION there are estimates.</p>"))
    for kind, label in (("r", "Resistors"), ("c", "Capacitors (|Z| at f)"), ("rc", "R || C at 45 deg")):
        secs.append((f"Feasibility map: {label}", R.img(R.fig_map(maps[kind], label)) + R.table(
            [r for r in maps[kind] if "error" not in r],
            ["zcell", "fcell", "err_mag", "err_ph", "rel_unc", "rng", "amp", "pga_v", "pga_i", "n_win", "time_s", "fails"],
            {"err_mag": "+.3f", "err_ph": "+.3f", "rel_unc": ".2e"})))
    for dp, rr in sweeps.items():
        nm = D.load(dspec(dp)).name
        secs.append((f"Sweep: {nm}", R.img(R.fig_sweep(rr, nm))))

    def ser(d):
        return {k: [dict(r, abs_err=abs(r.get("err_mag", np.nan)), abs_ph=abs(r.get("err_ph", np.nan))) for r in v]
                for k, v in d.items()}
    secs.append(("1-bit converter options (10 kOhm || 1 nF)", R.img(R.fig_lines(
        ser(var_mod), "f", ["abs_err", "abs_ph"], ["| |Z| error | [%]", "|phase error| [deg]"], "", logy=True))))
    secs.append(("Window scheduling (1 kOhm)", R.img(R.fig_lines(
        ser(var_strat), "f", ["abs_err", "abs_ph"], ["| |Z| error | [%]", "|phase error| [deg]"], "", logy=True))))
    secs.append(("Excitation filtering and harmonic correction (10 kOhm || 1 nF)", R.img(R.fig_lines(
        ser(var_filt), "f", ["abs_err", "abs_ph"], ["| |Z| error | [%]", "|phase error| [deg]"], "", logy=True))))
    secs.append(("Chip v2 CFG modes: sine weights / sine DAC (10 kOhm || 1 nF)", R.img(R.fig_lines(
        ser(var_mode), "f", ["abs_err", "abs_ph"], ["| |Z| error | [%]", "|phase error| [deg]"], "", logy=True))))
    secs.append(("Averaging: repeatability vs measurement time (1 kOhm, 10 kHz)", R.img(R.fig_lines(
        {"1 kOhm": avg}, "time_s", ["std_mag", "std_ph"], ["sd |Z| [%]", "sd phase [deg]"], "", logy=True)) +
        R.table(avg, ["n_min", "n_win", "time_s", "std_mag", "std_ph", "unc", "mean_mag"])))
    secs.append(("Monte Carlo: tolerances + calibration (10 kOhm || 1 nF, 10 kHz)", R.img(R.fig_hist(mc, "")) +
                 R.table([r for r in mc if "error" not in r], ["seed", "err_mag", "err_ph", "setup", "hold", "fails"])))
    top = "".join(f"<tr><td style='text-align:left'>{k}</td><td>{v * 1e6:.2f}</td></tr>" for k, v in nb["top"])
    secs.append(("Noise at the comparator (1 kOhm, I channel, range 1)", R.img(R.fig_psd(nb, f"total {nb['total'] * 1e6:.1f} uV rms")) +
                 f"<table><tr><th>source</th><th>uV rms</th></tr>{top}</table>"))
    secs.append(("ui[3] timing vs forwarded-clock delay", R.table(
        [dict(d_uo5_ns=r["value"] * 1e9, latency=r["latency"], setup_ns=r["setup_margin"] * 1e9,
              hold_ns=r["hold_margin"] * 1e9, p_error=r["p_error"]) for r in tsw],
        ["d_uo5_ns", "latency", "setup_ns", "hold_ns", "p_error"])))
    secs.append(("ui[3] capture edge (CFG.adc_neg) vs forwarded-clock delay", R.table(
        [dict(d_uo5_ns=r["value"] * 1e9, rise_setup_ns=r["setup0"] * 1e9, rise_hold_ns=r["hold0"] * 1e9,
              fall_setup_ns=r["setup1"] * 1e9, fall_hold_ns=r["hold1"] * 1e9) for r in tedge],
        ["d_uo5_ns", "rise_setup_ns", "rise_hold_ns", "fall_setup_ns", "fall_hold_ns"])))
    R.save(f"{args.out}/report.html", R.page(
        "Impedance front end: board simulation",
        secs, f"tt_um_widdakay_lockin_impedance (v2, ID 0x{0xA2:02X}) + reference board, {time.strftime('%Y-%m-%d')}, "
              f"{'quick' if q else 'full'} run, {time.time() - t0:.0f} s"))
    print(f"[report] {args.out}/report.html  ({time.time() - t0:.0f} s)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sim.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", default="sim/boards/ref.yaml")
    ap.add_argument("--override")
    ap.add_argument("--fixture")
    ap.add_argument("--out", default="build/sim")
    ap.add_argument("--nmin", type=int, default=64)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sweep")
    p.add_argument("--dut", required=True)
    p.add_argument("--fmin", type=float, default=300)
    p.add_argument("--fmax", type=float, default=1e6)
    p.add_argument("--n", type=int, default=13)
    p.add_argument("--strategy", default="full", choices=["full", "tile", "single", "random"])
    p.add_argument("--open-short", action="store_true")
    p = sub.add_parser("map")
    p.add_argument("--kind", default="r", choices=["r", "c", "rc"])
    p.add_argument("--quick", action="store_true")
    p = sub.add_parser("mc")
    p.add_argument("--dut", required=True)
    p.add_argument("--f", type=float, default=10e3)
    p.add_argument("--n", type=int, default=24)
    p = sub.add_parser("average")
    p.add_argument("--dut", required=True)
    p.add_argument("--f", type=float, default=10e3)
    p = sub.add_parser("noise")
    p.add_argument("--dut", required=True)
    p.add_argument("--rng", type=int, default=2)
    p.add_argument("--amp", default="hi")
    p.add_argument("--mux", default="i")
    p.add_argument("--pga", type=int, default=1)
    p.add_argument("--lpf", type=int, default=3)
    sub.add_parser("timing")
    p = sub.add_parser("compare")
    p.add_argument("--what", required=True, choices=list(VARIANTS))
    p.add_argument("--dut", required=True)
    p.add_argument("--fmin", type=float, default=1e3)
    p.add_argument("--fmax", type=float, default=1e6)
    p.add_argument("--n", type=int, default=4)
    p = sub.add_parser("report")
    p.add_argument("--quick", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    globals()["cmd_" + args.cmd](args)


if __name__ == "__main__":
    main()
