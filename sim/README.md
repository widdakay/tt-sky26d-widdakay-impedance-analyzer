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
- **Chip** (`afe/chip.py`): bit-exact model of `src/project.v`, in two forms: a cycle model with SPI,
  and a vectorised window model.
- **Timing** (`afe/timing.py`): clk → uo[5] → DFF → ui[3] round trip, latency and margins.
- **Host** (`afe/host.py`):
  - FWORD choice and phase-tiled window scheduling
  - gain-ladder autorange and adaptive averaging
  - on-board R calibration and 3f/5f harmonic correction
  - Z = K·V/I
- **DUTs** (`duts/*.yaml`, `afe/dut.py`): R/C/L, Randles, Cole, CPE, coils and custom networks, with
  exact truth and fixture parasitics.

Run everything in the EDA container from the repo root (outputs go to `build/sim/`):

```sh
tools/eda.sh python3 -m sim.cli sweep --dut sim/duts/rc_10k_1n.yaml
tools/eda.sh python3 -m sim.cli map --kind r --quick
tools/eda.sh python3 -m sim.cli timing
tools/eda.sh python3 -m sim.cli report --quick     # all studies -> build/sim/report.html (untested)
```

Chip changes suggested by the results so far are in [`docs/todo.md`](../docs/todo.md).

## Status

Last quick resistor map (`map --kind r --quick`):
- **Mid band:** within ~0.6% / 0.35° for 1 kΩ–1 MΩ at 1.2 kHz and 29 kHz. The exception is 1 MΩ at
  29 kHz, which is 2.5° off.
- **1 MHz:** not working yet (errors of several % to ~40%).
- **10 Ω at 1.2 kHz:** +16%.

Board fixes the simulator has already found:
- PGA gain-switch topology
- VMID decoupling
- switched 2nd-order excitation filter (a square drive into capacitive DUTs overloaded the TIA)
- second filter stage impedance (8:1 mux capacitance)

## Simulator TODO

Accuracy problems to resolve:
- [ ] **1 MHz.** The highest filter corner (~817 kHz) is below 0.7·f, so the drive is attenuated to
      about 1/7 of full scale and the result is noisy. Add a higher corner or an unfiltered setting,
      raise the gain at high f, and re-check.
- [ ] **10 Ω at 1.2 kHz, +16%.** Not explained yet. Suspects: 1/f noise, small cal-channel signal,
      single tile set (no uncertainty estimate).
- [ ] **1 MΩ at 29 kHz, 2.5° phase.** Check strays and relay Coff against the on-board 1 MΩ standard.
- [ ] **Re-validate defaults across the map.** `lpf_ratio` 0.7 and harmonics 3/5 were chosen from
      one DUT at one frequency.

Not built or not yet run:
- [ ] RTL co-simulation backend (cocotb + Icarus, `sim/cosim/`): drive `src/project.v` from the
      analog model and check it bit-for-bit against `afe/chip.py`.
- [ ] Equivalence tests `ChipCycle` vs RTL (random SPI/ADC stimulus), plus the SPI start-edge latency
      used by the host.
- [ ] ngspice cross-check of excitation + TIA (AC) and the ΔΣ modulator (transient) vs `circuit.py`
      (`sim/spice/`).
- [ ] pytest suite (`sim/tests/`):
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
- [ ] Update `afe/chip.py` and `afe/host.py` whenever `docs/todo.md` items land in the RTL.
