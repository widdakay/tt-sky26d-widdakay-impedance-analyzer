![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Lock-in Impedance Front End — Tiny Tapeout SKY130 (TTSKY26d)

The digital lock-in core of an impedance-measurement system, in one Tiny Tapeout
tile. A 16-bit coherent NCO drives a square-wave excitation and a quadrature
reference. One external synchronous 1-bit ADC stream (for example from a
sigma-delta modulator) is I/Q-correlated against them over fixed 256-sample
windows. Results are read over a small SPI register interface.

**The chip does not measure impedance by itself.** The board supplies the
excitation driver, response sensing (for example a charge or transimpedance
amplifier), and the 1-bit modulator. A host MCU turns I/Q into magnitude and phase,
calibrates against known references, and switches between voltage and current
sensing, since there is one input channel. The excitation phase stays coherent
across windows, so sequential measurements can be compared.

| | |
|---|---|
| Top module | `tt_um_widdakay_lockin_impedance` |
| Tiles | 1×1 (161 × 111.52 µm), SKY130A, `sky130_fd_sc_hd` |
| Clock | 20 MHz target (50 ns constraint) |
| Interface | SPI mode 0 (≤ clk/16), 8-register byte map |
| Analog | None on chip: AFE, drivers, and ADC/modulator are on the PCB |

Datasheet (pinout, protocol, register map, timing, how to test): **[docs/info.md](docs/info.md)**.

![Architecture](docs/architecture.svg)

## Repository layout

```
src/project.v        RTL (single file, Tiny Tapeout wrapper included)
src/config.json      LibreLane config: TT template + 50 ns clock + slew-repair keys
info.yaml            Tiny Tapeout manifest and pinout
docs/info.md         Datasheet used by the TT docs build
docs/validation.md   Implementation and verification results
docs/scope.md        Scope relative to the full SFE1 architecture
docs/roadmap.md      Candidate upgrades within one tile
test/                cocotb test run by TT CI on RTL and gate level
verif/               Additional Icarus benches: self-check, spec-derived, mutation
tools/               EDA container wrapper and quick local precheck
.github/workflows/   Tiny Tapeout CI (gds, precheck, gl_test, viewer, docs, test)
```

## Quick start

All targets accept `EDA=tools/eda.sh` to run inside the
[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) container (started on
first use, repo mounted at `/work`). Without it, the tools must be on your `PATH`.

```sh
make EDA=tools/eda.sh check     # lint + cocotb RTL test + self-check + spec bench
make EDA=tools/eda.sh mutate    # confirm the spec bench catches deliberate RTL bugs
make EDA=tools/eda.sh synth     # Yosys area estimate
make help                       # all targets
```

### Hardening locally (same flow as CI)

Needs Docker, Python 3.11, and a checkout path **without spaces**: LibreLane 3.0.14
fails lint pre-processing on paths with spaces (CI is unaffected).

```sh
python3.11 -m venv venv && . venv/bin/activate
pip install librelane==3.0.14
make harden                     # clones tt-support-tools into tt/, runs LibreLane --dockerized
make precheck                   # geometric/pin subset of the TT precheck (needs gdstk)
make EDA=tools/eda.sh test-gl spec-gl
```

Outputs go to `runs/wokwi/`. Neither `runs/` nor `tt/` is tracked.

## Status

Built with the TTSKY26d toolchain (LibreLane 3.0.14, sky130 PDK `8afc8346`):
80.3% utilization; zero DRC, LVS, and antenna errors; zero setup, hold, slew, and cap
violations across nine corners; one count-only clock-root fanout warning. RTL and
gate-level tests pass; the spec bench catches 18/18 deliberate RTL mutations
(`docs/layout.jpg` still shows the v1 layout). The KLayout precheck decks run only in CI. See
[docs/validation.md](docs/validation.md).

![Layout](docs/layout.jpg)

Not yet submitted. To submit: enable **Settings → Pages → Source: GitHub Actions**,
push, wait for the `gds` workflow to pass, then submit at
[app.tinytapeout.com](https://app.tinytapeout.com/).

## Background

This design is a deliberately reduced, incompatible derivative of the GF180 SFE1
soil-sensor front end: its coherent excitation and measurement concept is kept,
and all of its analog circuitry and most of its digital sequencing are moved off
chip. [docs/scope.md](docs/scope.md) lists what was kept and what was cut.

## License

Apache-2.0. See [LICENSE](LICENSE).
