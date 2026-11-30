# Developer entry points. Tiny Tapeout CI does not use this file.
#
# Prefix tool runs with the EDA container:   make EDA=tools/eda.sh lint test spec
# Hardening needs LibreLane 3.0.14 (pip) and Docker, from a path without spaces.

TOP      := tt_um_widdakay_lockin_impedance
EDA      ?=
EDA_ABS  := $(if $(EDA),$(abspath $(EDA)))
PDK_ROOT ?= /foss/pdks
TT_REF   ?= main
LIB      := $(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
RUN      := runs/wokwi

.PHONY: help lint test test-gl selfcheck spec spec-gl mutate synth harden precheck check clean

help:
	@echo "lint       Verilator -Wall lint of src/project.v"
	@echo "test       cocotb test on RTL (same as the TT 'test' workflow)"
	@echo "test-gl    cocotb test on the hardened netlist (same as TT 'gl_test')"
	@echo "selfcheck  exhaustive self-checking Icarus bench"
	@echo "spec       independent spec-derived bench (SEED=, NRAND=)"
	@echo "spec-gl    spec bench on the hardened netlist"
	@echo "mutate     mutation check of the spec bench"
	@echo "synth      Yosys area estimate against sky130_fd_sc_hd (tt corner)"
	@echo "harden     full LibreLane flow via tt-support-tools (as CI does)"
	@echo "precheck   quick local subset of the TT precheck on $(RUN)"
	@echo "check      lint + test + selfcheck + spec"

lint:
	$(EDA) verilator --lint-only -Wall -Wno-DECLFILENAME --top-module $(TOP) src/project.v

test:
	cd test && $(EDA_ABS) make -B

test-gl:
	cp $(RUN)/final/pnl/$(TOP).pnl.v test/gate_level_netlist.v
	cd test && $(EDA_ABS) make -B GATES=yes

selfcheck:
	$(EDA) verif/run.sh selfcheck

SEED  ?= 1
NRAND ?= 300
spec:
	$(EDA) verif/run.sh spec $(SEED) $(NRAND)

spec-gl:
	$(EDA) verif/run.sh spec-gl $(RUN)/final/nl/$(TOP).nl.v $(SEED) $(NRAND)

mutate:
	$(EDA) verif/mutate.py $(SEED) 60

synth:
	mkdir -p build
	$(EDA) yosys -q -p 'read_liberty -lib $(LIB); read_verilog src/project.v; synth -top $(TOP); check -assert; dfflibmap -liberty $(LIB); abc -liberty $(LIB); opt_clean; tee -q -o build/synth_stat.txt stat -liberty $(LIB)'
	@grep -E 'Chip area|cells$$|sequential' build/synth_stat.txt

tt:
	git clone --depth 1 -b $(TT_REF) https://github.com/TinyTapeout/tt-support-tools tt
	pip install -r tt/requirements.txt

harden: tt
	./tt/tt_tool.py --create-user-config
	./tt/tt_tool.py --harden
	./tt/tt_tool.py --print-warnings --print-stats

precheck:
	tools/precheck_lite.py $(RUN)

check: lint test selfcheck spec

clean:
	rm -rf build test/sim_build test/results.xml test/tb.fst test/__pycache__ test/gate_level_netlist.v
