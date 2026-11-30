# Validation

Applies to `src/project.v` (v2), top `tt_um_widdakay_lockin_impedance`. This is local
evidence; Tiny Tapeout CI rebuilds and re-checks everything from source. Results
below were produced on 2026-11-30.

## Implementation (TTSKY26d toolchain)

`make harden`: tt-support-tools `41dbb51`, LibreLane 3.0.14 (`--dockerized`,
`ghcr.io/librelane/librelane:3.0.14`), sky130 PDK
`8afc8346a57fe1ab7934ba5a6056ea8b43078e71`, `src/config.json` plus the keys
tt-support-tools adds for sky130A 1×1 (die 161 × 111.52 µm, `tt_block_1x1_pg.def`,
VPWR/VGND, routing up to met4). The result is identical to the upstream SFE1 v2
build of the same RTL under its old module name.

| Check | Result |
|---|---:|
| Standard-cell area / utilization | 13,241.4 µm² / 80.3% |
| Magic DRC, routing DRC, illegal overlap, LVS, antenna | 0 / 0 / 0 / 0 / 0 |
| Setup / hold violations (9 corners) | 0 / 0 |
| Worst setup slack | +13.74 ns (forwarded-clock output; reg-to-reg +20.68 ns) |
| Worst hold slack | +0.104 ns (includes 0.25 ns clock uncertainty) |
| Max-slew / max-cap violations (9 corners) | 0 / 0 |
| Max-fanout (default limit 10) | 1: clock-tree root (count only; its slew passes) |
| Delay-type cells in netlist | 0 |
| Sequential cells | 156 (109 `dfrtp`, 4 `dfstp`, 42 `dfxtp`, 1 `dfbbn_2`) |
| Repair buffers | 142 hold, 52 other timing/slew repair; 60 clock buffers |
| `tools/precheck_lite.py` (geometry/pin subset) | 0 failures |

Area breakdown: combinational logic 6,793 µm², 156 flops 3,897 µm², clock tree 1,181 µm²,
repair buffers 991 µm². `make synth` (Yosys alone, TT corner, before placement/repair)
reports 8,237 µm². OpenROAD reports 2 floating nets during post-GPL repair (no
LVS or connectivity impact).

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
| `test/` (cocotb, TT CI) | ID/defaults, locks, burst read, DC and clk/16 windows, multi-window, sine weights, DS DAC, negedge capture | PASS | PASS |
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

- TT precheck KLayout FEOL/BEOL/off-grid/pin-label/nwell decks: these run in CI only.
- Timing uses LibreLane's generic SDC. The forwarded clock → external modulator →
  `ui[3]` round trip, SPI timing, and harness insertion delay need a budget against
  the real test board (`CFG.adc_neg` gives a half-clock choice of capture edge).
- The harmonic-suppression figures for the sine weights and the DS DAC's analog
  quality after an RC filter are analytical, not simulated here.
- Analog noise, amplitude accuracy, power, and sensor sensitivity have not been
  simulated or measured. No silicon results exist.
