# SPDX-FileCopyrightText: © 2026 Erik
# SPDX-License-Identifier: Apache-2.0
#
# Pin-level cocotb test for tt_um_widdakay_lockin_impedance (v2). Uses only top-level ports, so
# the exact same test runs on RTL (make) and gate-level netlist (make GATES=yes).

import math
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

SCK, CSN, MOSI, ADC = 0, 1, 2, 3


class Pins:
    """Single writer for ui_in: SPI state + ADC stimulus."""

    def __init__(self, dut):
        self.dut = dut
        self.sck = 0
        self.csn = 1
        self.mosi = 0
        self.adc_mode = "zero"  # zero | one | follow_i | h3_ds | alt_edge
        self.h3_phase = 0
        self.h3_fword = 0x0800
        self.h3_err = 0

    def uo(self, bit):
        try:
            return (int(self.dut.uo_out.value) >> bit) & 1
        except ValueError:  # X/Z
            return 0

    def apply(self, adc):
        self.dut.ui_in.value = (
            (self.sck << SCK) | (self.csn << CSN) | (self.mosi << MOSI) | (adc << ADC)
        )

    async def driver(self):
        while True:
            await FallingEdge(self.dut.clk)
            if self.adc_mode == "alt_edge":
                # Drive 1 well before negedge (already at negedge -> set 0 right after
                # negedge for next posedge, and 1 right after posedge for next negedge).
                await Timer(2, unit="us")
                self.apply(0)  # stable 0 at upcoming posedge
                await RisingEdge(self.dut.clk)
                await Timer(2, unit="us")
                self.apply(1)  # stable 1 at upcoming negedge
                continue

            if self.adc_mode == "zero":
                adc = 0
            elif self.adc_mode == "one":
                adc = 1
            elif self.adc_mode == "follow_i":
                adc = self.uo(1)
            elif self.adc_mode == "h3_ds":
                # 1st-order DS modulator at 3x excitation frequency
                theta = 2.0 * math.pi * 3.0 * self.h3_phase / 65536.0
                val = int(round(128 + 120 * math.sin(theta)))
                s = self.h3_err + val
                adc = 1 if s >= 256 else 0
                self.h3_err = s & 0xFF
                self.h3_phase = (self.h3_phase + self.h3_fword) & 0xFFFF
            else:
                adc = 0
            self.apply(adc)


async def wait_neg(dut, n):
    for _ in range(n):
        await FallingEdge(dut.clk)


async def spi_byte(dut, pins, data):
    result = 0
    for b in range(7, -1, -1):
        pins.mosi = (data >> b) & 1
        await wait_neg(dut, 8)
        pins.sck = 1
        await wait_neg(dut, 8)
        result = (result << 1) | pins.uo(0)
        pins.sck = 0
    return result


async def spi_transaction(dut, pins, command, data):
    pins.csn = 0
    await wait_neg(dut, 9)
    await spi_byte(dut, pins, command)
    result = await spi_byte(dut, pins, data)
    await wait_neg(dut, 9)
    pins.csn = 1
    await wait_neg(dut, 9)
    return result


async def spi_burst_read(dut, pins, start_addr, nbytes):
    pins.csn = 0
    await wait_neg(dut, 9)
    await spi_byte(dut, pins, 0x80 | (start_addr & 0x0F))
    out = [await spi_byte(dut, pins, 0) for _ in range(nbytes)]
    await wait_neg(dut, 9)
    pins.csn = 1
    await wait_neg(dut, 9)
    return out


async def wr(dut, pins, addr, data):
    await spi_transaction(dut, pins, addr & 0x0F, data)


async def rd(dut, pins, addr):
    return await spi_transaction(dut, pins, 0x80 | (addr & 0x0F), 0)


def s24(b0, b1, b2):
    v = b0 | (b1 << 8) | (b2 << 16)
    return v - 0x1000000 if v & 0x800000 else v


