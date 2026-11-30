# Additional verification

These Icarus benches complement the cocotb test in `../test/`, which is the one
Tiny Tapeout CI runs. They drive and check top-level pins only, so the same bench
runs unchanged on RTL and on gate-level netlists. Run them with `make` from the
repo root or with `verif/run.sh` directly. Prefix either with `tools/eda.sh` to
use the container.

| File | Purpose |
|---|---|
| `tb_selfcheck.v` | Exhaustive self-checking RTL bench (`make selfcheck`) |
| `tb_gate.v` | Compact pin-level bench for routed netlists, incl. sine weights, DS DAC and negedge capture (`verif/run.sh gate`) |
| `tb_spec.v` | Independent bench written from `docs/info.md` alone, with its own NCO, SPI and window reference model; fits fixed pipeline latencies once per run (`make spec`, `make spec-gl`) |
| `mutate.py` | Applies 18 deliberate RTL bugs and checks that `tb_spec.v` catches them (`make mutate`) |

`tb_spec.v` ends with `RESULT: PASS` or `RESULT: FAIL (n failing checks)`. A final
block of out-of-spec informational tests (SCK half-period of 3 clk) does not
affect the result; `+nooos` skips it. Seeds are independent, so several can run in
parallel (`NOCOMPILE=1` reuses the compiled bench).

Expected mutation result: all 18 are CAUGHT. (In v1, m5, phase clear while busy,
was only reachable out of spec; v2 integrations of 2+ windows outlast an SPI frame.)
`tools/eda.sh` forwards `DUT`, `VVP`, `NOCOMPILE` and `JOBS` into the container.
If the RTL changes, `mutate.py` reports a mutation whose pattern no longer matches
as SKIPPED.
