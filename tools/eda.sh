#!/usr/bin/env bash
# Run a command inside the IIC-OSIC-TOOLS container with this repo mounted at /work.
# The container is started on first use and reused afterwards.
#   tools/eda.sh verif/run.sh spec 1 300
#   make EDA=tools/eda.sh lint test
# This is for iteration only: its LibreLane/PDK versions differ from the shuttle's.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${EDA_IMAGE:-hpretl/iic-osic-tools:latest}"
NAME="${EDA_CONTAINER:-tt-eda-$(basename "$ROOT")}"
if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker run -d --name "$NAME" --entrypoint /bin/sleep \
    -v "$ROOT:/work" -e PDK=sky130A "$IMAGE" infinity >/dev/null
fi
case "$PWD/" in "$ROOT"/*) REL="${PWD#"$ROOT"}" ;; *) REL="" ;; esac
printf -v CMD '%q ' "$@"
# Forward the variables verif/run.sh and verif/mutate.py read (docker exec does not).
ENVS=()
for v in DUT VVP NOCOMPILE JOBS; do
  if [ -n "${!v:-}" ]; then ENVS+=(-e "$v=${!v}"); fi
done
exec docker exec ${ENVS[@]+"${ENVS[@]}"} -w "/work$REL" "$NAME" bash -lc "$CMD"
