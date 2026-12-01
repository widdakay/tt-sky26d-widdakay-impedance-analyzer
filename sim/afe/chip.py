"""Bit-exact models of src/project.v (tt_um_widdakay_lockin_impedance, v2, ID 0xA2).

ChipCycle: clock-cycle model of every flop (SPI included), for equivalence against the RTL
(sim/cosim/). nco / excitation / integrate: vectorised transaction-level model used by the fast
backend. It describes the same behaviour given the clk edges at which control writes take effect:

  * control write 5 (enable + phase clear) at edge e: phase after e = 0; after e+k: k*F mod 2^16
  * control write 3 (start) at edge s: the integration pairs ui[3] at edges s+1+j with the phase
    after edge s+j (what the pins show just before edge s+j+1), j = 0 .. 256*2^win_shift - 1
  * control write 7 = 5 and 3 at the same edge (phase clear + start)
  * uo[1] after edge m: phase(m)[15] (dac_en=0) or the carry of the 7-bit first-order delta-sigma
    sine DAC (dac_en=1); uo[2] = phase(m)[15] ^ phase(m)[14]
  * "ui[3] at edge m" is the value the capture flop takes for edge m: the pin at the rising edge
    (adc_neg=0) or at the falling edge half a clk earlier (adc_neg=1). timing.py accounts for it.
Edge index m counts rising clk edges from 0.
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

import numpy as np

ID = 0xA2
N_WIN = 256                      # samples per window; an integration is 2^win_shift windows
WS_MAX = 8                       # win_shift >= 8 clamps to 256 windows (65,536 samples)
ACC_BITS = 21

# correlation weight magnitudes (sine_corr=1), index j = k[3] ? 7 - k[2:0] : k[2:0], k = phase[15:11]
SIN5 = np.array([2, 4, 7, 10, 12, 14, 15, 15], np.int64)
SIN5_MEAN = float(SIN5.mean())   # 9.875: mean |weight|, for normalisation to rectangular counts
# quarter-wave DAC ROM (dac_en=1), index j = phase[14] ? 15 - phase[13:10] : phase[13:10]
DAC_S = np.array([3, 9, 15, 21, 27, 33, 38, 43, 47, 51, 54, 57, 59, 61, 62, 63], np.int64)

# register addresses
A_CTRL, A_FW_LO, A_FW_HI, A_ID, A_WS, A_CFG = 0, 1, 2, 3, 4, 5
A_I0, A_Q0 = 8, 11
CFG_DAC_EN, CFG_SINE_CORR, CFG_ADC_NEG = 1, 2, 4


def n_samples(win_shift: int) -> int:
    return N_WIN << min(int(win_shift), WS_MAX)


def weight_gain(sine_corr: int) -> float:
    return SIN5_MEAN if sine_corr else 1.0


# ------------------------------------------------------------------ transaction-level model
def nco(n_edges: int, fword: int, clears: Sequence[int], enable_edge: int):
    """Phase after every edge 0..n_edges-1 and the enabled flag. `clears`: sorted edges with a
    phase clear (the first one may equal enable_edge). Before enable_edge phase is 0 (reset)."""
    m = np.arange(n_edges)
    clears = np.asarray(sorted(clears), dtype=np.int64)
    idx = np.searchsorted(clears, m, side="right") - 1
    last = np.where(idx >= 0, clears[np.maximum(idx, 0)], enable_edge)
    en = m >= enable_edge
    phase = np.where(en, ((m - last) * int(fword)) & 0xFFFF, 0).astype(np.int64)
    return phase, en


def dac_value(phase: np.ndarray) -> np.ndarray:
    """7-bit DAC value for each phase: 64 + S[j] for phase[15]=1, 63 - S[j] otherwise."""
    p = np.asarray(phase, np.int64)
    q = (p >> 10) & 15
    q = np.where((p >> 14) & 1, 15 - q, q)
    s = DAC_S[q]
    return np.where((p >> 15) & 1, 64 + s, 63 - s)


def excitation(phase: np.ndarray, en: np.ndarray, dac_en: int = 0) -> np.ndarray:
    """uo[1] after every edge. dac_en=1: carry of err + value, err starts at 0 on the enable edge
    and keeps the low 7 bits (a phase clear does not reset it), so carry = jumps of cumsum // 128."""
    if not dac_en:
        return (((phase >> 15) & 1) * en).astype(np.int8)
    v = np.where(en, dac_value(phase), 0)
    c = np.cumsum(v) >> 7
    out = np.diff(np.concatenate([[0], c]))
    return out.astype(np.int8)


def qref(phase: np.ndarray, en: np.ndarray) -> np.ndarray:
    """uo[2] after every edge."""
    return ((((phase >> 15) ^ (phase >> 14)) & 1) * en).astype(np.int8)


