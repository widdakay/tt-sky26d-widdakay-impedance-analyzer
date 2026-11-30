#!/usr/bin/env python3
"""Mutation check for the independent testbench.

Applies one small deliberate bug at a time to src/project.v (read only; mutants are
written to build/verif/mutants/), runs `verif/run.sh spec` on each in parallel, and
reports whether the testbench catches it. A mutation whose pattern no longer exists
in the RTL is reported as SKIPPED so it can be updated after RTL edits.

Usage: verif/mutate.py [seed] [nrand]   (needs iverilog; or tools/eda.sh verif/mutate.py)
"""
import concurrent.futures as cf, os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MUTANTS = {
    "m1_255_sample_window": [("sample_count == 255;", "sample_count == 254;"),
                             ("if (sample_count == 255) busy", "if (sample_count == 254) busy")],
    "m2_q_uses_i_ref": [("(adc_q ^ ref_q_d)", "(adc_q ^ ref_i_d)")],
    "m3_no_sign_extend": [("5: read_data = {{6{result_i[9]}}, result_i[9:8]};",
                           "5: read_data = {6'b0, result_i[9:8]};")],
    "m4_q_inverted": [("(phase_n[15] ^ phase_n[14]) & enabled_n", "(phase_n[15] ~^ phase_n[14]) & enabled_n")],
    # Only reachable faster than the documented SPI timing: expect the in-spec
    # checks to pass and the out-of-spec informational test to flag it.
    "m5_phase_clear_while_busy": [("(ctrl_wr && rx_byte[2] && idle)", "(ctrl_wr && rx_byte[2])")],
    "m6_nco_runs_while_disabled": [(": enabled ? phase + fword : phase;", ": phase + fword;")],
}

def run(name, edits, seed, nrand):
    src = (ROOT / "src/project.v").read_text()
    for old, new in edits:
        if src.count(old) != 1:
            return name, "SKIPPED (pattern not found once; update mutate.py)", ""
        src = src.replace(old, new)
    out = ROOT / "build/verif/mutants"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.v").write_text(src)
    env = dict(os.environ, DUT=str(out / f"{name}.v"), VVP=str(out / f"{name}.vvp"))
    r = subprocess.run([str(ROOT / "verif/run.sh"), "spec", seed, nrand],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    log = r.stdout + r.stderr
    (out / f"{name}.log").write_text(log)
    in_spec_fail = "RESULT: FAIL" in log
    m = re.search(r"OUT_OF_SPEC_INFO\s+pass=\s*\d+\s+fail=\s*(\d+)", log)
    oos = bool(m and int(m.group(1)) > 0)
    return name, ("CAUGHT" if in_spec_fail else ("caught out-of-spec only" if oos else "NOT CAUGHT")), log

if __name__ == "__main__":
    seed = sys.argv[1] if len(sys.argv) > 1 else "1"
    nrand = sys.argv[2] if len(sys.argv) > 2 else "60"
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda kv: run(kv[0], kv[1], seed, nrand), MUTANTS.items()))
    for name, status, _ in res:
        print(f"{name:30s} {status}")
