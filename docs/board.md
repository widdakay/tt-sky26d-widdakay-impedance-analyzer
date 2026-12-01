# Reference front end (board) for tt_um_widdakay_lockin_impedance

The chip only does the digital half: NCO, excitation bit stream, 1-bit I/Q correlation. The
board turns `uo[1]` into a drive, measures voltage and current at the DUT, and returns one
1-bit stream on `ui[3]`. This page describes the reference board that `sim/` simulates. The
netlist is `sim/boards/ref.yaml` plus `sim/afe/board.py`. It also records what the simulator
says each block is needed for. Nothing here has been built. Values tagged `ASSUMPTION` in
`ref.yaml` (notably TT pad delays, op-amp second poles, comparator noise) still need datasheet
or bench numbers.

## Signal chain

```
uo[1] ─ 74LVC buffer (from VREF) ─ divider hi/lo ─ RC low-pass (switched C) ─ buffer ─ 10 Ω ─ Hc
                                    (amp switch)     (excitation filter)                       │
                                                                                              DUT (Kelvin, relays;
Hp ─ follower ┐                                                                                or on-board standard)
              ├ unity difference amp ─ V ┐                                                     │
Lp ─ follower ┘                          ├ mux (V / I / VMID) ─ PGA ×1/×10 ─ 1st-order CT ΔΣ ─ DFF ─ ui[3]
Lc ─ TIA (5 relay ranges, 100 Ω–1 MΩ) ─ I┘                                    ▲               ▲
                                                                       DAC = DFF Q       uo[5] (clk)
VREF 2.5 V ─ divider ─ buffer ─ 10 Ω ─ VMID (10 µF)
```

| Block | Parts (model) | Why it is there |
|---|---|---|
| Logic buffer from VREF | 74LVC2G125 at 2.5 V | Clean 0/VREF levels: the drive amplitude is ratiometric to VREF |
| Amplitude divider + switch | 1.5 k/1 k (±0.5 V), 2.4 k/100 Ω (±0.05 V), TMUX | Low amplitude keeps 10 Ω inside the driver's current limit |
| Excitation low-pass | 1 k + 8 caps (2 sections, 8:1 dual mux) | ΔΣ DAC reconstruction; limits drive edges into capacitive DUTs |
| Drive buffer + 10 Ω | ADA4807 | Low output impedance; isolates cable capacitance |
| DUT / standard relays | 4-pole reed relays per position | Kelvin connection; five 0.1% standards (100 Ω–1 MΩ) for calibration |
| TIA | OPA365, 5 ranges (Rf 100 Ω–1 MΩ, Cf for stability) | Current measurement at a virtual ground |
| V sense | 2 followers + unity difference amp (OPA365) | Kelvin voltage, unaffected by lead and relay resistance |
| Mux + PGA | TMUX; ADA4807 ×1/×10 | One converter for V and I; gain for small signals |
| Modulator | ADA4807 integrator, 10 k/10 k/100 pF, TLV3501, 74LVC1G74 clocked by `uo[5]` | 1-bit continuous-time ΔΣ: amplitude-linear 1-bit stream |
| VMID | REF3025, 10 k/10 k, OPA365 buffer, 10 Ω + 10 µF | Mid-supply reference for all signal stages |

The host measures V and I in turn through the mux. It calibrates K = R_std · X_I / X_V on
the standard that matches the TIA range, and reports Z = K · X_V / X_I.

## What the v2 chip changes on the board

- **Sine drive (`CFG.dac_en`) below 312.5 kHz.** A square drive into a capacitive DUT
  overloaded the TIA without any sign in the counts (10 kΩ ∥ 1 nF: −10 to −15% with square
  drive and either correlation mode). With the ΔΣ sine DAC the same DUT is within 0.5% /
  0.75° from 1.2 kHz to 100 kHz.
- **Sine weights (`CFG.sine_corr`).** The 3f/5f harmonic measurements and their host correction
  are no longer needed. That removes two extra acquisitions per channel.
