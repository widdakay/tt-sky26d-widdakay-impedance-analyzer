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

## 1. Long windows accumulated on-chip (highest value)

- [ ] Programmable window of 256·2ⁿ samples, n = 0..8 (up to 65,536 = one full NCO period for any FWORD)
- [ ] Accumulators widened to ~18–24 bits
- [ ] Burst SPI read with auto-incrementing address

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

- [ ] Replace the ±1 weight with the sum of three squares at −45°, 0°, +45°, using integer weights
      2 : 3 : 2 or 5 : 7 : 5 (approximating 1 : √2 : 1)
- [ ] Same construction for Q (+90°)
- [ ] Control bit to fall back to rectangular ±1 for bring-up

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

- [ ] Drive the −45° and +45° squares on the unused uo[6] and uo[7]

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

## 6. Timing insurance (cheap)

- [ ] Control bit to invert the forwarded clock on uo[5]
- [ ] Control bit to capture ui[3] on the falling clk edge (re-timed internally)

With the assumed TT pad delays the simulator shows 32.7 ns setup and 13.7 ns hold margin on
ui[3]. Those delays are guesses, so this lets a board be rescued if they're wrong. Same as
`docs/roadmap.md` §4.

## 7. SPI-driven output register on uio[7:0] (low priority)

- [ ] SPI-writable 8-bit output register on uio[7:0], with output enables set

The reference board needs about 15 control lines (TIA range, filter capacitor, mux, PGA gain,
amplitude, relays). An output register would save MCU pins and keep switching aligned to the clock.
