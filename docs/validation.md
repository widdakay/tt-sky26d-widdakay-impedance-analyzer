# Validation

Applies to `src/project.v`, top `tt_um_widdakay_lockin_impedance`. This is local
evidence; Tiny Tapeout CI rebuilds and re-checks everything from source.

## Implementation (TTSKY26d toolchain)

LibreLane 3.0.14 (`--dockerized`, `ghcr.io/librelane/librelane:3.0.14`), sky130 PDK
`8afc8346a57fe1ab7934ba5a6056ea8b43078e71`, `src/config.json` plus the keys
tt-support-tools adds for sky130A 1×1 (die 161 × 111.52 µm, `tt_block_1x1_pg.def`,
VPWR/VGND, routing up to met4).

| Check | Result |
|---|---:|
| Standard-cell area / utilization | 8939.8 µm² / 54.2% |
| Magic DRC, routing DRC, LVS, antenna | 0 / 0 / 0 / 0 |
| Setup / hold violations (9 corners) | 0 / 0 |
| Worst setup slack | +13.78 ns (forwarded-clock output vs 10 ns output delay; reg-to-reg much larger) |
| Worst hold slack | +0.108 ns (includes 0.25 ns clock uncertainty) |
| Max-slew / max-cap violations | 0 / 0 |
| Max-fanout (default limit 10) | 1: clock-tree root, 16 sinks (count only; its slew passes) |
| Delay-type cells in netlist | 0 |
| Repair buffers | 31 `buf_2` fanout, 155 `clkbuf_2` hold, 6 `buf_2` input, 3 max-cap, 1 wire |

Area breakdown: logic 3870 µm², 126 flops 3311 µm² (all async-reset `dfrtp_2`),
hold buffers 776 µm², clock tree 425 µm², other buffers 205 µm², tie cells 71 µm².
Yosys alone (`make synth`, TT corner, before placement/repair) reports about 5.9k µm².

### Configuration deltas from the template

`CLOCK_PERIOD` 50, and below the "DO NOT CHANGE" line `CTS_SINK_CLUSTERING_SIZE` 8,
`DESIGN_REPAIR_MAX_SLEW_PCT` 40, `RSZ_CORNERS` [nom_ss_100C_1v60, nom_ff_n40C_1v95],
and `EXTRA_EXCLUDED_CELLS` (`dly*`, `clkdlybuf4s*`, `buf_1`, `clkbuf_1`). The
exclusion list is what removes the slew violations: with template defaults, this
toolchain used weak delay cells as fanout buffers driving about 11 loads (66–127
slow-corner slew violations).

## Functional verification

| Bench | What it covers | RTL | Gate |
|---|---|:-:|:-:|
| `test/` (cocotb, TT CI) | ID/defaults, FWORD lock, DC and clk/16 I/Q windows | PASS | PASS |
| `verif/tb_selfcheck.v` | 8 exact 256-sample windows, ±256 bounds, sign extension, FWORD lock, partial frames, stop, reset, deselect, forwarded clock | PASS | — |
| `verif/tb_gate.v` | Pin-only SPI + 6 exact windows (random data, ±256), deselect | — | PASS |
| `verif/tb_spec.v` | Independent bench written only from `docs/info.md`, own reference model; register map, bit-exact I/Q across edge-case and random FWORDs, ready timing, reset safety, SPI at timing limits | PASS (5 seeds × 300; re-run on final RTL, 3 seeds) | PASS |
| `verif/mutate.py` | 6 deliberate RTL bugs against `tb_spec.v` | m1–m4, m6 caught; m5 out-of-spec only* | — |

\* m5 (phase clear while busy) cannot occur at the documented SPI timing; the
bench's out-of-spec informational block flags it.

Verilator `-Wall` lint is clean apart from the disabled filename warning, which
is needed because the TT template names the source `project.v`. Gate-level
simulation is functional and zero-delay (no SDF).

## Not yet covered

- TT precheck KLayout FEOL/BEOL/off-grid/pin-label/nwell decks: these run in CI only.
  `tools/precheck_lite.py` checks the geometric and pin subset locally.
- Timing uses LibreLane's generic SDC. The forwarded clock → external modulator →
  `ui[3]` round trip, SPI timing, and harness insertion delay need a budget against
  the real test board.
- Analog noise, amplitude accuracy, power, and sensor sensitivity have not been
  simulated or measured. No silicon results exist.