def weights(phase: np.ndarray, sine_corr: int):
    """(sign_i, w_i, sign_q, w_q) for samples correlated against `phase`. sign = k[4] (the ADC bit
    that adds +w), w = weight magnitude."""
    k = (np.asarray(phase, np.int64) >> 11) & 31
    kq = (k + 8) & 31

    def mag(kk):
        if not sine_corr:
            return np.ones_like(kk)
        lo = kk & 7
        return SIN5[np.where(kk & 8, 7 - lo, lo)]
    return k >> 4, mag(k), kq >> 4, mag(kq)


def contributions(ui3: np.ndarray, phase: np.ndarray, sine_corr: int):
    """Per-edge signed I/Q increments: c[m] is what edge m's sample (ui3[m], phase[m-1]) adds."""
    si, wi, sq, wq = weights(phase, sine_corr)
    a = np.asarray(ui3, np.int64)
    ci = np.zeros(len(a), np.int64)
    cq = np.zeros(len(a), np.int64)
    ci[1:] = np.where(a[1:] == si[:-1], wi[:-1], -wi[:-1])
    cq[1:] = np.where(a[1:] == sq[:-1], wq[:-1], -wq[:-1])
    return ci, cq


def integrate(ui3: np.ndarray, phase: np.ndarray, starts: Iterable[int], win_shift: int = 0,
              sine_corr: int = 0):
    """Raw (I, Q) accumulator values of each integration started (control write 3) at edge s."""
    starts = np.asarray(list(starts), dtype=np.int64)
    n = n_samples(win_shift)
    ci, cq = contributions(ui3, phase, sine_corr)
    Ci = np.concatenate([[0], np.cumsum(ci)])      # Ci[m+1] = sum of c[0..m]
    Cq = np.concatenate([[0], np.cumsum(cq)])
    # samples at edges s+1 .. s+n
    I = Ci[starts + n + 1] - Ci[starts + 1]
    Q = Cq[starts + n + 1] - Cq[starts + 1]
    lim = 1 << (ACC_BITS - 1)
    assert np.all(np.abs(I) < lim) and np.all(np.abs(Q) < lim)
    return I, Q


def decode24(b: Sequence[int]) -> int:
    v = int(b[0]) | (int(b[1]) << 8) | (int(b[2]) << 16)
    return v - (1 << 24) if v & 0x800000 else v


def _wrap(v: int, bits: int = ACC_BITS) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