- **Whole-period integrations (`WIN_SHIFT`).** The MCU's SPI no longer has to be locked to the
  chip clock. It is 5–17× faster than v1's phase-tiled 256-sample windows.
- **Capture edge (`CFG.adc_neg`).** `python3 -m sim.cli timing` lists setup/hold margins for
  both edges against the forwarded-clock delay. The falling edge is the fallback if the TT pad
  delays turn out longer than assumed (about 18 ns or more on `uo[5]`).

## Findings that affect the design

- **VMID ripple reaches the modulator 1:1.** The modulator's feedback DAC switches between 0
  and VREF (ground-referenced), but its input is referenced to VMID. The excitation divider
  draws about 1 mA AC from VMID, so VMID ripple (a few mV below a few kHz) appears in every
  channel. This was a +13–17% error on 10 Ω at 0.3–1.2 kHz. The host fix, with no extra parts,
  is to measure the mux VMID channel and subtract it (`host.mid_subtract`); 10 Ω is then within
  0.3%. A dual-feedback VMID buffer (`variants/vmid_dual_fb.yaml`) is not a substitute: ripple is
  5× lower at 300 Hz but unchanged from 1.2 kHz up. A hardware fix would need the divider
  returned to a separate buffered node (one more op-amp).
- **Calibrate without overloading the standard.** A DUT much larger than the standard on its
  range is ranged with PGA ×10. The same gains on the standard put about 5 V at the modulator.
  A 1-bit modulator in overload averages towards zero instead of pinning, so this can't be seen
  in the counts. The host predicts the standard's level from the DUT's and uses the low
  amplitude for the standard when needed. Gains and amplitude both cancel in K.
- **Settling.** After enabling, wait 10 time constants of the selected excitation filter
  (`host.settle_tau`). At 305 Hz the first integration was otherwise biased.
- **Fixture strays.** 0.3 pF across the DUT dominates above |Z| · f ≈ 10¹⁰ Ω·Hz (1 MΩ: −2.4°
  at 30 kHz). The meter measures DUT + fixture there, which is what open/short compensation
  removes.

## Simplification study

`python3 -m sim.experiment` runs board variants (`sim/boards/variants/*.yaml`) over
10 Ω, 1 kΩ, 1 MΩ, 1 nF and 10 kΩ ∥ 1 nF at 1.2 kHz, 29 kHz, 300 kHz and 1 MHz. The results
below come from one seed per point. Differences under about 0.5% at 300 kHz and above are
within the noise.

| Change | Parts saved | Result |
|---|---|---|
| Five decade-spaced filter settings instead of eight half-decade ones | 6 caps, smaller mux | Same as the reference board at every point |
| One filter section instead of two | 8 caps, second 8:1 mux | Same up to 30 kHz (worst 1.15% on 10 Ω at 29 kHz); similar at 300 kHz |
| No PGA gain step (unity follower) | Op-amp stage (or Rf, Rg, switch) | Same except 10 Ω at 300 kHz (−6.8% vs +2.9%) |
| Three TIA ranges (100 Ω, 10 kΩ, 1 MΩ) | 2 relays, 2 standards | Worse: 1 kΩ at 1.2 kHz +1.5% / −1°, 1 nF at 1 MHz −46%. Keep five ranges |
| One drive amplitude (no "lo" divider) | 2 resistors, switch | 10 Ω fails completely (driver current limit). Not as is |
| One amplitude, series R 10 → 47 Ω | 2 resistors, switch | Works only without the PGA: with gain ×10, 10 Ω overloads at 29 kHz and above |

Combinations (`variants/simple2.yaml`, `variants/simple3.yaml`; `|Z|` error / phase error):

