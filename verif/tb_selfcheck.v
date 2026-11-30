// Self-checking RTL bench (white box: peeks at dut.phase / dut.enabled etc.).
// Own scoreboard for every integration (rectangular and sine weights, posedge and
// negedge capture, 1..256 windows), own DS-DAC model checked on every clk, NCO
// increment/clear, SPI single and burst reads, locks, partial frames, abort, stop,
// reset and deselect, and the documented +/-983,040 accumulator extreme.
`timescale 1ns/1ps
module tb;
 reg clk=0; always #25 clk=~clk;
 reg rst_n=0, ena=0;
 reg [7:0] ui=8'h02;
 wire [7:0] uo, uio_out, uio_oe;
 tt_um_widdakay_lockin_impedance dut(ui,uo,8'b0,uio_out,uio_oe,ena,clk,rst_n);

 integer samples=0, exp_i=0, exp_q=0, windows=0, k, mode=0;
 reg was_busy=0, was_done=0, s, neg_s=0, check_phase, exp_uo1, uo1_valid=0;
 reg [15:0] old_phase, expected_phase, pn;
 reg [6:0] err=0;
 reg [7:0] r, sum8;
 reg [7:0] b [0:15];

 // ADC changes 10 ns after the falling edge: stable for both capture edges.
 always @(negedge clk) begin
   neg_s = ui[3];
   #10;
   case(mode)
    0: ui[3]=0;
    1: ui[3]=1;
    2: ui[3]=uo[1];
    3: ui[3]=uo[2];
    4: ui[3]=~ui[3];
    default: ui[3]=$random;
   endcase
 end

 function integer w5(input [3:0] p);
   reg [2:0] j;
   begin j = p[3] ? 3'd7 - p[2:0] : p[2:0];
     case (j) 0: w5=2; 1: w5=4; 2: w5=7; 3: w5=10; 4: w5=12; 5: w5=14; default: w5=15; endcase end
 endfunction
 function [6:0] dacv(input [15:0] p);
   reg [3:0] j; reg [5:0] m;
   begin j = p[14] ? 4'd15 - p[13:10] : p[13:10];
     case (j) 0:m=3; 1:m=9; 2:m=15; 3:m=21; 4:m=27; 5:m=33; 6:m=38; 7:m=43;
              8:m=47; 9:m=51; 10:m=54; 11:m=57; 12:m=59; 13:m=61; 14:m=62; default:m=63; endcase
     dacv = p[15] ? 7'd64 + m : 7'd63 - m; end
 endfunction
 function integer nwin(input [3:0] ws); nwin = 256 << ((ws > 8) ? 8 : ws); endfunction

 always @(posedge clk) begin : sb
   reg [4:0] ki, kq; integer wi, wq;
   // values before this edge (non-blocking updates not yet applied)
   s = dut.adc_neg ? neg_s : ui[3];
   if (uo[3]) begin
     samples = samples + 1;
     ki = dut.phase[15:11]; kq = ki + 5'd8;
     wi = dut.sine_corr ? w5(ki[3:0]) : 1; wq = dut.sine_corr ? w5(kq[3:0]) : 1;
     exp_i = exp_i + ((s == ki[4]) ? wi : -wi);
     exp_q = exp_q + ((s == kq[4]) ? wq : -wq);
   end
   old_phase = dut.phase;
   check_phase = dut.reset_n;
   expected_phase = dut.enabled ? old_phase + dut.fword : old_phase;
   if (dut.ctrl_wr && dut.rx_byte[2] && dut.idle) expected_phase = 0;
   // own DS DAC model on the next-state phase
   pn = expected_phase;
   sum8 = {1'b0, err} + {1'b0, dacv(pn)};
   exp_uo1 = dut.enabled_n & (dut.dac_en ? sum8[7] : pn[15]);
   err = (dut.enabled_n && dut.dac_en) ? sum8[6:0] : 7'd0;
   uo1_valid = dut.reset_n;
   #1;
   if (check_phase && dut.phase !== expected_phase) $fatal(1, "NCO phase increment/clear mismatch");
   if (uo1_valid && uo[1] !== exp_uo1) $fatal(1, "uo[1] %b expected %b (dac_en=%0d)", uo[1], exp_uo1, dut.dac_en);
   if (check_phase && uo[2] !== ((pn[15] ^ pn[14]) & dut.enabled)) $fatal(1, "Q reference");
   if (uo[5] !== clk) $fatal(1, "Forwarded clock");
   if (!was_busy && uo[3]) begin samples = 0; exp_i = 0; exp_q = 0; end
   if (!was_done && uo[4]) begin
     if (samples != nwin(dut.win_shift)) $fatal(1, "Sample count %0d expected %0d", samples, nwin(dut.win_shift));
     if (dut.sum_i != exp_i || dut.sum_q != exp_q)
       $fatal(1, "Correlation mismatch I=%0d/%0d Q=%0d/%0d", dut.sum_i, exp_i, dut.sum_q, exp_q);
     windows = windows + 1;
   end
   was_busy = uo[3]; was_done = uo[4];
 end
 always @(negedge rst_n or negedge ena) err = 0;

 task cycles(input integer n); repeat(n) @(negedge clk); endtask
 task transfer(input [7:0] data, output [7:0] result);
 integer bi;
 begin
   result = 0;
   for (bi = 7; bi >= 0; bi = bi - 1) begin
     ui[2] = data[bi]; cycles(8); ui[0] = 1; cycles(8);
     result = {result[6:0], uo[0]}; ui[0] = 0;
   end
 end
 endtask
 // command + n data bytes in one CSN assertion; b[0..n-1] = returned data bytes
 task xfer(input [7:0] command, input [7:0] data, input integer n);
 reg [7:0] first; integer i;
 begin
   ui[1] = 0; cycles(8); transfer(command, first);
   if (first !== 0) $fatal(1, "First read byte %h", first);
   for (i = 0; i < n; i = i + 1) transfer(data, b[i]);
   cycles(8); ui[1] = 1; cycles(8);
 end
 endtask
 task wr(input [3:0] addr, input [7:0] data); xfer({4'b0, addr}, data, 1); endtask
 task rd(input [3:0] addr, output [7:0] data); begin xfer({4'h8, addr}, 0, 1); data = b[0]; end endtask
 task cfg(input [3:0] ws, input [2:0] c); begin wr(4, ws); wr(5, c); end endtask

 // read results with a 6-byte burst and compare with the accumulators and scoreboard
 task check_results;
 reg signed [23:0] vi, vq;
 begin
   xfer(8'h88, 0, 6);
   vi = {b[2], b[1], b[0]}; vq = {b[5], b[4], b[3]};
   if (vi !== {{3{dut.sum_i[20]}}, dut.sum_i} || vq !== {{3{dut.sum_q[20]}}, dut.sum_q})
     $fatal(1, "SPI result %0d/%0d vs accumulators %0d/%0d", vi, vq, dut.sum_i, dut.sum_q);
   if (vi != exp_i || vq != exp_q) $fatal(1, "SPI result %0d/%0d vs scoreboard %0d/%0d", vi, vq, exp_i, exp_q);
 end
 endtask
 task measure;
 begin
   wr(0, 3);
   wait (dut.done); cycles(2);
   check_results;
 end
 endtask

 initial begin
   cycles(4); rst_n = 1; ena = 1; cycles(8);
   if (uio_oe !== 0 || uio_out !== 0) $fatal(1, "Unused IO");
   rd(3, r); if (r !== 8'hA2) $fatal(1, "ID %h", r);
   // defaults over a full 16-byte burst (wraps back to 0)
   xfer(8'h80, 0, 16);
   for (k = 0; k < 16; k = k + 1)
     if (b[k] !== ((k == 2) ? 8'h10 : (k == 3) ? 8'hA2 : 8'h00)) $fatal(1, "Default reg %0d = %h", k, b[k]);
   // WIN_SHIFT/CFG keep only their documented bits
   cfg(4'hF, 3'h7); wr(4, 8'hFA); wr(5, 8'hFD);
   rd(4, r); if (r !== 8'h0A) $fatal(1, "WIN_SHIFT readback %h", r);
   rd(5, r); if (r !== 8'h05) $fatal(1, "CFG readback %h", r);
   cfg(0, 0);
   // Zero frequency: rectangular +/-N boundaries over 1, 2 and 8 windows
   wr(1, 0); wr(2, 0);
   for (k = 0; k < 3; k = k + 1) begin
     wr(0, 0); cfg((k == 2) ? 3 : k, 0); wr(0, 5);
     mode = 0; measure(); if (dut.sum_i != nwin(dut.win_shift)) $fatal(1, "+N");
     mode = 1; measure(); if (dut.sum_i != -nwin(dut.win_shift)) $fatal(1, "-N");
   end
   // Locks while enabled
   wr(2, 8'h55); rd(2, r); if (r !== 0) $fatal(1, "Frequency lock");
   wr(4, 8'h07); rd(4, r); if (r !== 3) $fatal(1, "WIN_SHIFT lock");
   wr(5, 8'h07); rd(5, r); if (r !== 0) $fatal(1, "CFG lock");
   // Every CFG, every ADC mode, odd FWORD, single windows
   for (k = 0; k < 8*6; k = k + 1) begin
     if (k % 6 == 0) begin wr(0, 0); wr(1, 8'h39); wr(2, 8'h17); cfg(0, k / 6); wr(0, 5); end
     mode = k % 6; measure();
   end
   // Multi-window lengths 4..256 windows, with every CFG combination
   for (k = 2; k <= 9; k = k + 1) begin
     wr(0, 0); wr(1, 8'h00); wr(2, 8'h04 + k); cfg(k, k % 8); wr(0, 5);
     mode = 5; measure();
   end
   // Accumulator extreme: park the phase in bin 7 (weight 15), then F=0, 256 windows, sine.
   wr(0, 0); cfg(0, 0); wr(1, 1); wr(2, 0); wr(0, 5);
   wait (dut.phase == 16'h3800); wr(0, 0);
   if (dut.phase[15:11] != 7) $fatal(1, "Phase parking %h", dut.phase);
   wr(1, 0); cfg(8, 2); wr(0, 1);
   mode = 1; measure(); if (dut.sum_i != -983040) $fatal(1, "Extreme -983040: %0d", dut.sum_i);
   if (b[2] !== 8'hF1) $fatal(1, "Extreme sign extension %h", b[2]);
   mode = 0; measure(); if (dut.sum_i != 983040) $fatal(1, "Extreme +983040: %0d", dut.sum_i);
   // Incomplete SPI frame must not write a register.
   wr(0, 0);
   ui[1] = 0; cycles(8); transfer(8'h01, r); ui[1] = 1; cycles(8);
   rd(1, r); if (r !== 8'h00) $fatal(1, "Partial frame wrote data");
   rd(15, r); if (r !== 0) $fatal(1, "Reserved read");
   // start and phase clear while busy are ignored; control=0 aborts
   wr(1, 8'h00); wr(2, 8'h10); cfg(2, 0); wr(0, 5); mode = 5;
   wr(0, 3); wr(0, 3); wr(0, 7);
   if (!dut.busy) $fatal(1, "Busy lost after ignored writes");
   wait (dut.done); cycles(2); check_results;
   wr(0, 3); cycles(100); wr(0, 0); cycles(2);
   if (dut.busy || dut.take || dut.done || uo[3] || uo[4]) $fatal(1, "Abort state");
   wr(0, 5);
   // Deselect while a measurement is active; verify abort and immediate safe pins.
   fork
     wr(0, 3);
     begin wait (dut.busy); cycles(10); ena = 0; #1;
       if (uo[4:0] !== 0 || uo[7:6] !== 0) $fatal(1, "Deselect output safety");
       cycles(2); if (dut.busy || dut.enabled || dut.done || dut.take || dut.res_valid) $fatal(1, "Deselect state");
       if (dut.fword !== 16'h1000 || dut.win_shift !== 0 || {dut.adc_neg, dut.sine_corr, dut.dac_en} !== 0)
         $fatal(1, "Deselect clears all state");
     end
   join
   ena = 1; cycles(8); rd(0, r); if (r !== 0) $fatal(1, "Restart status");
   xfer(8'h88, 0, 6); for (k = 0; k < 6; k = k + 1) if (b[k] !== 0) $fatal(1, "Results not zero after deselect");
   // Writing control=0 after completion keeps done and the completed result.
   wr(0, 5); mode = 4; measure();
   begin : stop_check
     reg signed [20:0] keep_i;
     keep_i = dut.sum_i; wr(0, 0); rd(0, r);
     if (r !== 8'h04 || dut.sum_i !== keep_i) $fatal(1, "Stop keeps result %h", r);
   end
   // Async reset also forces output safety before the next active clock edge.
   wr(0, 1); #5 rst_n = 0; #1;
   if (uo[4:0] !== 0 || uo[7:6] !== 0) $fatal(1, "Reset output safety");
   cycles(4); rst_n = 1; cycles(8); rd(2, r); if (r !== 8'h10) $fatal(1, "Reset frequency");
   if (windows != 6 + 48 + 8 + 2 + 1 + 1) $fatal(1, "Window coverage %0d", windows);
   $display("PASS: %0d exact integrations (all CFG modes, 1..256 windows, +/-983040), DS DAC every clk, SPI single/burst, locks, partial frame, busy-ignore, abort, stop, reset, deselect, forwarded clock", windows);
   $finish;
 end
 initial begin #400000000; $fatal(1, "Timeout"); end
endmodule
