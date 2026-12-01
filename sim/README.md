# Board-level simulator (work in progress)

Simulates the external front end around `tt_um_widdakay_lockin_impedance` together with the
chip logic and the host algorithm, to check before building a board that it can measure generic
impedance (target: 10 Ω–1 MΩ, 300 Hz–1 MHz). Not part of the Tiny Tapeout submission.

What is modelled:
- **Board** (`boards/ref.yaml`, `afe/board.py`): reference excitation chain, Kelvin DUT/calibration
  relays, TIA, V-sense, mux, PGA and 1-bit modulator.
  - Op-amp, switch, logic and comparator macromodels live in `afe/blocks.py`.
  - Every number in `ref.yaml` is tagged DS, DESIGN or ASSUMPTION.
- **Circuit solver** (`afe/circuit.py`, `afe/engine.py`): exact discrete-time state space (ZOH, with
  fractional pad/gate delays), run per clk in a small C loop with the modulator feedback inside it.
  - Noise from every resistor and op-amp is added at the comparator, with aliasing included
    (`afe/noise.py`).
  - Headroom, slew and output-current limits are checked, not applied.
- **Chip** (`afe/chip.py`): bit-exact model of the v2 core in `src/project.v` (ID 0xA2), in two forms:
  a cycle model with an SPI driver, and a vectorised integration model.
  - Covers 256·2ⁿ-sample integrations, 21-bit accumulators, burst readout, sine or rectangular
    weights (`CFG.sine_corr`), the ΔΣ sine DAC or square drive on uo[1] (`CFG.dac_en`), and
    rising- or falling-edge ui[3] capture (`CFG.adc_neg`).
  - `sim/cosim/run.py` replays the cycle model's pin stimulus on the RTL in Icarus and compares
    uo_out every clk. It includes a directed abort-on-last-sample sweep. `sim/tests/` checks the
    vectorised model against the cycle model.
  - The host's choices for these registers are under `chip:` in `boards/ref.yaml`.
- **Timing** (`afe/timing.py`): clk → uo[5] → DFF → ui[3] round trip, latency and margins, for either
  capture edge.
- **Host** (`afe/host.py`):
  - FWORD and WIN_SHIFT choice: by default each integration spans whole NCO periods and starts
    are unsynchronised. v1-style phase tiling is kept as `--strategy tile`.
  - gain-ladder autorange and adaptive averaging
  - on-board R calibration; 3f/5f harmonic correction only with square drive and rectangular
    weights
  - Z = K·V/I
- **DUTs** (`duts/*.yaml`, `afe/dut.py`): R/C/L, Randles, Cole, CPE, coils and custom networks, with
  exact truth and fixture parasitics.

Run everything in the EDA container from the repo root (outputs go to `build/sim/`):

```sh
tools/eda.sh python3 -m sim.cli sweep --dut sim/duts/rc_10k_1n.yaml
tools/eda.sh python3 -m sim.cli map --kind r --quick
tools/eda.sh python3 -m sim.cli timing
tools/eda.sh python3 -m sim.cli compare --what chipmode --dut sim/duts/rc_10k_1n.yaml
tools/eda.sh python3 -m sim.cli report --quick     # all studies -> build/sim/report.html (untested)
tools/eda.sh python3 -m pytest -q sim/tests        # chip model checks
tools/eda.sh python3 -m sim.cosim.run --seeds 4    # cycle model vs src/project.v (Icarus)
```

Chip changes suggested by the results so far are in [`docs/todo.md`](../docs/todo.md).

## Status

Full maps with the final defaults (`map --kind r` / `--kind c`, 6 impedances × 8 frequencies;
`build/sim/final/`). Host: sine weights, sine DAC up to 1.25 MHz, whole-period integrations,
mid-channel subtraction, overload-safe calibration. Each cell is |Z| error / phase error:

Resistors:

| \|Z\| | 0.3 kHz | 1 kHz | 3 kHz | 10 kHz | 30 kHz | 100 kHz | 300 kHz | 1 MHz |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 Ω | -0.03% / +0.0° | -0.03% / +0.1° | +0.57% / -0.1° | +0.67% / -0.0° | -0.12% / -0.4° | -0.05% / -0.4° | +2.89% / -0.3° | +6.86% / +0.6° |
| 100 Ω | +0.02% / -0.0° | +0.05% / -0.0° | +0.13% / -0.0° | +0.05% / -0.0° | -0.01% / -0.0° | +0.37% / -0.2° | +1.07% / +0.6° | -0.22% / +0.1° |
| 1 kΩ | +0.08% / -0.0° | +0.02% / +0.0° | -0.13% / +0.0° | -0.02% / -0.1° | -0.27% / +0.1° | -0.19% / +0.0° | -0.07% / -0.7° | -0.09% / +0.3° |
| 10 kΩ | -0.03% / -0.0° | +0.01% / +0.0° | -0.09% / -0.0° | +0.05% / -0.0° | -0.05% / -0.1° | -0.23% / +0.1° | +2.16% / +1.3° | -0.16% / -0.8° |
| 100 kΩ | -0.02% / +0.0° | +0.06% / -0.0° | -0.00% / -0.1° | +0.02% / -0.1° | +0.17% / -0.0° | -0.40% / -0.3° | +0.98% / -1.2° | -5.97% / -6.5° |
| 1 MΩ | -0.02% / +0.0° | -0.02% / -0.1° | -0.04% / -0.2° | -0.15% / -0.7° | -0.47% / -2.4° | -4.94% / -6.1° | -15.32% / -8.3° | -71.68% / -60.7° |