async def measure(dut, pins, start_cmd=3, max_wait=8000):
    """Start integration, wait for uo[4] ready, burst-read 6 bytes (I24, Q24)."""
    await wr(dut, pins, 0, start_cmd)
    for _ in range(max_wait):
        await RisingEdge(dut.clk)
        if pins.uo(4):
            break
    else:
        assert False, "Result ready (uo[4]) never asserted"
    b = await spi_burst_read(dut, pins, 8, 6)
    return s24(b[0], b[1], b[2]), s24(b[3], b[4], b[5])


@cocotb.test()
async def test_project(dut):
    dut._log.info("Start SFE1 tiny v2 test")
    clock = Clock(dut.clk, 10, unit="us")
    cocotb.start_soon(clock.start())

    pins = Pins(dut)
    dut.ena.value = 1
    dut.ui_in.value = 1 << CSN
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    cocotb.start_soon(pins.driver())
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)

    assert int(dut.uio_oe.value) == 0, "uio_oe must be 0"
    assert int(dut.uio_out.value) == 0, "uio_out must be 0"

    # 1. Defaults & reset result masking (res_valid == 0 -> addr 8..13 == 0)
    assert await rd(dut, pins, 3) == 0xA2, "ID register must be 0xA2"
    assert await rd(dut, pins, 1) == 0x00, "default FWORD low"
    assert await rd(dut, pins, 2) == 0x10, "default FWORD high"
    assert await rd(dut, pins, 4) == 0x00, "default WIN_SHIFT"
    assert await rd(dut, pins, 5) == 0x00, "default CFG"
    assert await spi_burst_read(dut, pins, 8, 6) == [0] * 6, "results must read 0 after reset"

    # 2. FWORD = 0 DC test (1 window = 256 samples) with burst readout
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x00)
    await wr(dut, pins, 4, 0x00)  # 1 window
    await wr(dut, pins, 5, 0x00)  # square, rect, posedge
    await wr(dut, pins, 0, 5)     # clear phase + enable

    pins.adc_mode = "zero"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0, 1w, ADC=0: I={i} Q={q}")
    assert (i, q) == (256, 256)

    pins.adc_mode = "one"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0, 1w, ADC=1: I={i} Q={q}")
    assert (i, q) == (-256, -256)

    # 3. Multi-window accumulation: 4 windows = 1024 samples, FWORD=0x1000
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x10)
    await wr(dut, pins, 4, 0x02)  # 2^2 = 4 windows = 1024 samples
    await wr(dut, pins, 0, 5)

    pins.adc_mode = "follow_i"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0x1000, 4w (1024 samp), ADC=I ref: I={i} Q={q}")
    assert (i, q) == (1024, 0)

    # Config writes must be locked while enabled
    await wr(dut, pins, 2, 0x55)
    await wr(dut, pins, 4, 0x07)
    await wr(dut, pins, 5, 0x07)
    assert await rd(dut, pins, 2) == 0x10, "FWORD locked while enabled"
    assert await rd(dut, pins, 4) == 0x02, "WIN_SHIFT locked while enabled"
    assert await rd(dut, pins, 5) == 0x00, "CFG locked while enabled"

    # 4. 5-bit weighted-sine correlation: H1 gain vs H3 rejection + high-freq FWORD=0x4000
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x08)  # FWORD=0x0800 (32 samples/period, 8 periods/win)
    await wr(dut, pins, 4, 0x00)  # 1 window = 256 samples
    await wr(dut, pins, 5, 0x02)  # sine_corr=1, dac_en=0, adc_neg=0
    await wr(dut, pins, 0, 5)

    pins.adc_mode = "follow_i"
    i_h1, q_h1 = await measure(dut, pins)
    # 256 * avg([2,4,7,10,12,14,15,15]) = 256 * 9.875 = 2528
    dut._log.info(f"5-bit sine corr H1 (square input): I={i_h1} Q={q_h1}")
    assert (i_h1, q_h1) == (2528, 0)

    pins.adc_mode = "h3_ds"
    pins.h3_phase = 0
    pins.h3_err = 0
    i_h3, q_h3 = await measure(dut, pins)
    h3_mag = math.hypot(i_h3, q_h3)
    dut._log.info(f"5-bit sine corr H3 (3f DS input): I={i_h3} Q={q_h3} (|H3|={h3_mag:.1f})")
    assert h3_mag < 80, f"Expected strong H3 suppression, got |H3|={h3_mag}"

    # High-frequency FWORD=0x4000 (clk/4) with sine_corr=1
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x40)  # FWORD=0x4000
    await wr(dut, pins, 5, 0x02)  # sine_corr=1, square bypass
    await wr(dut, pins, 0, 5)
    pins.adc_mode = "follow_i"
    i_hf, q_hf = await measure(dut, pins)
    dut._log.info(f"High-freq FWORD=0x4000 with sine_corr=1: I={i_hf} Q={q_hf}")
    assert i_hf > 1000, "High-freq correlation must remain active"

    # 5. Dual-mode 7-bit DS Sine-DAC on uo[1] + loopback coherence check
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x04)  # FWORD=0x0400 (64 samples/period)
    await wr(dut, pins, 4, 0x01)  # 2 windows = 512 samples (8 full periods)
    await wr(dut, pins, 5, 0x03)  # dac_en=1, sine_corr=1
    await wr(dut, pins, 0, 5)
    ones = 0
    for _ in range(512):
        await RisingEdge(dut.clk)
        ones += pins.uo(1)
    dut._log.info(f"DS Sine-DAC 8 periods DC balance: {ones}/512")
    assert 240 <= ones <= 272, f"DS Sine-DAC DC off-center: {ones}/512"

    # Feed DS Sine-DAC output uo[1] back into ui[3]: must correlate positively in-phase!
    pins.adc_mode = "follow_i"
    i_dac, q_dac = await measure(dut, pins)
    dut._log.info(f"DS Sine-DAC loopback (512 samp, sine_corr=1): I={i_dac} Q={q_dac}")
    assert i_dac > 2500 and abs(q_dac) < 400, f"Unexpected DAC loopback: I={i_dac} Q={q_dac}"

    # 6. Selectable posedge vs negedge ADC capture (CFG.adc_neg)
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x00)  # FWORD=0 (ref=0)
    await wr(dut, pins, 4, 0x00)  # 1 window = 256 samples
    pins.adc_mode = "alt_edge"    # 0 at posedge, 1 at negedge

    await wr(dut, pins, 5, 0x00)  # adc_neg=0 (posedge -> sees 0 -> +256)
    await wr(dut, pins, 0, 5)
    i_pos, _ = await measure(dut, pins)

    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 5, 0x04)  # adc_neg=1 (negedge -> sees 1 -> -256)
    await wr(dut, pins, 0, 5)
    i_neg, _ = await measure(dut, pins)
    dut._log.info(f"ADC capture edge select: posedge I={i_pos}, negedge I={i_neg}")
    assert i_pos == 256 and i_neg == -256

    # 7. Deselect (ena=0) clears outputs and resets registers/results
    dut.ena.value = 0
    await ClockCycles(dut.clk, 4)
    assert (int(dut.uo_out.value) & 0x1F) == 0, "uo[4:0] must clear immediately on ena=0"
    dut.ena.value = 1
    await ClockCycles(dut.clk, 6)
    pins.adc_mode = "zero"
    assert await rd(dut, pins, 1) == 0x00 and await rd(dut, pins, 2) == 0x10
    assert await spi_burst_read(dut, pins, 8, 6) == [0] * 6

    # 8. Abort on the final accumulator update of a 512-sample integration.
    # Identical write frames commit 16 * 16 + 3 * 9 clocks apart with no extra gap.
    # Allow 512 capture clocks plus one accumulator clock from start to abort.
    await wr(dut, pins, 4, 1)
    await wr(dut, pins, 0, 3)
    await wait_neg(dut, 513 - (16 * 16 + 3 * 9))
    await wr(dut, pins, 0, 0)
    assert pins.uo(4) == 0, "An aborted result must not assert ready"
    assert await rd(dut, pins, 0) == 0, "An aborted result must leave CTRL idle"
    assert await spi_burst_read(dut, pins, 8, 6) == [0] * 6, "First result must stay masked"

    dut._log.info("PASS")