# ------------------------------------------------------------------ cycle model
class ChipCycle:
    """Cycle model of project.v. step(ui_in) applies one clk period: the falling edge (where the
    negedge ADC flop takes `ui3_neg`, default ui_in[3]) and then the rising edge with ui_in being
    the input value at that edge. Returns uo_out after the rising edge (forwarded clk bit omitted).
    The accumulators have no reset in the RTL; here they start at 0 (unobservable until a start)."""

    def __init__(self):
        self.sum_i = self.sum_q = 0
        self.reset()

    def reset(self):
        self.reset_meta = self.reset_n = 0
        self.sck_sync = 0
        self.cs_sync = 7
        self.mosi_sync = 0
        self.shift_en = self.fall_en = 0
        self.bit_count = 0
        self.command_seen = 0
        self.rx_shift = 0
        self.tx_shift = 0
        self.address = 0
        self.read_mode = 0
        self.tx_load = 0
        self.adc_neg_r = 0
        self._core_reset()

    def _core_reset(self):
        self.enabled = self.busy = self.done = self.res_valid = 0
        self.fword = 0x1000
        self.phase = 0
        self.sample_count = 0
        self.win_shift = 0
        self.win_count = 0
        self.dac_en = self.sine_corr = self.adc_neg = 0
        self.dac_err = 0
        self.ref_i_o = self.ref_q_o = 0
        self.adc_q = 0
        self.phase_d = 0
        self.take = self.last_sample = self.last_win = 0

    def _idle(self):
        return (not self.busy) and (not self.take)

    def _read_data(self):
        a = self.address
        if a == 0:
            return (self.done << 2) | ((0 if self._idle() else 1) << 1) | self.enabled
        if a == 1:
            return self.fword & 0xFF
        if a == 2:
            return (self.fword >> 8) & 0xFF
        if a == 3:
            return ID
        if a == 4:
            return self.win_shift
        if a == 5:
            return (self.adc_neg << 2) | (self.sine_corr << 1) | self.dac_en
        if 8 <= a <= 13:
            v = (self.sum_i if a < 11 else self.sum_q) if self.res_valid else 0
            return ((v & 0xFFFFFF) >> (8 * ((a - 8) % 3))) & 0xFF
        return 0

    def _at_last_win(self):
        ws = min(self.win_shift, WS_MAX)
        mask = (1 << ws) - 1
        return (self.win_count & mask) == mask

    def step(self, ui_in: int, arst_n: int = 1, ui3_neg: Optional[int] = None) -> int:
        if not arst_n:
            self.reset()
            return self.uo(ui_in)
        sck, csn, mosi, adc = ui_in & 1, (ui_in >> 1) & 1, (ui_in >> 2) & 1, (ui_in >> 3) & 1
        # falling edge: negedge ADC flop (async reset by reset_n)
        if self.reset_n:
            self.adc_neg_r = adc if ui3_neg is None else int(ui3_neg) & 1
        if not self.reset_n:
            # flops held in reset by reset_n (async) this cycle; only the synchroniser advances
            self.reset_n, self.reset_meta = self.reset_meta, 1
            return self.uo(ui_in)
        # ---------- combinational values from current state
        rx_byte = ((self.rx_shift & 0x7F) << 1) | ((self.mosi_sync >> 1) & 1)
        byte_done = self.shift_en and self.bit_count == 7
        wr = byte_done and self.command_seen and not self.read_mode
        idle = self._idle()
        ctrl_wr = wr and self.address == 0
        abort = ctrl_wr and not (rx_byte & 1)
        start = bool(ctrl_wr and (rx_byte & 2) and (rx_byte & 1) and idle)
        enabled_n = (rx_byte & 1) if ctrl_wr else self.enabled
        if ctrl_wr and (rx_byte & 4) and idle:
            phase_n = 0
        elif self.enabled:
            phase_n = (self.phase + self.fword) & 0xFFFF
        else:
            phase_n = self.phase
        at_last_win = self._at_last_win()
        dac_sum = self.dac_err + int(dac_value(np.array([phase_n]))[0])
        exc_bit = (dac_sum >> 7) if self.dac_en else (phase_n >> 15) & 1
        adc_mux = self.adc_neg_r if self.adc_neg else adc
        pd = self.phase_d
        pq = (pd + 8) & 31
        sgn_i, sgn_q = pd >> 4, pq >> 4

        def mag(p):
            if not self.sine_corr:
                return 1
            lo = p & 7
            return int(SIN5[7 - lo if p & 8 else lo])
        mi, mq = mag(pd), mag(pq)
        next_i = _wrap(self.sum_i + (-mi if self.adc_q ^ sgn_i else mi))
        next_q = _wrap(self.sum_q + (-mq if self.adc_q ^ sgn_q else mq))
        at_last_sample = self.sample_count == 255
        commit_last = self.take and self.last_sample and self.last_win
        read_data = self._read_data()
        cs2 = (self.cs_sync >> 2) & 1
        # ---------- next state (non-blocking)
        s0, s1 = self.sck_sync & 1, (self.sck_sync >> 1) & 1
        c1 = (self.cs_sync >> 1) & 1
        n_sck = ((self.sck_sync << 1) | sck) & 3
        n_cs = ((self.cs_sync << 1) | csn) & 7
        n_mosi = ((self.mosi_sync << 1) | mosi) & 3
        n_shift_en = int(s0 and not s1 and not c1)
        n_fall_en = int((not s0) and s1 and not c1)
        rx_shift, address, read_mode = self.rx_shift, self.address, self.read_mode
        if self.shift_en:
            rx_shift = rx_byte & 0x7F
            if self.bit_count == 7:
                if not self.command_seen:
                    address = rx_byte & 0xF
                    read_mode = (rx_byte >> 7) & 1
                elif self.read_mode:
                    address = (self.address + 1) & 0xF
        bit_count, command_seen, tx_shift = self.bit_count, self.command_seen, self.tx_shift
        tx_load = int(self.bit_count == 0 and self.command_seen)
        if cs2:
            bit_count, command_seen, tx_shift = 0, 0, 0
        else:
            if self.shift_en:
                bit_count = (self.bit_count + 1) & 7
                if self.bit_count == 7:
                    command_seen = 1
            if self.fall_en:
                tx_shift = read_data if self.tx_load else ((self.tx_shift << 1) & 0xFF)
        enabled = int(bool(enabled_n))
        dac_err = (dac_sum & 0x7F) if (enabled and self.dac_en) else 0
        ref_i_o = exc_bit & enabled
        ref_q_o = (((phase_n >> 15) ^ (phase_n >> 14)) & 1) & enabled
        fword, win_shift = self.fword, self.win_shift
        dac_en, sine_corr, adc_neg = self.dac_en, self.sine_corr, self.adc_neg
        if wr and not self.enabled:
            if self.address == 1:
                fword = (fword & 0xFF00) | rx_byte
            if self.address == 2:
                fword = (fword & 0x00FF) | (rx_byte << 8)
            if self.address == 4:
                win_shift = rx_byte & 0xF
            if self.address == 5:
                dac_en, sine_corr, adc_neg = rx_byte & 1, (rx_byte >> 1) & 1, (rx_byte >> 2) & 1
        adc_q = adc_mux
        phase_d = (self.phase >> 11) & 31
        take = self.busy
        last_sample = int(self.busy and at_last_sample)
        last_win = int(self.busy and at_last_win)
        busy, sample_count, win_count = self.busy, self.sample_count, self.win_count
        if self.busy:
            sample_count = (self.sample_count + 1) & 0xFF
            if at_last_sample:
                if at_last_win:
                    busy = 0
                else:
                    win_count = (self.win_count + 1) & 0xFF
        done, res_valid = self.done, self.res_valid
        if commit_last and not abort:
            done, res_valid = 1, 1
        if ctrl_wr:
            if abort:
                busy, take, last_sample, last_win = 0, 0, 0, 0
            elif start:
                busy, done, sample_count, win_count = 1, 0, 0, 0
        sum_i, sum_q = self.sum_i, self.sum_q
        if start:
            sum_i = sum_q = 0
        elif self.take and not abort:
            sum_i, sum_q = next_i, next_q
        # ---------- commit
        self.sck_sync, self.cs_sync, self.mosi_sync = n_sck, n_cs, n_mosi
        self.shift_en, self.fall_en = n_shift_en, n_fall_en
        self.rx_shift, self.address, self.read_mode = rx_shift, address, read_mode
        self.bit_count, self.command_seen, self.tx_shift, self.tx_load = bit_count, command_seen, tx_shift, tx_load
        self.phase, self.enabled, self.fword, self.win_shift = phase_n, enabled, fword, win_shift
        self.dac_en, self.sine_corr, self.adc_neg, self.dac_err = dac_en, sine_corr, adc_neg, dac_err
        self.ref_i_o, self.ref_q_o = ref_i_o, ref_q_o
        self.adc_q, self.phase_d, self.take = adc_q, phase_d, take
        self.last_sample, self.last_win = last_sample, last_win
        self.busy, self.sample_count, self.win_count = busy, sample_count, win_count
        self.done, self.res_valid = done, res_valid
        self.sum_i, self.sum_q = sum_i, sum_q
        self.last_ctrl_wr = (rx_byte if ctrl_wr else None)
        return self.uo(ui_in)

    def uo(self, ui_in: int) -> int:
        csn = (ui_in >> 1) & 1
        miso = ((self.tx_shift >> 7) & 1) & (1 - csn)
        return miso | (self.ref_i_o << 1) | (self.ref_q_o << 2) | (self.busy << 3) | (self.done << 4)


