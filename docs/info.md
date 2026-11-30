## How it works

This is the digital lock-in half of an impedance-measurement system. It does not
measure impedance on its own: excitation drive, response sensing, the 1-bit
converter and calibration are external (see External hardware).

One 16-bit NCO generates coherent square-wave I and Q references. A single external
1-bit converter stream is correlated with both references over 256 clk cycles.
Each contribution is +1 if the data bit equals the reference bit, -1 otherwise.
Results are signed integers -256 through +256, exposed as sign-extended 16-bit
little-endian values. Divide each result by 256 for its average correlation.
These are rectangular correlations, not sinusoidal lock-in outputs; odd-harmonic
responses differ from the full SFE1 weighted mixer and need system calibration.

Frequency = `clk_hz * FWORD / 65536`. Default FWORD=0x1000 gives clk/16.
I = phase[15]; Q = MSB(phase+0x4000). NCO advances once per enabled clk.
uo[1]/uo[2] always show the phase currently held in the NCO register: after a
phase clear they start from phase 0 on the next clk, and while excitation is
disabled both are driven low (the phase is held internally and resumes exactly).
Frequency writes are accepted only while excitation is disabled. Zero FWORD is
allowed for DC/bring-up. Nonzero FWORD <=0x4000 is recommended to retain at least
four samples per period; this is a sampling rule, not a verified analog bandwidth.
At 20 MHz, resolution is about 305.18 Hz. A window lasts 12.8 µs at 20 MHz.
For an integer number of cycles per window choose FWORD divisible by 256.
At other settings, account for finite-window leakage in host processing.

## Pins

| Pin | Function |
|---|---|
| clk | External master clock, 20 MHz local target |
| rst_n | Active-low reset; asynchronous assertion, 2-cycle synchronous release |
| ena | Tiny Tapeout project selection; treated as quasi-static and combined with rst_n into the same reset (low = full reset) |
| ui[0] | SPI SCK, mode 0 |
| ui[1] | SPI CSN, active low |
| ui[2] | SPI MOSI |
| ui[3] | External synchronous 1-bit ADC stream, captured by a single input flop |
| uo[0] | SPI MISO; driven low outside CS, not tristated |
| uo[1] | Square excitation / I reference, driven directly by a flop |
| uo[2] | Q reference (+90° phase), driven directly by a flop |
| uo[3] | Capture window: high before each of the 256 sampling clk edges |
| uo[4] | Result ready, one clk after uo[3] falls; held until next accepted start/reset/deselect |
| uo[5] | Forwarded master clock (ungated, runs during reset/deselect) |
| ui[7:4], uo[7:6], uio[7:0] | Unused; unused outputs zero, bidirectional output enables zero |

The ADC bit must meet clk setup/hold at one input flop. It is intentionally not
passed through an asynchronous synchronizer: phase matters to this measurement.
Each rising clk edge with uo[3] high pairs the ui[3] value at that edge with the
uo[1]/uo[2] levels present just before the same edge; accumulation runs one
clk later internally, which is invisible at the pins apart from uo[4] timing.
Use a shared clock, arrange return data to be stable before the rising edge, and
budget the pad/harness/PCB delays. An external falling-edge launch may be useful,
but is not a verified board timing guarantee. Converter latency and analog phase
shift must be calibrated. Arbitrary asynchronous streams are unsupported.
The forwarded clock is not gated, so it never truncates a pulse.

## SPI protocol and registers

Mode 0, MSB first. Each transaction is exactly two bytes under CSN:
`[R/W bit7 | bits6:4 ignored, send zero | address bits3:0] [data/dummy]`.
R/W=1 reads; first returned byte is zero, second is selected register data.
R/W=0 writes the second byte. No bursts or address increment; do not send more
than two bytes (any extra byte repeats the write to the same address). Each SCK half-period
must be at least 8 clk cycles (SPI <= clk/16, 1.25 MHz at 20 MHz). Keep CSN high
at least 8 clk cycles between transactions; keep SCK low when asserting CSN and
wait 8 cycles before clocking. Keep CSN low until SCK has returned low after the
last rising edge (at least 8 clk). Only the data byte commits a write.

| Address | Read | Write |
|---|---|---|
| 0 | bit0 enabled, bit1 busy (capture or final accumulate in progress), bit2 done | bit0 excitation enable; bit1 start pulse; bit2 phase-clear pulse |
| 1 | FWORD low byte | Set while disabled |
| 2 | FWORD high byte | Set while disabled |
| 3 | ID 0xA1 | Ignored |
| 4 | I low byte | Ignored |
| 5 | I high byte, sign extended | Ignored |
| 6 | Q low byte | Ignored |
| 7 | Q high byte, sign extended | Ignored |
| 8..15 | Zero | Ignored |

Writing control=0 disables excitation and aborts a window; completed results and
done remain available. Start is accepted only when idle and write bit0=1. It clears
done and both accumulators, then samples on the following 256 rising clk edges.
Start while busy (status bit1) is ignored. Phase clear is accepted only when idle.
Under these timing rules, consecutive control writes commit at least about 264 clk
apart, while a window and its final accumulate take 257 clk, so a control=0 written
after a start lands after that window completes (margin a few clk at maximum SPI rate). Start does
not implicitly clear phase, so excitation can run through an external settling
interval and successive windows. Optional control=7 starts with phase cleared.
Done results include the final sample and remain stable until next completion.
Result registers 4..7 are separate from the running accumulators: during a window
they keep the previous result.
Deselect (ena low) is a full reset, the same as rst_n: all flops clear immediately,
so uo[4:0] go low at once (uo[5] keeps the clock); FWORD returns to 0x1000 and
results are cleared. Release is synchronized to clk (2 cycles).

## How to test

1. Reset/select chip, read register 3 and expect 0xA1.
2. Write control=0; program both FWORD bytes.
3. Write control=5 to clear phase and enable excitation. Allow analog settling.
4. Write control=3 to start a window with excitation already running.
5. Wait for uo[4] (or poll status). Read bytes 4..7 and sign-decode two int16 values.
6. Start further windows or write control=0 to stop.

## External hardware

Provide charge amplification, a synchronous 1-bit amplitude-sensitive ADC/modulator,
excitation voltage/current drive, electrode selection, bias/reference/guard,
protection and absolute calibration externally. Never drive soil directly from
the logic reference output. A bare comparator's sign stream does not provide the
same amplitude information as SFE1's sigma-delta conversion. A normal multibit
ADC needs an adapter or host processing instead of this raw 1-bit input.

Do not apply the original GF180 3.3 V core supply assumptions: the SKY130 digital
core is 1.8 V and the Tiny Tapeout pad/board interface has its own specifications.
The old SFE1 firmware protocol, analog accuracy and 5 MHz performance claims do not
apply. This project has no analog pads or on-chip analog circuitry.
