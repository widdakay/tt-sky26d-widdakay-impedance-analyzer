# Roadmap: candidate upgrades within one tile

Candidate upgrades to `tt_um_widdakay_lockin_impedance` ([`src/project.v`](../src/project.v)) while remaining inside a **single 1×1 Tiny Tapeout digital tile** (`161 × 111.52 µm`, `16,493.3 µm²` core).

> **Status (v2, 2026-11-30):** multi-window accumulation, burst SPI readout, the ΔΣ sine DAC, weighted-sine correlation and capture-edge selection below are implemented ([`validation.md`](validation.md)). Multi-channel operation is not. The tile is now at **13,241.4 µm² (80.3% utilization)**, so little room remains for it. The rest of this page is the original v1 plan, kept for reference.

In the v1 build, standard-cell area was **8,939.8 µm² (~54.2% utilization)**, leaving roughly **7,500 µm²** of core budget (before routing/buffering margin) for these digital upgrades.

---

## 1. Eliminate SPI Readout Dead Time

Currently, each 256-sample window (`12.8 µs` at 20 MHz) halts and requires 5 separate 2-byte SPI transactions (`>70 µs` at `SCK <= 1.25 MHz`), losing **>85% of measurement duty cycle**.

### Planned Changes
- **On-chip multi-window accumulation:**
  - Add a programmable window-repeat count (e.g., $1\text{ to }256$ windows, or $N \times 256$ samples up to `3.28 ms` at 20 MHz).
  - Widen `sum_i` and `sum_q` accumulators (e.g., from 10-bit to **18-bit signed**) so thousands of samples accumulate on-chip without overflow.
  - Reduces SPI overhead from >85% to **<2%** while delivering pre-averaged, higher-SNR `(I, Q)` results.
- **Double-buffered shadow registers + continuous mode:**
  - Latch completed results into shadow readout registers at the end of a window and immediately clear `sum_i`/`sum_q` to start the next integration without waiting for SPI.
  - Achieves **0% dead time** while the MCU reads the previous result.
- **Burst SPI readout (auto-incrementing address):**
  - Keep `CSN` low after reading the first result byte (`addr 4`) to stream all result bytes sequentially in a single SPI transaction, instead of separate 2-byte transactions per register.
  - *(Optional)* Expose a parallel nibble/byte readout mode on the currently unused `uio[7:0]` pins if faster host transfer is needed.

---

## 2. Harmonic Suppression Without Restricting High Frequencies

Square-wave excitation and rectangular correlation admit odd harmonics ($3f, 5f, 7f, \dots$), while a 20 MHz 1-bit ΔΣ modulator loses oversampling ratio (OSR) as $f_{\text{exc}}$ approaches several MHz. The goal is to **improve low/mid-band spectral purity without breaking or capping high-frequency operation**.

### Planned Changes
- **Dual-mode excitation on `uo[1]` (selectable via control register):**
  - **ΔΣ Sine-DAC mode (low/mid frequencies):** Feed the NCO phase through a small sine LUT into a 1st-order digital ΔΣ modulator on `uo[1]`. With a simple passive RC filter on the PCB, this produces a clean analog sine wave and suppresses $3f, 5f, \dots$ excitation harmonics in the sweet spot (e.g., 10 kHz–300 kHz, where OSR $\ge 64$).
  - **Direct Square-Wave bypass mode (high frequencies):** Allow bypassing the ΔΣ DAC so `uo[1]` outputs the full-rate square wave (`phase[15]`) up to `clk/4` (5 MHz at 20 MHz `clk`, or higher if `clk` is raised), ensuring the hardware **never stops functioning** at high `FWORD`.
- **Multiplier-free weighted-sine correlation (with high-frequency compatibility):**
  - Replace the `±1` rectangular weight with a small **signed sine LUT** (e.g., 16 or 32 entries, 4–5 bits wide) indexed by `phase[15:11]`. Because `ui[3]` is 1-bit, correlation remains pure add/subtract (`±sin(phase)`), requiring no hardware multiplier.
  - Cancels 3rd and 5th harmonics at low/mid frequencies while remaining valid at high `FWORD` (e.g., at `FWORD = 0x4000`, 4 samples/cycle still lands on `0°, 90°, 180°, 270°` of the sine table).
  - Include a configuration bit to switch between **sine-weighted** and **rectangular (`±1`)** correlation if desired for high-frequency or bring-up tests.

