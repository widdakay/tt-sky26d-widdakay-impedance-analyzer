"""RTL co-simulation: drive sim/afe/chip.ChipCycle with random but legal SPI traffic and random
ui[3] bits (independent at the rising and falling clk edge), replay the same pin stimulus on
src/project.v in Icarus (tb_replay.v) and compare uo_out[4:0] after every rising edge.

  tools/eda.sh python3 -m sim.cosim.run [--seed 1] [--n 12]

Each scenario: random FWORD / WIN_SHIFT (0..15) / CFG, enable with or without phase clear,
integrations (some aborted, some with start or config writes while busy/enabled), burst reads
over the whole map, occasional reset pulses.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

import numpy as np

from sim.afe import chip as C

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "build", "sim", "cosim")


def stimulus(seed: int, n_scen: int):
    rng = np.random.default_rng(seed)
    rise = rng.integers(0, 2, 1 << 23)
    fall = rng.integers(0, 2, 1 << 23)
    log = []
    chip = C.ChipCycle()
    uo = [0]
    d = C.SpiDriver(chip, adc=lambda m: rise[m % len(rise)], adc_fall=lambda m: fall[m % len(fall)],
                    on_edge=lambda m, o: uo.__setitem__(0, o), log=log)
    d.arst_n = 0
    d.tick(3)
    d.arst_n = 1
    d.tick(5)
    checks = []
    # directed: abort write committing at each edge around the last accumulator update
    commits = []
    chip_last = lambda: getattr(chip, "last_ctrl_wr", None)
    d.on_edge = lambda m, o: (uo.__setitem__(0, o), commits.append(m) if chip_last() is not None else None)
    m0 = d.m
    d.write(C.A_CTRL, 0)
    lat = commits[-1] - m0                          # clk from the start of a write to its commit
    for ws in (1, 2):                               # 512 / 1024 samples > write latency
        for off in range(-3, 4):
            d.write(C.A_WS, ws)
            d.write(C.A_CTRL, 5)
            d.write(C.A_CTRL, 3)
            s0 = commits[-1]
            last_acc = s0 + C.n_samples(ws) + 1     # edge with take & last_sample & last_win
            d.tick(max(0, last_acc + off - lat - d.m))
            d.write(C.A_CTRL, 0)
            checks.append(("abort", off, commits[-1] - last_acc, d.read(0, 1), d.read(8, 6)))
            d.write(C.A_CTRL, 0)
    d.on_edge = lambda m, o: uo.__setitem__(0, o)
    for k in range(n_scen):
        F = int(rng.choice([0, 1, 0x0100, 0x1000, 0x4000, 0x7FFF, 0x8000, 0xFFFF,
                            int(rng.integers(0, 65536)), int(rng.integers(0, 2048))]))
        ws = int(rng.choice([0, 0, 1, 2, 3, int(rng.integers(0, 16))]))
        if len(log) > 3_000_000:
            ws = min(ws, 2)
        cfg = int(rng.integers(0, 8))
        d.write(C.A_CTRL, 0)
        d.write(C.A_FW_LO, F & 0xFF)
        d.write(C.A_FW_HI, F >> 8)
        d.write(C.A_WS, ws | (int(rng.integers(0, 16)) << 4))
        d.write(C.A_CFG, cfg | (int(rng.integers(0, 32)) << 3))
        checks.append(("cfg", d.read(0, 16)))
        d.write(C.A_CTRL, int(rng.choice([1, 5, 7])))
        d.tick(int(rng.integers(0, 300)))
        if rng.random() < 0.3:                         # locked while enabled: must be ignored
            d.write(C.A_FW_LO, int(rng.integers(0, 256)))
            d.write(C.A_CFG, int(rng.integers(0, 256)))
        for _ in range(int(rng.integers(1, 4))):
            d.write(C.A_CTRL, int(rng.choice([3, 3, 7])))
            act = rng.random()
            if act < 0.15:
                d.tick(int(rng.integers(0, 400)))
                d.write(C.A_CTRL, int(rng.choice([0, 1, 5])))    # abort / ignored while busy
            elif act < 0.25:
                d.write(C.A_CTRL, 7)                             # start + clear while busy: ignored
            n = 0
            while not (uo[0] >> 4) & 1 and n < (C.n_samples(min(ws, 8)) + 2000):
                d.tick(16)
                n += 16
            a = int(rng.integers(0, 16))
            checks.append(("read", a, d.read(a, int(rng.integers(1, 20)))))
            if rng.random() < 0.05:
                d.arst_n = 0
                d.tick(int(rng.integers(1, 4)))
                d.arst_n = 1
                d.tick(4)
    return log, checks


def run(seed: int, n_scen: int) -> int:
    os.makedirs(OUT, exist_ok=True)
    log, checks = stimulus(seed, n_scen)
    fin, fout = os.path.join(OUT, f"stim_{seed}.hex"), os.path.join(OUT, f"uo_{seed}.hex")
    with open(fin, "w") as fh:
        for arst_n, ui, fall, _ in log:
            fh.write(f"{(arst_n << 9) | (fall << 8) | ui:03x}\n")
    vvp = os.path.join(OUT, "replay.vvp")
    subprocess.run(["iverilog", "-g2012", "-Wall", "-Wno-timescale", "-s", "tb_replay", "-o", vvp,
                    os.path.join(ROOT, "src", "project.v"), os.path.join(ROOT, "sim", "cosim", "tb_replay.v")],
                   check=True)
    subprocess.run(["vvp", "-n", vvp, f"+in={fin}", f"+out={fout}", f"+n={len(log)}"], check=True,
                   stdout=subprocess.DEVNULL)
    with open(fout) as fh:
        rtl = [int(x, 16) for x in fh.read().split()]
    model = [u for *_, u in log]
    if len(rtl) != len(model):
        print(f"length mismatch: rtl {len(rtl)} model {len(model)}")
        return 1
    bad = [i for i, (a, b) in enumerate(zip(rtl, model)) if a != b]
    n_done = sum(1 for c in checks if c[0] == "read")
    ab = [c for c in checks if c[0] == "abort"]
    assert [c[2] for c in ab] == [c[1] for c in ab], ab          # every offset was hit
    print("abort vs last accumulate edge (offset: CTRL, done):",
          ", ".join(f"{c[2]:+d}: {c[3][0]}" for c in ab))
    if bad:
        i = bad[0]
        print(f"seed {seed}: {len(bad)} mismatching cycles of {len(model)}; first at {i}: "
              f"rtl {rtl[i]:05b} model {model[i]:05b} (bits done busy q i miso)")
        return 1
    print(f"seed {seed}: uo_out[4:0] identical on {len(model)} cycles ({n_scen} scenarios, {n_done} integrations)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--seeds", type=int, default=1, help="run seeds seed..seed+seeds-1")
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args(argv)
    rc = 0
    for s in range(a.seed, a.seed + a.seeds):
        rc |= run(s, a.n)
    sys.exit(rc)


if __name__ == "__main__":
    main()