Capacitors (C chosen for the given |Z| at each f):

| \|Z\| | 0.3 kHz | 1 kHz | 3 kHz | 10 kHz | 30 kHz | 100 kHz | 300 kHz | 1 MHz |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 Ω | -0.13% / -0.0° | -0.14% / +0.0° | +0.31% / -0.1° | +0.65% / -0.0° | -0.09% / -0.8° | -0.35% / -0.2° | -3.64% / +3.3° | -1.14% / -0.1° |
| 100 Ω | -0.14% / -0.1° | -0.15% / -0.1° | -0.03% / +0.0° | -0.09% / +0.0° | +0.26% / -0.1° | +0.15% / -0.0° | -1.07% / +0.0° | -2.40% / -0.2° |
| 1 kΩ | -0.10% / -0.2° | -0.14% / -0.1° | -0.27% / +0.0° | -0.13% / -0.0° | +0.25% / +0.0° | -0.09% / -0.6° | -0.01% / -0.4° | -2.70% / -0.3° |
| 10 kΩ | -0.16% / -0.2° | -0.20% / -0.2° | -0.22% / -0.1° | -0.04% / +0.0° | -0.08% / +0.1° | -0.29% / +0.1° | -0.39% / -0.5° | -5.99% / +1.2° |
| 100 kΩ | -0.12% / -0.2° | -0.17% / -0.1° | -0.29% / +0.0° | -0.35% / +0.1° | -0.76% / +0.5° | -3.13% / +1.4° | -8.12% / +4.3° | -27.08% / +9.5° |
| 1 MΩ | -0.04% / -0.1° | -0.22% / -0.1° | -0.80% / +0.1° | -3.44% / +0.9° | -9.72% / +3.7° | -24.35% / +13.1° | -39.27% / +36.6° | -77.57% / +12.9° |

- **Up to 100 kHz:** resistors from 10 Ω to 100 kΩ and capacitors from 10 Ω to 10 kΩ |Z| are within
  0.7% / 0.8°, most within 0.3% / 0.2°. Each point takes 10–110 ms plus autorange.
- **300 kHz–1 MHz:** 100 Ω–10 kΩ resistors stay within 2.2% / 1.3°. 10 Ω and capacitors are 1–6%.
- **|Z|·f above about 3·10⁹ Ω·Hz** (1 MΩ from 10 kHz, 100 kΩ capacitors from 30 kHz): errors grow
  as ωRC with the strays across the DUT. These are the fixture's 0.3 pF plus the deselected
  calibration relays' off-contact capacitance. With T-switched standards (`variants/tswitch.yaml`),
  `host.cal_model_cpar` and `--open-short`, 1 MΩ, 100 kΩ and 10 pF at 30 and 100 kHz are within
  0.87% / 0.48° (see TODO for how this was traced).

v2 against the v1 scheme (1 kΩ, `compare --what strategy`): whole-period integrations are 5–17×
faster than phase-tiled 256-sample windows at the same accuracy, and need no host clock lock.
Random start phases with 256-sample windows give −12% at 610 Hz.

Chip modes (10 kΩ ∥ 1 nF, `compare --what chipmode`): only sine weights with the sine DAC stay within
0.5% / 0.75° from 1.2 kHz to 100 kHz without host harmonic correction. A square drive into this DUT
costs 10–15% with either weighting, because the TIA overloads and nothing flags it.

Board and host fixes the simulator has found:
- PGA gain-switch topology
- VMID decoupling
- switched 2nd-order excitation filter (a square drive into capacitive DUTs overloaded the TIA)
- second filter stage impedance (8:1 mux capacitance)
- VMID ripple at the modulator: the DAC is ground-referenced, so the excitation divider's 1 mA load
  on VMID entered every channel (+13–17% on 10 Ω below 1.2 kHz). The host now subtracts the mux
  'mid' channel (`host.mid_subtract`). A stiffer VMID (feedback taken after the isolation resistor)
  would remove it in hardware.
- settling scaled to the excitation filter (`host.settle_tau`)

## Simulator TODO

Accuracy problems to resolve:
- [ ] **1 MHz.** Resistors are fine with the DAC at OSR 20. Capacitive DUTs are still 2–3%.
      An unfiltered setting was worse; 4× averaging helps the noise only.
