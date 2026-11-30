"""Variant runner for board/host experiments.

  python3 -m sim.experiment spec.yaml [out.json]

spec.yaml:
  board: sim/boards/ref.yaml        (optional)
  duts: [path or inline dict, ...]  (or dut: one)
  freqs: [...]
  n_min: 64
  variants: {name: {file: override.yaml, cfg: {...}, kw: {...}}}   ({} = the board as is)
Prints every point and a per-variant summary (worst |Z| / phase error, limit hits, time).
"""
import json
import sys
import time

import numpy as np
import yaml

from sim.afe import board as B, studies as S
from sim.cli import pr_points


def load_variant(v):
    ov = {}
    if v.get("file"):
        with open(v["file"]) as fh:
            ov = yaml.safe_load(fh) or {}
    ov = B.merge(ov, v.get("cfg", {}))
    return {"cfg": ov, "kw": v.get("kw", {})}


def main(argv):
    spec = yaml.safe_load(open(argv[0]))
    cfg = B.load_cfg(spec.get("board", "sim/boards/ref.yaml"))
    duts = spec.get("duts") or [spec["dut"]]
    duts = [yaml.safe_load(open(d)) if isinstance(d, str) else d for d in duts]
    variants = {k: load_variant(v or {}) for k, v in spec["variants"].items()}
    freqs = [float(f) for f in spec["freqs"]]       # YAML 1.1 reads 1.0e6 as a string
    t = time.time()
    res = {k: [] for k in variants}
    for d in duts:
        out = S.compare_variants(cfg, variants, d, {}, freqs, n_min=spec.get("n_min", 64))
        for k, rr in out.items():
            res[k] += rr
    for k, rr in res.items():
        print(k, flush=True)
        pr_points(rr)
    print("\nsummary (worst over all points)")
    for k, rr in res.items():
        ok = [r for r in rr if "error" not in r]
        em = max(abs(r["err_mag"]) for r in ok) if ok else float("nan")
        ep = max(abs(r["err_ph"]) for r in ok) if ok else float("nan")
        good = sum(abs(r["err_mag"]) <= 1 and abs(r["err_ph"]) <= 0.6 and not r["fails"] for r in ok)
        tt = np.mean([r["time_s"] + r.get("autorange_s", 0) for r in ok]) if ok else float("nan")
        print(f"  {k:<28} within 1%/0.6deg: {good}/{len(rr)}  worst {em:6.2f}% {ep:6.2f}deg  "
              f"limit hits {sum(bool(r.get('fails')) for r in ok)}  errors {len(rr) - len(ok)}  "
              f"mean time {tt * 1e3:.0f} ms")
    print(f"({time.time() - t:.0f} s)")
    if len(argv) > 1:
        json.dump(res, open(argv[1], "w"), default=str)


if __name__ == "__main__":
    main(sys.argv[1:])
