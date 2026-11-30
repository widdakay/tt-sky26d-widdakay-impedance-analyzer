#!/usr/bin/env bash
# Icarus benches beyond the cocotb test in test/. Needs iverilog/vvp on PATH
# (prefix with tools/eda.sh to use the container). Outputs go to build/verif/.
#
#   verif/run.sh selfcheck                           exhaustive self-checking RTL bench
#   verif/run.sh spec    [seed] [nrand] [+args]      spec-derived pin-only bench, RTL
#   verif/run.sh spec-gl [netlist] [seed] [nrand]    same bench on a gate-level netlist
#   verif/run.sh gate    [netlist]                   legacy pin-level bench, gate level
#
# netlist defaults to the local hardening output, runs/wokwi/final/nl/<top>.nl.v.
# Env: DUT overrides the RTL file; VVP the compiled bench; NOCOMPILE=1 reuses it;
#      PDK_ROOT (default /foss/pdks) locates the sky130_fd_sc_hd cell models.
# +nooos skips the spec bench's out-of-spec informational block.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
TOP=tt_um_widdakay_lockin_impedance
OUT=build/verif; mkdir -p "$OUT"
DUT="${DUT:-src/project.v}"
CELLS="${PDK_ROOT:-/foss/pdks}/sky130A/libs.ref/sky130_fd_sc_hd/verilog"
NL_DEFAULT="runs/wokwi/final/nl/$TOP.nl.v"

compile() { [ -n "${NOCOMPILE:-}" ] || iverilog -g2012 "$@"; }

MODE="${1:-}"; shift || true
case "$MODE" in
  selfcheck)
    VVP="${VVP:-$OUT/selfcheck.vvp}"
    compile -Wall -s tb -o "$VVP" "$DUT" verif/tb_selfcheck.v
    vvp -n "$VVP" ;;
  spec)
    VVP="${VVP:-$OUT/spec_rtl.vvp}"
    compile -Wall -s tb_indep -o "$VVP" "$DUT" verif/tb_spec.v
    vvp -n "$VVP" +seed="${1:-1}" +nrand="${2:-120}" "${@:3}" ;;
  spec-gl)
    NL="${1:-$NL_DEFAULT}"; VVP="${VVP:-$OUT/spec_gl.vvp}"
    compile -s tb_indep -o "$VVP" "$CELLS/primitives.v" "$CELLS/sky130_fd_sc_hd.v" "$NL" verif/tb_spec.v
    vvp -n "$VVP" +seed="${2:-1}" +nrand="${3:-120}" "${@:4}" ;;
  gate)
    NL="${1:-$NL_DEFAULT}"; VVP="${VVP:-$OUT/gate.vvp}"
    compile -s tb_gate -o "$VVP" "$CELLS/primitives.v" "$CELLS/sky130_fd_sc_hd.v" "$NL" verif/tb_gate.v
    vvp -n "$VVP" ;;
  *) sed -n '2,13p' "$0" >&2; exit 2 ;;
esac
