"""Chip model checks: the vectorised transaction model (nco / excitation / integrate) against the
cycle model driven through SPI, and the v2 register map. Run: tools/eda.sh python3 -m pytest sim/tests
"""
import numpy as np
import pytest

from sim.afe import chip as C
from sim.afe import host as H


def run_integration(fword, ws, cfg, seed, clear=True, pre=0):
    """Program the chip over SPI, enable (+clear), start once, read the burst result.
    Returns cycle-model outputs and what the vectorised model predicts."""
    rng = np.random.default_rng(seed)
    n_s = C.n_samples(ws)
    n_tot = 4000 + n_s + 3000
    ui3 = rng.integers(0, 2, n_tot + 1000).astype(np.int8)
    uo = []
    ctrl = []
    chip = C.ChipCycle()
    d = C.SpiDriver(chip, adc=lambda m: ui3[m], on_edge=lambda m, o: (uo.append(o),
                    ctrl.append((m, chip.last_ctrl_wr)) if getattr(chip, "last_ctrl_wr", None) is not None else None))
    d.tick(4)
    assert d.read(C.A_ID)[0] == C.ID
    d.write(C.A_CTRL, 0)
    d.write(C.A_FW_LO, fword & 0xFF)
    d.write(C.A_FW_HI, fword >> 8)
    d.write(C.A_WS, ws)
    d.write(C.A_CFG, cfg)
    assert d.read(C.A_FW_LO, 5) == [fword & 0xFF, fword >> 8, C.ID, ws, cfg]   # burst auto-increment
    d.write(C.A_CTRL, 5 if clear else 1)
    d.tick(pre)
    d.write(C.A_CTRL, 3)
    while not (uo[-1] >> 4) & 1:
        d.tick(1)
    I, Q = d.result()
    st = d.read(C.A_CTRL)[0]
    (e, _), (s, _) = [x for x in ctrl if x[1] & 1][-2:]
    phase, en = C.nco(len(uo), fword, [e] if clear else [], e)
    return dict(I=I, Q=Q, status=st, uo=np.array(uo), e=e, s=s, phase=phase, en=en, ui3=ui3[:len(uo)],
                ws=ws, cfg=cfg)


@pytest.mark.parametrize("fword,ws,cfg", [
    (0x1000, 0, 0), (0x1000, 0, 2), (0x0123, 2, 3), (0x4000, 1, 2), (0x00C5, 3, 1),
    (0x0001, 1, 7), (0x7FFF, 0, 3), (0x0000, 0, 2),
])
def test_transaction_matches_cycle(fword, ws, cfg):
    r = run_integration(fword, ws, cfg, seed=fword + 7 * ws + cfg)
    sc, dac = (cfg >> 1) & 1, cfg & 1
    # pins: uo[1] (excitation), uo[2] (Q reference) after every edge
    exc = C.excitation(r["phase"], r["en"], dac)
    q = C.qref(r["phase"], r["en"])
    np.testing.assert_array_equal((r["uo"] >> 1) & 1, exc)
    np.testing.assert_array_equal((r["uo"] >> 2) & 1, q)
    # adc_neg with the default driver gives the same value at both edges: same data
    I, Q = C.integrate(r["ui3"], r["phase"], [r["s"]], ws, sc)
    assert (r["I"], r["Q"]) == (int(I[0]), int(Q[0]))
    assert r["status"] == 0b101                     # enabled, idle, done
    # busy (uo[3]) high exactly n_samples edges after the start edge
    busy = (r["uo"] >> 3) & 1
    assert busy[r["s"]] == 1 and busy[r["s"] - 1] == 0
    assert busy[r["s"]:].argmin() == C.n_samples(ws)