- [x] **Open/short compensation over-corrects** (fixed with T-switched standards; see Status). Narrowed down so far (1 MΩ,
      `build/exp/os2.yaml`, `os3.yaml`):
  - Part of it is calibration: the host takes the 1 MΩ standard as a pure resistor, but it has
    0.15 pF across it. With `host.cal_model_cpar: true` the over-correction halves (30 kHz:
    +3.8° → +2.1°; 100 kHz: +13° → +7.8°).
  - Measuring the open on the DUT's range (`studies.open_short_comp`, now the default) changes
    nothing.
  - The open still reads about 0.2 pF more than the stray the DUT sees.
  - It is deterministic, in the netlist: a noise-free AC analysis (`python3 -m sim.os_ac_check`)
    reproduces it (+3.9° / +12.7° vs +3.7° / +13.2° simulated). In that analysis the open reads
    +0.54 pF. With a 1 MΩ resistor the extra admittance is negative (about −0.2 pF after the TIA's
    Cf), as if resistive current paths had a series lag that the open does not.
  - Cause, from AC checks with `sim/boards/checks/*.yaml`: it is the relays. A stiff VMID or an
    ideal TIA changes nothing. Ideal relays (no Coff, Cs, Cd) cut it to +1.5° / +5.1°, which is
    the standard's own 0.15 pF (1.6° / 5.4°). The relay strays (off contacts to the five
    standards, contact capacitance to ground) are not a simple admittance across the DUT, which
    is what open compensation assumes. Confirmed: ideal relays plus `cal_model_cpar` leave
    −0.12° / −0.31° after compensation.
  - It is the off-contact capacitance. With Coff = 0 (and `cal_model_cpar`) the result is
    −0.24° / −0.73°. Without Cs/Cd it gets worse (+8.6° / +25°): the contact-to-ground
    capacitance acts as an accidental guard. The off cal-position contacts couple the drive into
    LC through each standard.
  - Fix (AC check): T-switched standards (`variants/tswitch.yaml`: a deselected standard is shorted
    to VMID) plus `cal_model_cpar` give −0.20° / −0.58° after compensation. T-switch alone leaves
    +1.4° / +4.8°, which is the standard's own pad capacitance.
  - Full simulation (`build/exp/os4.yaml`): T-switch + `cal_model_cpar` + open/short puts 1 MΩ,
    100 kΩ and 10 pF at 30 and 100 kHz all within 0.87% / 0.48°. Before: up to −5.4% / −6.1°.
  - At 300 kHz (`build/exp/os5.yaml`): 1 MΩ +1.8% / +0.4° (was −15% / −8°); the 1 MΩ-reactance
    capacitor +0.6% / +1.6° (was −39% / +37°); 100 kΩ −1.9% / +0.1°. At 1 MHz it is still poor:
    1 MΩ +5.5% / +13° (was −72% / −61°), pF capacitors −1.5 to −7.9%.
- [x] **10 Ω at 1.2 kHz, +16%.** VMID ripple (see above); now within 0.3%.
- [x] **1 MΩ at 29 kHz, 2.5° phase.** The fixture's 0.3 pF across the DUT, not in the standard.
- [ ] **Re-validate defaults across the map.** `lpf_ratio` 0.7 was chosen from one DUT at one
      frequency.

Not built or not yet run:
- [ ] RTL co-simulation backend: drive `src/project.v` from the analog model (not only from
      random ui[3] bits).
- [x] Equivalence tests `ChipCycle` vs RTL (random SPI/ADC stimulus): `sim/cosim/run.py`.
- [ ] ngspice cross-check of excitation + TIA (AC) and the ΔΣ modulator (transient) vs `circuit.py`
      (`sim/spice/`).
- [ ] pytest suite (`sim/tests/`). Chip model tests are done; still to do:
  - analytic RC/RLC
  - modulator mean and linearity
  - harmonic-correction math
  - ideal-board Z recovery
  - timing-violation detection
- [ ] Makefile targets: `sim-test`, `sim-sweep`, `sim-map`, `sim-mc`, `sim-rtl`, `sim-spice`.
- [ ] Run the full `report` (maps r/c/rc, DUT sweeps, modulator/strategy/filter comparisons,
      averaging, Monte Carlo, noise budget). These studies exist but are untested.
- [ ] Test the open/short fixture compensation path and the dsm2 / dithered / bare-comparator
      variants.

Known simplifications:
- [ ] The cal cache key ignores the DUT, and cal time is counted on every point.
- [ ] Op-amp clipping and slew are flagged but not applied.
- [ ] Noise does not appear in the headroom checks.
- [ ] Speed is ~5 µs per clk (73 states). Consider model reduction for long 1 MHz averages.

Documentation:
- [ ] Write `docs/board.md`: reference front end, part choices and why.
- [ ] Add simulation results to `docs/validation.md`; link from `docs/info.md`.
- [ ] Replace ASSUMPTION values with datasheet or measured numbers, especially the TT pad delays.

Keeping in step with the chip:
- [x] Update `afe/chip.py` and `afe/host.py` to the v2 core (ID 0xA2).
- [ ] Re-run `sim/cosim/run.py` after every RTL change; update `afe/chip.py` when it fails.
