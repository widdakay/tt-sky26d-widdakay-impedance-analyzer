"""Reference front-end board netlist (see sim/boards/ref.yaml and docs/board.md).

build(cfg, state, dut, fixture) returns a Circuit for one host configuration (relay position,
TIA range, excitation amplitude/filter, mux channel, PGA gain). All configurations have the same
inputs; their node sets differ only by which switch elements are on.

Inputs (all voltages are absolute, ground = 0 V):
  exc   : output level of the VREF-powered logic buffer driven by uo[1] (0 or VREF + ref noise)
  dac   : DAC buffer (DFF Q) level;  dacn: complementary DAC (Q-bar), used by dsm2
  vref  : reference voltage feeding the VMID divider
  const1: 1 V constant (op-amp offsets)
  n:*   : noise inputs (zero in the deterministic pass; used through their transfer functions)
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from typing import Optional

import yaml

from .circuit import Circuit
from . import blocks
from .dut import DUT, Fixture


@dataclass(frozen=True)
class State:
    pos: str = "dut"      # dut | cal0..cal4 | open | short
    rng: int = 2          # TIA range index
    amp: str = "hi"       # excitation amplitude hi | lo
    lpf: int = 0          # excitation low-pass capacitor index
    mux: str = "v"        # v | i | mid
    pga: int = 1          # 1 | 10

    def with_(self, **kw) -> "State":
        return replace(self, **kw)


def load_cfg(path: str, override: Optional[dict] = None) -> dict:
    with open(path) as fh:
        cfg = yaml.safe_load(fh)
    if override:
        cfg = merge(cfg, override)
    return cfg


def merge(a: dict, b: dict) -> dict:
    """Recursive dict merge; a None value in b deletes that key."""
    out = copy.deepcopy(a)
    for k, v in b.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


CMP_NODE = {"dsm1": "M_I1", "dsm2": "M_I2", "comparator": "PGA_O", "dither": "PGA_O"}


def build(cfg: dict, st: State, dut: Optional[DUT], fixture: Fixture) -> Circuit:
    P = cfg["parts"]
    oa = P["opamp"]
    sw = P["switch"]
    lg = P["logic"]
    ckt = Circuit()
    ckt.meta["state"] = st

    # ------------------------------------------------ reference and VMID
    blocks.resistor(ckt, "VREF_N", "VDIV", 10e3, "vdiv_t")
    ckt.V("VREF_N", "vref", 0.1)
    blocks.resistor(ckt, "VDIV", "0", 10e3, "vdiv_b")
    ckt.C("VDIV", "0", float(cfg["supplies"]["vmid_c"]))
    sp = cfg["supplies"]
    if sp.get("vmid_dual_fb", False):
        # dual-loop buffer: DC feedback from VMID (after riso) through rfb, AC from the op-amp
        # output through cfb, so the 10 uF load stays stable and VMID's impedance is ~riso/loop gain
        blocks.opamp(ckt, "vmid", "VDIV", "VMID_FB", "VMID_O", oa["OPA365"])
        blocks.resistor(ckt, "VMID", "VMID_FB", float(sp.get("vmid_rfb", 1.0e3)), "vmid_rfb")
        ckt.C("VMID_O", "VMID_FB", float(sp.get("vmid_cfb", 100.0e-9)))
    else:
        blocks.opamp(ckt, "vmid", "VDIV", "VMID_O", "VMID_O", oa["OPA365"])
    blocks.resistor(ckt, "VMID_O", "VMID", float(sp.get("vmid_riso", 10.0)), "vmid_iso")
    ckt.C("VMID", "0", float(sp.get("vmid_cdec", 10e-6)))

    # ------------------------------------------------ excitation
    ex = cfg["excitation"]
    blocks.driven(ckt, "EXC_L", "exc", float(lg["buf"]["tau"]), float(lg["buf"]["rout"]), "exc")
    for name, (rt, rb) in ex["div"].items():
        tap = f"DIV_{name}"
        blocks.resistor(ckt, "EXC_L", tap, float(rt), f"div_{name}_t")
        blocks.resistor(ckt, tap, "VMID", float(rb), f"div_{name}_b")
        blocks.switch(ckt, tap, "XDIV", st.amp == name, sw[ex["amp_switch"]], f"amp_{name}")
    # first-order low-pass: R_lpf then one of N capacitors to VMID through an N:1 mux
    blocks.resistor(ckt, "XDIV", "XIN", float(ex["lpf_r"]), "lpf_r")
    for i, c in enumerate(ex["lpf_c"]):
        if float(c) > 0:
            blocks.switch(ckt, "XIN", f"LPF{i}", i == st.lpf, sw[ex["lpf_switch"]], f"lpf{i}")
            ckt.C(f"LPF{i}", "VMID", float(c))
    xbuf = "XIN"
    if int(ex.get("lpf_order", 1)) == 2:
        # second RC section (10x impedance, same corner) from a second cap bank (dual mux)
        k2 = float(ex.get("lpf_r2_ratio", 10.0))
        blocks.resistor(ckt, "XIN", "XIN2", float(ex["lpf_r"]) * k2, "lpf_r2")
        for i, c in enumerate(ex["lpf_c"]):
            if float(c) > 0:
                blocks.switch(ckt, "XIN2", f"LPFB{i}", i == st.lpf, sw[ex["lpf_switch"]], f"lpfb{i}")
                ckt.C(f"LPFB{i}", "VMID", float(c) / k2)
        xbuf = "XIN2"
    blocks.opamp(ckt, "exc", xbuf, "EXC_O", "EXC_O", oa[ex["opamp"]])
    blocks.resistor(ckt, "EXC_O", "HC", float(ex["r_series"]), "rseries")

    # ------------------------------------------------ positions (4-pole relays)
    ps = cfg["positions"]
    rel = sw[ps["switch"]]
    lines = ("HC", "HP", "LP", "LC")
    # DUT position through the fixture
    on = st.pos in ("dut", "open", "short")
    for ln in lines:
        blocks.switch(ckt, ln, f"FX_{ln}", on, rel, f"pos_dut_{ln}")
    a, b = fixture.stamp(ckt, "FX_HC", "FX_HP", "FX_LP", "FX_LC")
    if st.pos == "dut" and dut is not None:
        dut.stamp(ckt, a, b, "DUT")
    elif st.pos == "short":
        ckt.R(a, b, 1e-4)
    # on-board standards (Kelvin: force and sense contacts meet at the resistor pads)
    for k, r in enumerate(ps["cal_r"]):
        onk = st.pos == f"cal{k}"
        ta, tb = f"CAL{k}_A", f"CAL{k}_B"
        for ln, t in (("HC", ta), ("HP", ta), ("LP", tb), ("LC", tb)):
            node = t if ln in ("HC", "LC") else f"{t}_{ln}"
            blocks.switch(ckt, ln, node, onk, rel, f"pos_cal{k}_{ln}")
            if ln in ("HP", "LP"):
                ckt.R(node, t, 0.01)
        blocks.resistor(ckt, ta, tb, float(r), f"cal{k}")
        ckt.C(ta, tb, float(ps["cal_c_par"]))
        if ps.get("tswitch", False) and not onk:
            # T-switch: a deselected standard's pads are tied to VMID by a shunt contact, so the
            # off contacts' capacitance from the drive lines no longer reaches LC through it
            for t in (ta, tb):
                blocks.switch(ckt, t, "VMID", True, rel, f"pos_cal{k}_shunt_{t}")

    # ------------------------------------------------ TIA (LC is the inverting input)
    ti = cfg["tia"]
    for k, (rf, cf) in enumerate(zip(ti["rf"], ti["cf"])):
        m = f"TIA_M{k}"
        blocks.resistor(ckt, "TIA_O", m, float(rf), f"rf{k}")
        ckt.C("TIA_O", m, float(cf))
        blocks.switch(ckt, m, "LC", k == st.rng, sw[ti["switch"]], f"rng{k}")
    blocks.opamp(ckt, "tia", "VMID", "LC", "TIA_O", oa[ti["opamp"]])

    # ------------------------------------------------ V sense (Kelvin) -> unity difference amp
    vs = cfg["vsense"]
    blocks.opamp(ckt, "vsp", "HP", "VS_P", "VS_P", oa[vs["opamp"]])
    blocks.opamp(ckt, "vsn", "LP", "VS_N", "VS_N", oa[vs["opamp"]])
    r = float(vs["r"])
    blocks.resistor(ckt, "VS_P", "VD_P", r, "vd1")
    blocks.resistor(ckt, "VD_P", "VMID", r, "vd2")
    blocks.resistor(ckt, "VS_N", "VD_N", r, "vd3")
    blocks.resistor(ckt, "VD_N", "VS_O", r, "vd4")
    blocks.opamp(ckt, "vdiff", "VD_P", "VD_N", "VS_O", oa[vs["opamp"]])

    # ------------------------------------------------ mux + PGA
    mx = sw[cfg["mux"]["switch"]]
    blocks.switch(ckt, "VS_O", "MUX_O", st.mux == "v", mx, "mux_v")
    blocks.switch(ckt, "TIA_O", "MUX_O", st.mux == "i", mx, "mux_i")
    blocks.switch(ckt, "VMID", "MUX_O", st.mux == "mid", mx, "mux_mid")
    pg = cfg["pga"]
    blocks.opamp(ckt, "pga", "MUX_O", "PGA_N", "PGA_O", oa[pg["opamp"]])
    blocks.resistor(ckt, "PGA_O", "PGA_N", float(pg["rf"]), "pga_rf")
    blocks.resistor(ckt, "PGA_N", "VMID", float(pg["rg"]), "pga_rg")
    # gain 1: switch shorts Rf (Rg stays connected); gain 10: switch open
    blocks.switch(ckt, "PGA_O", "PGA_N", st.pga == 1, sw[pg["switch"]], "pga_g")

    # ------------------------------------------------ 1-bit modulator
    md = cfg["modulator"]
    typ = md["type"]
    lb = lg["buf"]
    cmp_c = float(P["comparator"]["cin"])
    if typ == "dsm1":
        blocks.driven(ckt, "DAC", "dac", float(lb["tau"]), float(lb["rout"]), "dac")
        blocks.resistor(ckt, "PGA_O", "M_S1", float(md["r_in"]), "m_rin")
        blocks.resistor(ckt, "DAC", "M_S1", float(md["r_fb"]), "m_rfb")
        ckt.C("M_S1", "M_I1", float(md["c1"]))
        blocks.opamp(ckt, "int1", "VMID", "M_S1", "M_I1", oa[md["opamp"]])
        ckt.C("M_I1", "0", cmp_c)
    elif typ == "dsm2":
        d2 = md["dsm2"]
        blocks.driven(ckt, "DAC", "dac", float(lb["tau"]), float(lb["rout"]), "dac")
        blocks.driven(ckt, "DACN", "dacn", float(lb["tau"]), float(lb["rout"]), "dacn")
        blocks.resistor(ckt, "PGA_O", "M_S1", float(d2["r_in"]), "m_rin")
        blocks.resistor(ckt, "DACN", "M_S1", float(d2["r_fb1"]), "m_rfb1")
        ckt.C("M_S1", "M_I1", float(d2["c1"]))
        blocks.opamp(ckt, "int1", "VMID", "M_S1", "M_I1", oa[md["opamp"]])
        blocks.resistor(ckt, "M_I1", "M_S2", float(d2["r12"]), "m_r12")
        blocks.resistor(ckt, "DAC", "M_S2", float(d2["r_fb2"]), "m_rfb2")
        ckt.C("M_S2", "M_I2", float(d2["c2"]))
        blocks.opamp(ckt, "int2", "VMID", "M_S2", "M_I2", oa[md["opamp"]])
        ckt.C("M_I2", "0", cmp_c)
    elif typ in ("comparator", "dither"):
        ckt.C("PGA_O", "0", cmp_c)
    else:
        raise ValueError(f"modulator type {typ}")
    ckt.meta["cmp_node"] = CMP_NODE[typ]
    ckt.meta["typ"] = typ
    return ckt


def cal_r(cfg: dict, k: int) -> float:
    return float(cfg["positions"]["cal_r"][k])


def lpf_corners(cfg: dict, amp: str = "hi"):
    """Nominal -3 dB corner of each excitation low-pass setting (Hz), inf for no capacitor.
    Computed from the RC ladder (divider Thevenin + R_lpf, C; and for order 2 R2, C/ratio)."""
    import math
    import numpy as np
    ex = cfg["excitation"]
    rt, rb = (float(v) for v in ex["div"][amp])
    r1 = rt * rb / (rt + rb) + float(ex["lpf_r"])
    order = int(ex.get("lpf_order", 1))
    k2 = float(ex.get("lpf_r2_ratio", 10.0))
    out = []
    for c in ex["lpf_c"]:
        c = float(c)
        if c <= 0:
            out.append(math.inf)
            continue
        if order == 1:
            out.append(1 / (2 * math.pi * r1 * c))
            continue
        r2, c2 = float(ex["lpf_r"]) * k2, c / k2
        f = np.logspace(0, 9, 4000)
        s_ = 2j * np.pi * f
        # v2/v0 for R1-C1-R2-C2 ladder
        h = 1 / (1 + s_ * (r1 * c + r2 * c2 + r1 * c2) + s_ ** 2 * r1 * c * r2 * c2)
        out.append(float(f[np.argmax(np.abs(h) < 1 / math.sqrt(2))]))
    return out


def amplitude(cfg: dict, amp: str) -> float:
    rt, rb = cfg["excitation"]["div"][amp]
    return float(cfg["supplies"]["vref"]) / 2 * float(rb) / (float(rt) + float(rb))