def test_negedge_capture_uses_falling_value():
    rng = np.random.default_rng(3)
    rise = rng.integers(0, 2, 20000)
    fall = rng.integers(0, 2, 20000)
    out = {}
    for cfg in (C.CFG_ADC_NEG | C.CFG_SINE_CORR, C.CFG_SINE_CORR):
        uo, ctrl = [], []
        chip = C.ChipCycle()
        d = C.SpiDriver(chip, adc=lambda m: rise[m], adc_fall=lambda m: fall[m],
                        on_edge=lambda m, o: (uo.append(o), ctrl.append(m) if getattr(chip, "last_ctrl_wr", None) else None))
        d.tick(4)
        d.write(C.A_FW_LO, 0x40)
        d.write(C.A_FW_HI, 0x02)
        d.write(C.A_CFG, cfg)
        d.write(C.A_CTRL, 5)
        d.write(C.A_CTRL, 3)
        while not (uo[-1] >> 4) & 1:
            d.tick(1)
        e, s = ctrl[-2], ctrl[-1]
        phase, en = C.nco(len(uo), 0x0240, [e], e)
        src = fall if cfg & C.CFG_ADC_NEG else rise
        I, Q = C.integrate(src[:len(uo)], phase, [s], 0, 1)
        out[cfg] = d.result()
        assert out[cfg] == (int(I[0]), int(Q[0]))
    assert out[C.CFG_ADC_NEG | C.CFG_SINE_CORR] != out[C.CFG_SINE_CORR]


def test_full_scale_and_sign_extension():
    # ADC = I reference for a whole-period integration: I = +sum(weights), Q = 0 (sine) or 0 (rect)
    F, ws = 0x0001, 8
    n = C.n_samples(ws)
    phase, en = C.nco(n + 10, F, [0], 0)
    ref = (phase >> 15) & 1
    ui3 = np.concatenate([[0], ref[:-1]])           # edge m sample sees phase[m-1]
    for sc, full in ((0, n), (1, 65536 * C.SIN5_MEAN)):
        I, Q = C.integrate(ui3, phase, [0], ws, sc)
        assert I[0] == full and abs(Q[0]) <= 64
        In, _ = C.integrate(1 - ui3, phase, [0], ws, sc)
        assert In[0] == -full
        b = [(int(In[0]) >> (8 * k)) & 0xFF for k in range(3)]
        assert C.decode24(b) == In[0]
    assert 65536 * 15 < 2 ** 20                       # docs/info.md: no overflow possible


def test_dac_mean_and_fundamental():
    F = 0x0100                                       # 256 clk per cycle
    phase, en = C.nco(256 * 64, F, [0], 0)
    b = C.excitation(phase, en, 1).astype(float)
    assert abs(b.mean() - 63.5 / 128) < 2e-3
    ph = 2 * np.pi * np.arange(len(b)) / 256
    a1 = 2 * abs(np.mean(b * np.exp(-1j * ph)))
    a3 = 2 * abs(np.mean(b * np.exp(-3j * ph)))
    a5 = 2 * abs(np.mean(b * np.exp(-5j * ph)))
    # ~63/128 sine. Not spur-free: ROM rounding alone gives H3 -43 dB, and at 256 clk/cycle the
    # 1st-order loop's idle tones give H3 -39 dB, H5 -38 dB (a square: -9.5 / -14 dB)
    assert a1 > 0.45 and a3 < 0.013 * a1 and a5 < 0.015 * a1
    sq = C.excitation(phase, en, 0).astype(float)
    assert np.mean((b - b.mean()) * (2 * sq - 1)) > 0.3   # polarity of phase[15]


def test_sine_weights_reject_odd_harmonics():
    # signed reference seen by an ADC stream: +w for a '1' when k[4] = 1
    F = 0x0001
    phase = np.arange(65536) * F & 0xFFFF
    si, wi, sq, wq = C.weights(phase, 1)
    w = np.where(si, 1.0, -1.0) * wi
    t = 2 * np.pi * (phase + 0.5) / 65536
    def resp(k):
        return abs(np.mean(w * np.exp(1j * k * t)))
    r1 = resp(1)
    for k, db in ((3, -53), (5, -34), (7, -41)):
        assert 20 * np.log10(resp(k) / r1) < db


def test_host_full_period_window_choice():
    for F in (1, 3, 0x0100, 0x0123, 0x1000, 0x4000):
        ws = H.ws_full(F)
        assert C.n_samples(ws) % H.nco_period(F) == 0 or H.nco_period(F) <= 256
        assert C.n_samples(ws) >= min(H.nco_period(F), 65536)
