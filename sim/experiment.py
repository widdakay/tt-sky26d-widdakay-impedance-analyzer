"""Ad-hoc variant runner: python3 -m sim.experiment variants.yaml
variants.yaml: {dut: path, freqs: [...], n_min: 64, variants: {name: {cfg: {...}, kw: {...}}}}"""
import sys, json, time
import yaml
from sim.afe import board as B, studies as S
from sim.cli import pr_points

spec = yaml.safe_load(open(sys.argv[1]))
cfg = B.load_cfg(spec.get("board", "sim/boards/ref.yaml"))
d = yaml.safe_load(open(spec["dut"])) if isinstance(spec["dut"], str) else spec["dut"]
t = time.time()
out = S.compare_variants(cfg, spec["variants"], d, {}, spec["freqs"], n_min=spec.get("n_min", 64))
for k, rr in out.items():
    print(k, flush=True)
    pr_points(rr)
print(f"({time.time() - t:.0f} s)")
if len(sys.argv) > 2:
    json.dump(out, open(sys.argv[2], "w"), default=str)
