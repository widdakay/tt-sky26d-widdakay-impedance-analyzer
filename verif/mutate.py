#!/usr/bin/env python3
"""Mutation check for the independent testbench.

Applies one small deliberate bug at a time to src/project.v (read only; mutants are
written to build/verif/mutants/), runs `verif/run.sh spec` on each in parallel, and
reports whether the testbench catches it. A mutation whose pattern no longer exists
in the RTL is reported as SKIPPED so it can be updated after RTL edits.

Usage: verif/mutate.py [seed] [nrand]   (needs iverilog; or tools/eda.sh verif/mutate.py)
Env: JOBS (default 6) parallel simulations.
"""
import concurrent.futures as cf, os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MUTANTS = {
    # Ported from v1
    "m1_255_sample_window": [("(sample_count == 8'd255)", "(sample_count == 8'd254)")],
    "m2_q_uses_i_sign": [("wire sub_q = adc_q ^ sgn_q;", "wire sub_q = adc_q ^ sgn_i;")],
    "m3_no_sign_extend": [("res_valid ? {{3{sum_i[20]}}, sum_i}", "res_valid ? {3'b0, sum_i}")],
    "m4_q_inverted": [("(phase_n[15] ^ phase_n[14]) & enabled_n", "(phase_n[15] ~^ phase_n[14]) & enabled_n")],
    # Reachable in spec in v2 (WIN_SHIFT >= 1 keeps busy longer than one SPI frame).
    "m5_phase_clear_while_busy": [("(ctrl_wr && rx_byte[2] && idle)", "(ctrl_wr && rx_byte[2])")],
    "m6_nco_runs_while_disabled": [(": enabled ? (phase + fword) : phase;", ": (phase + fword);")],
    # v2 datapaths
    "m7_winshift3_gives_4": [("4'd3:    at_last_win = &win_count[2:0];", "4'd3:    at_last_win = &win_count[1:0];")],
    "m8_no_clamp_above_8": [("default: at_last_win = &win_count[7:0];", "default: at_last_win = 1'b1;")],
    "m9_sine_weight_entry": [("3'd3:    sin5_mag = 4'd10;", "3'd3:    sin5_mag = 4'd11;")],
    "m10_sine_no_fold": [("q = p[3] ? ~p[2:0] : p[2:0];", "q = p[2:0];")],
    "m11_sine_q_offset": [("phase_d + 5'd8;", "phase_d + 5'd7;")],
    "m12_rect_weight_2": [("sin5_mag(phase_d[3:0])   : 4'd1;", "sin5_mag(phase_d[3:0])   : 4'd2;")],
    "m13_dac_rom_entry": [("4'd7:    dac_mag = 6'd43;", "4'd7:    dac_mag = 6'd44;")],
    "m14_dac_polarity": [("{1'b1, dac_mag} : {1'b0, ~dac_mag}", "{1'b1, ~dac_mag} : {1'b0, dac_mag}")],
    "m15_dac_err_kept_disabled": [("else                     dac_err <= 7'd0;", "else                     dac_err <= dac_err;")],
    "m16_adc_neg_ignored": [("wire adc_mux = adc_neg ? adc_neg_q : ui_in[3];", "wire adc_mux = ui_in[3];")],
    "m17_burst_no_increment": [("address   <= address + 4'd1;", "address   <= address;")],
    "m18_cfg_not_locked": [("if (wr && !enabled) begin", "if (wr) begin")],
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
    with cf.ThreadPoolExecutor(max_workers=int(os.environ.get("JOBS", "6"))) as ex:
        res = list(ex.map(lambda kv: run(kv[0], kv[1], seed, nrand), MUTANTS.items()))
    for name, status, _ in res:
        print(f"{name:30s} {status}")
