# Chip TODO: changes motivated by the board simulation

These come from the board-level simulator in `sim/` (work in progress, not yet validated). It models
the reference front end, the chip logic and the host algorithm. Several board numbers are still
`ASSUMPTION` in `sim/boards/ref.yaml`, notably the TT pad delays, op-amp poles and comparator noise.
Treat the figures below as indicative. The ranking is the useful part: each item fixes something that
otherwise had to be worked around on the board or in host code.

Area figures are not estimated here; check each item with `make synth` against the ~7,500 µm² left
(see `docs/roadmap.md`). After any RTL change: `make EDA=tools/eda.sh check mutate`, update
`docs/info.md` and `docs/validation.md`, and update the simulator's chip model (`sim/afe/chip.py`).

Suggested order: 1, 2, 5, 6 first; then 4 if it fits; then 3 and 7.

**Status with the v2 core (ID 0xA2):** items 1, 2 and 3 are in (2 and 3 as sine weights and a
ΔΣ sine DAC rather than the 3-square sums proposed here), 6 is half done (falling-edge capture, no
clock inversion), and 4, 5, 7 are open. The simulator models v2 (`sim/afe/chip.py`, checked
cycle-for-cycle against `src/project.v` by `sim/cosim/run.py`).

## 1. Long windows accumulated on-chip (highest value)

- [x] Programmable window of 256·2ⁿ samples, n = 0..8 (up to 65,536 = one full NCO period for any FWORD)
- [x] Accumulators widened to ~18–24 bits (v2: 21 bits, read as 24-bit sign-extended)
- [x] Burst SPI read with auto-incrementing address

Problems it removes:
- **Dead time.** A 256-clk window needs ~1,500 clk of SPI readout (5 transactions at the SCK limit),
  so the chip measures only ~14% of the time.
- **Low-frequency coverage depends on host timing.** Below ~78 kHz one 12.8 µs window covers only
  part of a cycle. The host must start windows at exact clock offsets to tile the NCO period. That
  works only if the MCU's SPI is locked to the chip clock, which is an unverified assumption.
- **Averaging at high frequency.** At 1 MHz a single window's noise is about half the signal, so
  thousands of windows are needed.

Expected gain: about 7× faster acquisitions, and no dependence on synchronous host timing.

## 2. Harmonic-cancelling reference weights (biggest accuracy fix)

- [x] Replace the ±1 weight with the sum of three squares at −45°, 0°, +45°, using integer weights
      2 : 3 : 2 or 5 : 7 : 5 (approximating 1 : √2 : 1). v2 instead uses 32-step 5-bit sine
      weights (H3 −53.7 dB, H5 −34.7 dB), `CFG.sine_corr`
- [x] Same construction for Q (+90°)
- [x] Control bit to fall back to rectangular ±1 for bring-up

Problem: the ±1 square reference correlates with the 3rd and 5th harmonics at 1/9 and 1/25
strength. On a 10 kΩ‖1 nF DUT at ~10 kHz that gave −18% |Z| error. Fixing it on the board took an
8-capacitor two-stage switched filter plus extra measurements at 3f and 5f. That triples measurement
time and still leaves a residual.

Implementation notes:
- The extra squares are just the top bit of phase ± 0x2000. No lookup table, no multiplier.
- With weights 1 : √2 : 1 the 3rd and 5th harmonics cancel exactly; the first remaining one is the
  7th. Integer weights leave a small residual: 2 : 3 : 2 → ~3% of the 3rd-harmonic term
  (vs 100% today), and 5 : 7 : 5 → ~0.5%.
- Each sample adds a small signed value instead of ±1, so it costs a few extra adder bits.
- It also helps noise. The ΔΣ quantization error enters at every reference edge, and a stepped
  reference spreads that out. That noise dominates at 1 MHz.
- `docs/roadmap.md` §2 (sine lookup-table weighting) does the same job; this version is smaller.

## 3. Harmonic-cancelled excitation outputs (optional, nearly free)

- [x] Drive the −45° and +45° squares on the unused uo[6] and uo[7]. v2 instead has a 7-bit
      first-order ΔΣ sine DAC on uo[1] (`CFG.dac_en`). Simulated spectrum (bit-exact model):
      ROM rounding alone gives H3 −43 dB, and at 256 clk/cycle the first-order loop's idle tones
      raise this to H3 −39 dB, H5 −38 dB. At the other rates checked (67, 1,024 and 4,096
      clk/cycle) H3 stays near −43 dB.
      docs/info.md says the only spurs are at 63f and 65f, which is not quite true.

The board sums uo[6], uo[1] and uo[7] with resistors in a 1 : √2 : 1 ratio to make a drive with no
3rd or 5th harmonic. That reduces the current spikes into capacitive DUTs, which clipped the TIA in
simulation, and the board needs much less filtering. Drive and reference stay phase-aligned because
both come from the same NCO.

## 4. Second ADC input (ui[4]): simultaneous V and I

- [ ] A second 1-bit stream on ui[4], with its own I/Q correlators sharing the NCO

Today V and I are measured one after the other through a mux. That doubles measurement time, and
drift or reference noise between the two doesn't cancel. Simultaneous measurement is how bench
analyzers do it. The cost is mostly accumulator and result flops.

## 5. Overload visibility

- [ ] Per-window count of ADC ones (DC sum), and/or a sticky flag for long runs of identical bits

When the modulator saturates, phase-tiled I/Q results average to about 0, not ±256. The host can't
tell "overloaded" from "too small", and the host autorange had to work around this by climbing gain
from the least sensitive setting.

The v2 simulation hit this again. When the host calibrated a large DUT's range on its on-board
standard with PGA ×10, the standard drove the modulator to about 5 V. The counts looked normal
and K came out wrong: an open fixture read 1.4 kΩ instead of −j9 MΩ. The host now predicts the
standard's level, which is a workaround. A sticky overload flag would have exposed it directly,
so this is the most useful item for a future revision. It is about a 6-bit run counter and one
flag bit in an existing register.

## 6. Timing insurance (cheap)

- [ ] Control bit to invert the forwarded clock on uo[5]
- [x] Control bit to capture ui[3] on the falling clk edge (re-timed internally), `CFG.adc_neg`.
      `sim.cli timing` lists margins for both edges vs the forwarded-clock delay

With the assumed TT pad delays the simulator shows 32.7 ns setup and 13.7 ns hold margin on
ui[3]. Those delays are guesses, so this lets a board be rescued if they're wrong. Same as
`docs/roadmap.md` §4.

## 7. SPI-driven output register on uio[7:0] (low priority)

- [ ] SPI-writable 8-bit output register on uio[7:0], with output enables set

The reference board needs about 15 control lines (TIA range, filter capacitor, mux, PGA gain,
amplitude, relays). An output register would save MCU pins and keep switching aligned to the clock.
