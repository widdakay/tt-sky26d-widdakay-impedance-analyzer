# Validation

Local results from the November 30, 2026 build of `tt_um_widdakay_lockin_impedance`
include the fix for an SPI abort coinciding with the final accumulator update.
Tiny Tapeout CI rebuilds the design and runs the shuttle precheck.

## Implementation (TTSKY26d toolchain)

`make harden`: tt-support-tools `41dbb51`, LibreLane 3.0.14 (`--dockerized`,
`ghcr.io/librelane/librelane:3.0.14`), sky130 PDK
`8afc8346a57fe1ab7934ba5a6056ea8b43078e71`, `src/config.json` plus the keys
tt-support-tools adds for sky130A 1×1 (die 161 × 111.52 µm, `tt_block_1x1_pg.def`,
VPWR/VGND, routing up to met4).

| Check | Result |
|---|---:|
| Standard-cell area / utilization | 13,291.5 µm² / 80.6% |
| Magic DRC, routing DRC, illegal overlap, LVS, antenna | 0 / 0 / 0 / 0 / 0 |
| Setup / hold violations (9 corners) | 0 / 0 |
| Worst setup slack | +13.75 ns (reg-to-reg +21.15 ns) |
| Worst hold slack | +0.107 ns (includes 0.25 ns clock uncertainty) |
| Max-slew / max-cap violations (9 corners) | 0 / 0 |
| Max-fanout (default limit 10) | 1: clock-tree root (count only; its slew passes) |
| Delay-type cells in netlist | 0 |
| Sequential cells | 156 (109 `dfrtp`, 4 `dfstp`, 42 `dfxtp`, 1 `dfbbn_2`) |
| Repair buffers | 199 timing repair, including 144 hold; 61 clock buffers |
| `tools/precheck_lite.py` (geometry/pin subset) | 0 failures |

OpenROAD reports two floating nets during post-placement repair. The final
disconnected-pin and LVS checks pass.

The negedge ADC capture flop is a hand-instantiated `sky130_fd_sc_hd__dfbbn_2` under
`` `ifdef SYNTHESIS `` (an RTL `negedge` flop would map to `dfrtn_1`, which is in the
sky130 no-synth list). `make synth` loads the liberty as blackboxes for this reason.

### Configuration deltas from the template

`CLOCK_PERIOD` 50 and `PL_TARGET_DENSITY_PCT` 78 (v2 sits at 80% utilization;
placement does not converge at the template's 60). Below the "DO NOT CHANGE" line:

| Key | Value | Why |
|---|---|---|
| `CTS_SINK_CLUSTERING_SIZE` | 8 | Clock-tree slew at the slow corner |
| `DESIGN_REPAIR_MAX_SLEW_PCT` | 20 | Repair slew with margin before routing |
| `RUN_POST_GRT_DESIGN_REPAIR` | true | Second repair pass on routed parasitics |
| `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` | 20 | Margin for that pass |
| `RSZ_CORNERS` | `max_ss_100C_1v60`, `min_ff_n40C_1v95` | Repair at the extreme RC/PVT corners, which are the ones that failed |
| `EXTRA_EXCLUDED_CELLS` | `dly*`, `clkdlybuf4s*`, `buf_1`, `clkbuf_1` | With template defaults this toolchain used weak delay cells as fanout buffers (66–127 slow-corner slew violations) |

Together these close all 9 corners with zero slew/cap violations, without tripping
OpenROAD's pre-GRT high-margin slew-buffering loop. v1 used slew 40% and the `nom_*`
corners; at v2 density those left violations.

## Functional verification

| Bench | What it covers | RTL | Gate |
|---|---|:-:|:-:|
| `test/` (cocotb, TT CI) | ID/defaults, locks, burst read, DC and clk/16 windows, multi-window, sine weights, DS DAC, negedge capture, abort on the final update | PASS | PASS |
| `verif/tb_selfcheck.v` | White box: 66 exact integrations (all 8 CFG modes, 1..256 windows, ±983,040 extreme), own DS-DAC model every clk, NCO, single/burst SPI, locks, partial frames, busy-ignore, abort, stop, reset, deselect | PASS | — |
| `verif/tb_gate.v` | Pin only: single/burst SPI, rectangular windows (256/512, ±256, random), sine weights at F=0, DS DAC density, negedge sign flip, deselect, forwarded clock | — | PASS |
| `verif/tb_spec.v` | Independent bench written from `docs/info.md`, own NCO/DAC/weight model; ~490 integrations per seed across every CFG and WIN_SHIFT, bit-exact DS DAC sequence, burst reads at every start address, start/clear-while-busy, abort, reset safety, SPI at timing limits | PASS (5 seeds × 300) | PASS (seed 1 × 60) |
| `verif/mutate.py` | 18 deliberate RTL bugs against `tb_spec.v` | 18/18 caught | — |

v1's m5 (phase clear while busy) was only reachable faster than the documented SPI
timing. With `WIN_SHIFT ≥ 1` an integration outlasts an SPI frame, so v2 tests it in
spec and catches it there.

Verilator `-Wall` lint is clean apart from the disabled filename warning, which
is needed because the TT template names the source `project.v`. Gate-level
simulation is functional and zero-delay (no SDF).

## Not yet covered

- The shuttle precheck runs the KLayout FEOL, BEOL, off-grid, pin-label, and nwell decks in GitHub Actions.
- Timing uses LibreLane's generic SDC. The forwarded clock → external modulator →
  `ui[3]` round trip, SPI timing, and harness insertion delay need a budget against
  the real test board (`CFG.adc_neg` gives a half-clock choice of capture edge).
- The DS DAC's analog quality after an RC filter is not simulated here; see the
  board simulator (`sim/`) for whole-system results.
- Analog noise, amplitude accuracy, power, and sensor sensitivity have not been
  simulated or measured. No silicon results exist.

## Chip model and spectra (board simulator)

`sim/afe/chip.py` is a cycle model of `src/project.v`. `sim/cosim/run.py` replays its pin
stimulus on the RTL in Icarus and compares `uo_out[4:0]` after every clk. The stimulus
mixes random SPI traffic, all CFG and WIN_SHIFT values, aborts, writes while locked,
resets, and independent `ui[3]` values at the rising and falling edges. A directed
sweep puts an abort write on each edge from −3 to +3 around the final accumulator
update. Result: identical on 4 seeds (about 1.1 M cycles). Each of 5 deliberate model
bugs (a weight, a DAC ROM entry, the negedge path, burst increment, the abort fix) is
caught.

Spectrum of the `dac_en=1` bit stream from the bit-exact model (relative to the
fundamental, before any filter; `python3 -m sim.dac_spectrum`):

| Updates per period | H3 | H5 | Worst spur below 10f |
|---|---:|---:|---:|
| ≥ 655 (FWORD 1..100) | −43 dB | −59 to −71 dB | −43 dB |
| 171 to 512 (FWORD 128..383) | −39 to −45 dB | −38 to −66 dB | −30 to −42 dB |
| 128 (FWORD 512) | −37 dB | −36 dB | −27 dB |
| 64 to 102 (FWORD 640..1024) | −38 to −43 dB | −36 to −67 dB | −20 to −32 dB |

The −43 dB H3 floor is rounding in the 6-bit ROM. Higher spurs are idle tones of the
first-order loop and fall at multiples of `clk / NCO period`, not of f. Over an
integration of whole NCO periods those tones are orthogonal to the reference. With
`sine_corr=1` the drive's H3 is weighted by a further −53.7 dB. The fundamental
is 0.498 of the logic swing (a square gives 4/π × 0.5 = 0.637).
