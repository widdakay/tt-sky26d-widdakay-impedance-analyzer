[![GDS](../../actions/workflows/gds.yaml/badge.svg?branch=main)](../../actions/workflows/gds.yaml) [![Docs](../../actions/workflows/docs.yaml/badge.svg?branch=main)](../../actions/workflows/docs.yaml) [![RTL tests](../../actions/workflows/test.yaml/badge.svg?branch=main)](../../actions/workflows/test.yaml)

# Lock-in Impedance Front End — Tiny Tapeout SKY130 (TTSKY26d)

The digital lock-in core of an impedance-measurement system, in one Tiny Tapeout
tile. A 16-bit coherent NCO generates square-wave or delta-sigma sine excitation
and a quadrature reference. The core correlates one external synchronous 1-bit
ADC stream using rectangular or sine weights over 256 to 65,536 samples. A
single SPI burst reads the two signed 24-bit results.

The board supplies the excitation driver, response sensing (for example a charge
or transimpedance amplifier), and the 1-bit modulator. A host MCU turns I/Q into magnitude and phase,
calibrates against known references, and switches between voltage and current
sensing, since there is one input channel. The excitation phase stays coherent
across windows, so sequential measurements can be compared.

| | |
|---|---|
| Top module | `tt_um_widdakay_lockin_impedance` |
| Tiles | 1×1 (161 × 111.52 µm), SKY130A, `sky130_fd_sc_hd` |
| Clock | 20 MHz target (50 ns constraint) |
| Interface | SPI mode 0 (≤ clk/16), 16 byte addresses, ID `0xA2` |
| External hardware | Excitation driver, analog front end, and ADC/modulator |

Datasheet (pinout, protocol, register map, timing, how to test): **[docs/info.md](docs/info.md)**.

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

## Verification and submission

See [validation results](docs/validation.md) for the 20 MHz physical checks and
functional tests. The `gds` workflow rebuilds the SKY130A layout and publishes
the `tt_submission` artifact. Check the GDS workflow, including precheck and
gate-level simulation, and the docs and RTL test workflows for the same commit.

![Layout](docs/layout.jpg)

Select that commit when submitting a project revision in the Tiny Tapeout portal.
[Tiny Tapeout submission guide](https://www.tinytapeout.com/guides/advanced-workshop/submit-your-design/)

## Background

This design is a deliberately reduced, incompatible derivative of the GF180 SFE1
soil-sensor front end: its coherent excitation and measurement concept is kept,
and all of its analog circuitry and most of its digital sequencing are moved off
chip. [docs/scope.md](docs/scope.md) lists what was kept and what was cut.

## License

Apache-2.0. See [LICENSE](LICENSE).