| DUT, f | Reference | simple3: 2-section, 5 settings, no PGA, one amp + 47 Ω | simple2 + one amp: 1-section, 5 settings, no PGA |
|---|---|---|---|
| 10 Ω, 1.2 kHz | +0.22% / +0.16° | −0.13% / +0.05° | +0.21% / +0.02° |
| 10 Ω, 29 kHz | −0.30% / −0.12° | +0.36% / +0.00° | −0.09% / +0.06° |
| 10 Ω, 300 kHz | +2.89% / −0.32° | −1.61% / −1.99° | +0.45% / −0.66° |
| 1 kΩ, 300 kHz | −0.07% / −0.67° | +0.72% / +0.17° | −1.20% / −0.22° |
| 1 MΩ, 29 kHz | −0.13% / −2.36° | −0.61% / −1.89° | −0.71% / −2.08° |
| 1 MΩ, 300 kHz | −15.3% / −8.3° | −14.8% / −8.0° | −34.2% / −38.8° |
| 1 nF, 300 kHz | −2.10% / −0.64° | −3.62% / −1.22° | −0.84% / +1.82° |
| 10 kΩ ∥ 1 nF, 300 kHz | −0.64% / −0.87° | −1.28% / +1.80° | −0.92% / +1.40° |

At 1.2 kHz and 29 kHz every DUT is within 0.6% / 0.3° on every board, except for the fixture-
limited 1 MΩ phase. (These runs used the square drive at 1 MHz, so 1 MHz is not compared.)

**Recommended: simple3.** It removes 6 filter capacitors (two banks of 8 → 5), the PGA gain
stage and switch, and the low-amplitude divider and switch. It is as accurate as the reference
board up to about 100 kHz, and gives 1–4% / ≤2° at 300 kHz (reference: ≤3% / ≤0.9°). Keep the
second filter section: dropping it costs a lot at high |Z| and 300 kHz. Keep all five TIA ranges.

Above 100 kHz, with the sine DAC up to 1.25 MHz (`build/exp/board4.yaml`: 10 Ω, 1 kΩ, 100 kΩ,
1 nF, 10 kΩ ∥ 1 nF at 100, 300, 600 kHz and 1 MHz), both boards degrade alike:

| | Reference | simple3 |
|---|---|---|
| 100 kHz, worst | 0.44% / 0.66° | 0.44% / 0.68° |
| 300–600 kHz, worst | 2.9% / 4.0° | 3.6% / 3.9° |
| 1 MHz, worst | 6.9% / 6.5° | 7.0% / 6.4° |
| 10 Ω at 1 MHz | +6.9% / +0.6° | −5.6% / −4.3° |
| Mean time per point (incl. autorange) | 58 ms | 53 ms |

The PGA only clearly helps the 10 Ω phase at 600 kHz–1 MHz.

## Still open

- 1 MHz: resistors are 0.1–0.2% / ≤0.8° with the sine DAC at OSR 20 (now the default up to
  clk/16). Capacitive DUTs are still 2–3%. Re-run the variants with this default.
- Open/short compensation over-corrects (1 MΩ: +3.8° at 30 kHz instead of −2.4°). Half of that
  comes from calibrating against the 1 MΩ standard as if it were a pure resistor: it has
  0.15 pF across it. The rest is the off-contact capacitance of the deselected calibration
  relays (0.2 pF each in the model). It couples the drive into LC through each standard, which
  open compensation cannot remove (`sim/README.md`). Suggested board change: T-switch the
  standards (Form-C relays, or a shunt contact that ties a deselected standard to VMID), and know
  the standards' pad capacitance. In the noise-free AC check this brings compensated 1 MΩ from
  +3.9° / +12.7° to −0.2° / −0.6° at 30 / 100 kHz (`variants/tswitch.yaml` with
  `host.cal_model_cpar`). The full simulation agrees. With open/short compensation, 1 MΩ, 100 kΩ
  and 10 pF at 30 and 100 kHz are all within 0.87% / 0.48° (before: up to −5.4% / −6.1°;
  `build/exp/os4.yaml`). At 300 kHz, 1 MΩ goes from −15% / −8° to +1.8% / +0.4°. It costs one
  contact per standard. **Recommended board change.** On a real board the
  standards' own capacitance has to be known, or the top standard made lower than 1 MΩ.
- Replace `ASSUMPTION` values with datasheet or measured numbers. TT pad delays matter most for
  the capture edge.
- Nothing here is checked against SPICE or hardware yet (see `sim/README.md`).