# ------------------------------------------------------------------ SPI driver for ChipCycle
class SpiDriver:
    """Drives ChipCycle through its SPI pins (mode 0, SCK half period `half` clk, as test/test.py).
    `adc(m)` gives ui[3] at rising edge m, `adc_fall(m)` at the falling edge before it (default:
    the same value); `on_edge(m, uo)` sees every output. `log` (if a list) collects
    (arst_n, ui_in, ui3_fall) per clk for replay on the RTL (sim/cosim)."""

    def __init__(self, chip: ChipCycle, half: int = 8, adc=None, adc_fall=None, on_edge=None, log=None):
        self.c, self.half = chip, half
        self.adc = adc or (lambda m: 0)
        self.adc_fall = adc_fall
        self.on_edge = on_edge
        self.log = log
        self.m = 0
        self.sck, self.csn, self.mosi = 0, 1, 0
        self.arst_n = 1

    def tick(self, n: int = 1):
        uo = 0
        for _ in range(n):
            ui = self.sck | (self.csn << 1) | (self.mosi << 2) | (int(self.adc(self.m)) << 3)
            fall = int(self.adc_fall(self.m)) if self.adc_fall else (ui >> 3) & 1
            uo = self.c.step(ui, self.arst_n, fall)
            if self.log is not None:
                self.log.append((self.arst_n, ui, fall, uo))
            if self.on_edge:
                self.on_edge(self.m, uo)
            self.m += 1
        return uo

    def xfer(self, data: Sequence[int]) -> list:
        self.csn = 0
        self.tick(self.half)
        out = []
        for b in data:
            r = 0
            for i in range(7, -1, -1):
                self.mosi = (b >> i) & 1
                uo = self.tick(self.half)
                r = (r << 1) | (uo & 1)
                self.sck = 1
                self.tick(self.half)
                self.sck = 0
            out.append(r)
        self.tick(self.half)
        self.csn = 1
        self.tick(self.half)
        return out

    def write(self, addr: int, val: int):
        self.xfer([addr & 0xF, val & 0xFF])

    def read(self, addr: int, n: int = 1) -> list:
        return self.xfer([0x80 | (addr & 0xF)] + [0] * n)[1:]

    def result(self):
        b = self.read(A_I0, 6)
        return decode24(b[:3]), decode24(b[3:])
