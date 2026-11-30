"""Bit-exact models of src/project.v (tt_um_widdakay_lockin_impedance).

ChipCycle: clock-cycle model of every flop (SPI included), for equivalence against the RTL.
nco_refs / windows: vectorised transaction-level model used by the fast backend. It describes the
same behaviour given the clk edges at which control writes take effect:

  * control write 5 (enable + phase clear) at edge e: phase after e = 0; after e+k: k*F mod 2^16
  * control write 3 (start) at edge s: window pairs ui[3] at edges s+1+j with uo[1]/uo[2] as set
    by edge s+j, j = 0..255 ("levels present just before the same edge", docs/info.md)
  * control write 7 = 5 and 3 at the same edge (phase clear + start)
  * uo[1] after edge m = phase(m)[15], uo[2] = phase(m)[15] ^ phase(m)[14]
Edge index m counts rising clk edges from 0.
"""
from __future__ import annotations

from typing import Iterable, List, Sequence

import numpy as np

ID = 0xA1
N_WIN = 256


def nco_refs(n_edges: int, fword: int, clears: Sequence[int], enable_edge: int):
    """uo[1], uo[2] after every edge 0..n_edges-1. `clears`: sorted edges with phase clear
    (the first one may equal enable_edge). Before enable_edge both pins are 0."""
    m = np.arange(n_edges)
    clears = np.asarray(sorted(clears), dtype=np.int64)
    idx = np.searchsorted(clears, m, side="right") - 1
    last = np.where(idx >= 0, clears[np.maximum(idx, 0)], enable_edge)
    phase = ((m - last) * int(fword)) & 0xFFFF
    en = m >= enable_edge
    ri = ((phase >> 15) & 1).astype(np.int8) * en
    rq = (((phase >> 15) ^ (phase >> 14)) & 1).astype(np.int8) * en
    return ri.astype(np.int8), rq.astype(np.int8), phase


def windows(ui3: np.ndarray, ri: np.ndarray, rq: np.ndarray, starts: Iterable[int]):
    """(I, Q) of each window started at edge s: sum of +1 (equal) / -1 (different)."""
    starts = np.asarray(list(starts), dtype=np.int64)
    j = np.arange(N_WIN)
    a = ui3[starts[:, None] + 1 + j[None, :]].astype(np.int8)
    bi = ri[starts[:, None] + j[None, :]]
    bq = rq[starts[:, None] + j[None, :]]
    I = np.where(a == bi, 1, -1).sum(axis=1)
    Q = np.where(a == bq, 1, -1).sum(axis=1)
    return I.astype(np.int64), Q.astype(np.int64)


def _s10(v):
    v &= 0x3FF
    return v - 0x400 if v & 0x200 else v


