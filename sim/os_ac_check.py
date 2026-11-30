"""Noise-free AC check of open/short compensation at 1 Mohm (see sim/README.md TODO)."""
import sys
import numpy as np
import yaml
from sim.afe import board as B, dut as D
from sim.afe.engine import Engine
# optional: python3 -m sim.os_ac_check override.yaml
cfg = B.load_cfg("sim/boards/ref.yaml", yaml.safe_load(open(sys.argv[1])) if len(sys.argv) > 1 else None)
fx = D.fixture_from({})
f = np.array([30517.6, 100097.7])
w = 2 * np.pi * f
def VI(eng, st):
    p = eng.prepare(st)
    H = p.ss.transfer(f, "exc", ["VS_O", "TIA_O", "VMID"])
    V = H[:, 0] - H[:, 2]
    I = -(H[:, 1] - H[:, 2]) / float(cfg["tia"]["rf"][st.rng])   # TIA: Vo = -I Rf (ideal)
    return V, I
st = B.State(rng=4, amp="hi", lpf=4, mux="v", pga=1)
Vd, Id = VI(Engine(cfg, D.load({"kind": "r", "r": 1e6}), fx), st)
Vo, Io = VI(Engine(cfg, None, fx), st.with_(pos="open"))
Vc, Ic = VI(Engine(cfg, None, fx), st.with_(pos="cal4"))
Yd, Yo, Yc = Id / Vd, Io / Vo, Ic / Vc
print("Y_dut - 1/1M  (pF eq):", (Yd - 1e-6).imag / w * 1e12, " real:", (Yd - 1e-6).real)
print("Y_open        (pF eq):", Yo.imag / w * 1e12, " real:", Yo.real)
print("Y_cal - 1/1M  (pF eq):", (Yc - 1e-6).imag / w * 1e12)
# what the host computes with K from the standard (taken as pure 1 Mohm)
Rc = 1e6
if cfg["host"].get("cal_model_cpar", False):
    Rc = Rc / (1 + 1j * w * Rc * float(cfg["positions"]["cal_c_par"]))
K = Rc * Ic / Vc
Zm, Zo = K * Vd / Id, K * Vo / Io
Zc = Zm / (1 - Zm / Zo)
print("Zm phase deg", np.degrees(np.angle(Zm)), " after open comp", np.degrees(np.angle(Zc)))