---

## 3. Maximize 1×1 Digital Tile Value

Since the project is constrained to a **1×1 digital-only tile** (no analog pins), the ASIC should offload high-speed, parallel tasks that a typical low-cost MCU cannot easily do in software or standard peripherals.

### Planned Changes
- **Multi-channel parallel 1-bit correlation:**
  - Utilize the unused input pins (`ui[7:4]`, and optionally `uio[7:0]` configured as inputs) to accept **4 to 8 simultaneous 1-bit ΔΣ streams** (e.g., multiple depth electrodes along a single soil probe) sharing the same `ADC_CLK` (`uo[5]`) and NCO references.
  - All channels correlate in parallel at the full 20+ MHz clock rate.
- **Simultaneous multi-tone / orthogonal-code (Hadamard / PRBS) support:**
  - *(Area permitting)* Correlate against multiple orthogonal codes or frequencies in parallel within a single integration window, compressing sequential frequency/electrode sweeps.
- **On-chip 1-bit ΔΣ sine excitation DAC:**
  - Included via the dual-mode `uo[1]` upgrade above, turning a simple PCB RC filter into a programmable, phase-coherent sine source.

---

## 4. Deterministic External ADC Timing

Because `ui[3]` (and any added multi-channel ADC inputs) is sampled without an asynchronous synchronizer, Tiny Tapeout's I/O mux/pad round-trip delay could otherwise place data transitions near `posedge clk` and cause metastability. Software calibration can remove deterministic cycle/phase offsets, but cannot fix setup/hold violations.

### Planned Changes
- **Selectable `ADC_CLK` polarity on `uo[5]`:**
  - Add a control register bit to optionally invert `uo[5]` (`clk` vs. `~clk`), shifting the external ΔΣ modulator's clock launch by **half a clock period (25 ns at 20 MHz)**.
- **Selectable input capture edge (`posedge` vs. `negedge`):**
  - Add a control register bit to optionally capture `ui[3]` (and additional ADC channels) on `negedge clk` (re-timed to `posedge clk` internally) vs. direct `posedge clk`.
- **Board bring-up benefit:**
  - Lets the host sweep/select the combination with maximum setup/hold margin on the actual Tiny Tapeout shuttle + PCB, ensuring deterministic sampling before calibrating fixed pipeline/analog phase offsets against R/C standards.

---

## 5. Implementation & Signoff Checklist

Before finalizing these changes for a Tiny Tapeout shuttle submission:
1. **Area & Pin Budget:** Partition the ~7,500 µm² remaining core area across multi-window accumulators, sine LUT + ΔΣ DAC, multi-channel correlators, and capture-edge logic while keeping routed utilization manageable (target ~65–75% max to avoid routing congestion). Map `ui[7:4]` / `uio[7:0]` cleanly in [`info.yaml`](../info.yaml).
2. **Electrical signoff:** Keep slew/cap at zero after the additions (the current build is clean apart from the count-only clock-root fanout warning; see [`validation.md`](validation.md)).
3. **External ADC Round-Trip Timing Budget:** Characterize/constrain the `uo[5]` (`ADC_CLK`) → external ΔΣ modulator → `ui[3]` (and additional channel inputs) round-trip path with real Tiny Tapeout I/O mux delays and verify both `ADC_CLK` polarity and capture-edge modes.
4. **Verification:** Extend [`test/test.py`](../test/test.py), [`verif/tb_spec.v`](../verif/tb_spec.v) and [`verif/mutate.py`](../verif/mutate.py) to cover multi-window accumulation, burst SPI, dual-mode excitation, weighted-sine correlation, multi-channel operation, and `ADC_CLK`/capture-edge selection.