class ChipCycle:
    """Cycle model of project.v. step(ui_in) applies one rising clk edge with ui_in being the
    input value at that edge, and returns uo_out after the edge (forwarded clk bit omitted)."""

    def __init__(self):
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
        self._core_reset()
        self.in_reset = True

    def _core_reset(self):
        self.enabled = self.busy = self.done = 0
        self.fword = 0x1000
        self.phase = 0
        self.sample_count = 0
        self.sum_i = self.sum_q = self.result_i = self.result_q = 0
        self.ref_i_o = self.ref_q_o = 0
        self.adc_q = self.ref_i_d = self.ref_q_d = self.take = self.last = 0

    def _read_data(self):
        a = self.address
        idle = (not self.busy) and (not self.take)
        if a == 0:
            return (self.done << 2) | ((0 if idle else 1) << 1) | self.enabled
        if a == 1:
            return self.fword & 0xFF
        if a == 2:
            return (self.fword >> 8) & 0xFF
        if a == 3:
            return ID
        if a == 4:
            return self.result_i & 0xFF
        if a == 5:
            return (0xFC if self.result_i & 0x200 else 0) | ((self.result_i >> 8) & 3)
        if a == 6:
            return self.result_q & 0xFF
        if a == 7:
            return (0xFC if self.result_q & 0x200 else 0) | ((self.result_q >> 8) & 3)
        return 0

    def step(self, ui_in: int, arst_n: int = 1) -> int:
        if not arst_n:
            self.reset()
            return self.uo(ui_in)
        sck, csn, mosi, adc = ui_in & 1, (ui_in >> 1) & 1, (ui_in >> 2) & 1, (ui_in >> 3) & 1
        if not self.reset_n:
            # flops held in reset by reset_n (async) this cycle; only the synchroniser advances
            self.reset_n, self.reset_meta = self.reset_meta, 1
            return self.uo(ui_in)
        # ---------- combinational values from current state
        rx_byte = ((self.rx_shift & 0x7F) << 1) | ((self.mosi_sync >> 1) & 1)
        byte_done = self.shift_en and self.bit_count == 7
        wr = byte_done and self.command_seen and not self.read_mode
        idle = (not self.busy) and (not self.take)
        nxt_i = _s10(self.sum_i + (-1 if (self.adc_q ^ self.ref_i_d) else 1))
        nxt_q = _s10(self.sum_q + (-1 if (self.adc_q ^ self.ref_q_d) else 1))
        ctrl_wr = wr and self.address == 0
        abort = ctrl_wr and not (rx_byte & 1)
        start = ctrl_wr and (rx_byte & 2) and (rx_byte & 1) and idle
        enabled_n = (rx_byte & 1) if ctrl_wr else self.enabled
        if ctrl_wr and (rx_byte & 4) and idle:
            phase_n = 0
        elif self.enabled:
            phase_n = (self.phase + self.fword) & 0xFFFF
        else:
            phase_n = self.phase
        read_data = self._read_data()
        cs2 = (self.cs_sync >> 2) & 1
        # ---------- next state (non-blocking)
        n = {}
        n["sck_sync"] = ((self.sck_sync << 1) | sck) & 3
        n["cs_sync"] = ((self.cs_sync << 1) | csn) & 7
        n["mosi_sync"] = ((self.mosi_sync << 1) | mosi) & 3
        s0, s1 = self.sck_sync & 1, (self.sck_sync >> 1) & 1
        c1 = (self.cs_sync >> 1) & 1
        n["shift_en"] = int(s0 and not s1 and not c1)
        n["fall_en"] = int((not s0) and s1 and not c1)
        rx_shift, address, read_mode = self.rx_shift, self.address, self.read_mode
        if self.shift_en:
            rx_shift = rx_byte & 0x7F
            if self.bit_count == 7 and not self.command_seen:
                address = rx_byte & 0xF
                read_mode = (rx_byte >> 7) & 1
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
        phase = phase_n
        enabled = int(bool(enabled_n))
        ref_i_o = ((phase_n >> 15) & 1) & enabled
        ref_q_o = (((phase_n >> 15) ^ (phase_n >> 14)) & 1) & enabled
        fword = self.fword
        if wr and not self.enabled:
            if self.address == 1:
                fword = (fword & 0xFF00) | rx_byte
            if self.address == 2:
                fword = (fword & 0x00FF) | (rx_byte << 8)
        adc_q, ref_i_d, ref_q_d = adc, self.ref_i_o, self.ref_q_o
        take = self.busy
        last = int(self.busy and self.sample_count == 255)
        busy, sample_count = self.busy, self.sample_count
        if self.busy:
            sample_count = (self.sample_count + 1) & 0xFF
            if self.sample_count == 255:
                busy = 0
        sum_i, sum_q, result_i, result_q, done = self.sum_i, self.sum_q, self.result_i, self.result_q, self.done
        if self.take:
            sum_i, sum_q = nxt_i, nxt_q
            if self.last:
                result_i, result_q, done = nxt_i, nxt_q, 1
        if ctrl_wr:
            if abort:
                busy, take, last = 0, 0, 0
                if self.take:
                    sum_i, sum_q = self.sum_i, self.sum_q
                    result_i, result_q, done = self.result_i, self.result_q, self.done
            if start:
                busy, done, sample_count = 1, 0, 0
                sum_i, sum_q = 0, 0
        # ---------- commit
        self.sck_sync, self.cs_sync, self.mosi_sync = n["sck_sync"], n["cs_sync"], n["mosi_sync"]
        self.shift_en, self.fall_en = n["shift_en"], n["fall_en"]
        self.rx_shift, self.address, self.read_mode = rx_shift, address, read_mode
        self.bit_count, self.command_seen, self.tx_shift, self.tx_load = bit_count, command_seen, tx_shift, tx_load
        self.phase, self.enabled, self.ref_i_o, self.ref_q_o, self.fword = phase, enabled, ref_i_o, ref_q_o, fword
        self.adc_q, self.ref_i_d, self.ref_q_d, self.take, self.last = adc_q, ref_i_d, ref_q_d, take, last
        self.busy, self.sample_count = busy, sample_count
        self.sum_i, self.sum_q, self.result_i, self.result_q, self.done = sum_i, sum_q, result_i, result_q, done
        self.last_ctrl_wr = (rx_byte if ctrl_wr else None)
        return self.uo(ui_in)

    def uo(self, ui_in: int) -> int:
        csn = (ui_in >> 1) & 1
        miso = ((self.tx_shift >> 7) & 1) & (1 - csn)
        return miso | (self.ref_i_o << 1) | (self.ref_q_o << 2) | (self.busy << 3) | (self.done << 4)
