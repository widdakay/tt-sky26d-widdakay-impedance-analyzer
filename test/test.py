# SPDX-FileCopyrightText: © 2026 Erik
# SPDX-License-Identifier: Apache-2.0
#
# Pin-level cocotb test for tt_um_widdakay_lockin_impedance. Uses only top-level ports, so the
# same test runs on RTL (make) and on the gate-level netlist (make GATES=yes).

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

SCK, CSN, MOSI, ADC = 0, 1, 2, 3


class Pins:
    """Single writer for ui_in: SPI state + ADC mode, applied on each falling edge."""

    def __init__(self, dut):
        self.dut = dut
        self.sck = 0
        self.csn = 1
        self.mosi = 0
        self.adc_mode = "zero"  # zero | one | follow_i

    def uo(self, bit):
        try:
            return (int(self.dut.uo_out.value) >> bit) & 1
        except ValueError:  # X/Z
            return 0

    async def driver(self):
        while True:
            await FallingEdge(self.dut.clk)
            if self.adc_mode == "zero":
                adc = 0
            elif self.adc_mode == "one":
                adc = 1
            else:  # follow_i: ADC bit equals the I reference present before the next edge
                adc = self.uo(1)
            self.dut.ui_in.value = (
                (self.sck << SCK) | (self.csn << CSN) | (self.mosi << MOSI) | (adc << ADC)
            )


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


async def wr(dut, pins, addr, data):
    await spi_transaction(dut, pins, addr & 0x0F, data)


async def rd(dut, pins, addr):
    return await spi_transaction(dut, pins, 0x80 | (addr & 0x0F), 0)


def s16(lo, hi):
    v = (hi << 8) | lo
    return v - 0x10000 if v & 0x8000 else v


async def measure(dut, pins):
    """Start a window with excitation already enabled, wait for ready, return (I, Q)."""
    await wr(dut, pins, 0, 3)
    for _ in range(4000):
        await RisingEdge(dut.clk)
        if pins.uo(4):
            break
    else:
        assert False, "Result ready (uo[4]) never asserted"
    regs = [await rd(dut, pins, a) for a in (4, 5, 6, 7)]
    return s16(regs[0], regs[1]), s16(regs[2], regs[3])


@cocotb.test()
async def test_project(dut):
    dut._log.info("Start")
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

    assert await rd(dut, pins, 3) == 0xA1, "ID register"
    assert await rd(dut, pins, 1) == 0x00, "default FWORD low"
    assert await rd(dut, pins, 2) == 0x10, "default FWORD high"

    # FWORD = 0: I and Q references are constant 0.
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x00)
    await wr(dut, pins, 0, 5)  # clear phase + enable

    pins.adc_mode = "zero"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0, ADC=0: I={i} Q={q}")
    assert (i, q) == (256, 256)

    pins.adc_mode = "one"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0, ADC=1: I={i} Q={q}")
    assert (i, q) == (-256, -256)

    # FWORD = 0x1000 (clk/16): 256-sample window = 16 whole periods.
    await wr(dut, pins, 0, 0)
    await wr(dut, pins, 1, 0x00)
    await wr(dut, pins, 2, 0x10)
    assert await rd(dut, pins, 2) == 0x10
    await wr(dut, pins, 0, 5)

    pins.adc_mode = "follow_i"
    i, q = await measure(dut, pins)
    dut._log.info(f"FWORD=0x1000, ADC=I ref: I={i} Q={q}")
    assert (i, q) == (256, 0)

    # Frequency writes are locked while excitation is enabled.
    await wr(dut, pins, 2, 0x55)
    assert await rd(dut, pins, 2) == 0x10, "FWORD must be locked while enabled"

    await wr(dut, pins, 0, 0)
    dut._log.info("PASS")
