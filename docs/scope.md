# Scope relative to SFE1

What the one-tile SKY130 design keeps, reduces, and removes from the GF180 SFE1 architecture.

| Original SFE1 feature | One-tile derivative | Consequence |
|---|---|---|
| 16 universal electrode pads, XBUS, full role crossbar | Removed | Electrode selection/routing lives on PCB; no user analog pins |
| Two charge amplifiers, Cf/Rf arrays, baseline-cancel DACs | Removed | External charge amplifier and baseline management required |
| TIA, chopped INA, EC driver and limiter | Removed | No integrated EC measurement path |
| Four analog weighted mixers and 2nd-order ΔΣ lanes | Removed | External 1-bit converter; one digital stream only |
| Shared 10-bit sine DAC, VEXC DAC and per-electrode drivers | 1-bit ΔΣ sine (7-bit quarter-wave ROM) or square on `uo[1]` | Needs an external RC filter and voltage/current driver |
| 32-bit NCO and 16-bin weighted tables | 16-bit NCO; 32-bin 5-bit sine weights or rectangular | Resolution f_clk/65536; sine weights suppress H3/H5/H7 by 54/35/42 dB |
| Four lanes, up to 16 digital channels/multibin lock-in | One I/Q pair | Two 21-bit signed sums; no CIC filter |
| Variable integration, settle and repeats | 1..256 windows of 256 samples (power of 2); host starts each | Host supplies settling time; burst readout |
| 64 descriptors, code/Hadamard/PRBS tables | Removed | Host schedules each measurement and external electrode switching |
| 4.5 KB SRAM, 1 KB FIFO, 512 B raw buffer | Removed | One I/Q result pair held until next completion; no raw capture or queue |
| S1/S2 statistics, records, timestamps | Removed | MCU computes calibration, variance, standard error and records |
| Original SPI protocol and register map | Replaced with a 16-address byte interface with burst reads | Existing SFE1 host driver is not compatible |
| SYNC input and multi-chip sequencer | Removed | No synchronized multi-chip start contract |
| Bandgap, VMID, guard, CAL standards, temperature sensor | Removed | External bias/reference/guard/calibration hardware as needed |
| Watchdog, BOD, EC DC-balance protection | Removed | External board/MCU must implement analog safety; reset/deselect masks digital outputs only |
| GF180 analog cells, SRAM and pad ring | Excluded | Standard SKY130 1.8 V logic core inside Tiny Tapeout harness |

The analog cuts are imposed by the standard 1×1 tile's lack of analog pins.
The digital reductions are the chosen implementation scope, rather than proof
that every removed digital feature is individually impossible to fit. After
routing, remaining area also has to cover buffering, clocks, power and routing.

A working sensor therefore needs a PCB analog front end. A bare chip and soil
electrodes cannot make an SFE1-equivalent measurement. This version is useful for
coherent excitation and 1-bit correlation experiments, not a drop-in SFE1 replacement.
