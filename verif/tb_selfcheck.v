`timescale 1ns/1ps
module tb;
 reg clk=0; always #25 clk=~clk;
 reg rst_n=0, ena=0;
 reg [7:0] ui=8'h02;
 wire [7:0] uo, uio_out, uio_oe;
 tt_um_widdakay_lockin_impedance dut(ui,uo,8'b0,uio_out,uio_oe,ena,clk,rst_n);
 integer samples=0, expected_i=0, expected_q=0, windows=0;
 reg was_busy=0, was_done=0, adc_value, ri, rq;
 reg [15:0] old_phase, expected_phase;
 reg check_phase;
 reg [7:0] r;
 integer k, mode=0;
 // ADC data is stable before clk's rising edge, as required by the interface.
 always @(negedge clk) begin
   case(mode)
    0: ui[3]=0;
    1: ui[3]=1;
    2: ui[3]=uo[1];
    3: ui[3]=uo[2];
    default: ui[3]=$random;
   endcase
 end
 // Pin-level scoreboard: each edge with uo[3] high before it is one sample of
 // ui[3] against the uo[1]/uo[2] references present before that same edge.
 always @(posedge clk) begin
   adc_value=ui[3]; ri=uo[1]; rq=uo[2];
   if (uo[3]) begin
     samples=samples+1;
     expected_i=expected_i+((adc_value^ri) ? -1 : 1);
     expected_q=expected_q+((adc_value^rq) ? -1 : 1);
   end
   old_phase=dut.phase;
   check_phase=dut.reset_n;
   expected_phase=dut.enabled ? old_phase+dut.fword : old_phase;
   if(dut.ctrl_wr && dut.rx_byte[2] && dut.idle) expected_phase=0;
   #1;
   if(check_phase && dut.phase!==expected_phase) $fatal(1,"NCO phase increment/clear mismatch");
   if(uo[5]!==clk) $fatal(1,"Forwarded clock");
   if (!was_busy && uo[3]) begin samples=0; expected_i=0; expected_q=0; end
   if (!was_done && uo[4]) begin
     if (samples!=256) $fatal(1,"Sample count %0d",samples);
     if ($signed(dut.result_i)!=expected_i || $signed(dut.result_q)!=expected_q)
       $fatal(1,"Correlation mismatch I=%0d/%0d Q=%0d/%0d",$signed(dut.result_i),expected_i,$signed(dut.result_q),expected_q);
     windows=windows+1;
   end
   was_busy=uo[3]; was_done=uo[4];
 end
 task cycles(input integer n); repeat(n) @(negedge clk); endtask
 task transfer(input [7:0] data, output [7:0] result);
 integer b;
 begin
   result=0;
   for(b=7;b>=0;b=b-1) begin
     ui[2]=data[b]; cycles(8); ui[0]=1; cycles(8);
     result={result[6:0],uo[0]}; ui[0]=0;
   end
 end
 endtask
 task transaction(input [7:0] command,input [7:0] data,output [7:0] result);
 reg [7:0] ignored;
 begin
   ui[1]=0; cycles(8); transfer(command,ignored); transfer(data,result);
   cycles(8); ui[1]=1; cycles(8);
 end
 endtask
 task wr(input [3:0] addr,input [7:0] data);
 reg [7:0] ignored;
 transaction({4'b0,addr},data,ignored);
 endtask
 task rd(input [3:0] addr,output [7:0] data);
 transaction({4'h8,addr},0,data);
 endtask
 task measure;
 begin
   wr(0,3);
   wait(dut.done); cycles(2);
   rd(4,r); if(r!==dut.result_i[7:0]) $fatal(1,"SPI I low");
   rd(5,r); if(r!=={{6{dut.result_i[9]}},dut.result_i[9:8]}) $fatal(1,"SPI I high/sign");
   rd(6,r); if(r!==dut.result_q[7:0]) $fatal(1,"SPI Q low");
   rd(7,r); if(r!=={{6{dut.result_q[9]}},dut.result_q[9:8]}) $fatal(1,"SPI Q high/sign");
 end
 endtask
 initial begin
   cycles(4); rst_n=1; ena=1; cycles(8);
   if(uio_oe!==0 || uio_out!==0) $fatal(1,"Unused IO");
   rd(3,r); if(r!==8'hA1) $fatal(1,"ID %h",r);
   rd(1,r); if(r!==0) $fatal(1,"Default fword low");
   rd(2,r); if(r!==8'h10) $fatal(1,"Default fword high");
   // Zero frequency exercises both +/-256 accumulator boundaries and sign extension.
   wr(1,0); wr(2,0); wr(0,5);
   mode=0; measure(); if($signed(dut.result_i)!=256) $fatal(1,"+256");
   mode=1; measure(); if($signed(dut.result_i)!=-256) $fatal(1,"-256");
   // Frequency programming is locked while excitation is enabled.
   wr(2,8'h55); rd(2,r); if(r!==0) $fatal(1,"Frequency lock");
   wr(0,0); wr(1,8'h39); wr(2,8'h17); wr(0,5);
   for(k=2;k<7;k=k+1) begin mode=k; measure(); end
   // Incomplete SPI frame must not write a register.
   wr(0,0);
   ui[1]=0; cycles(8); transfer(8'h01,r); ui[1]=1; cycles(8);
   rd(1,r); if(r!==8'h39) $fatal(1,"Partial frame wrote data");
   rd(15,r); if(r!==0) $fatal(1,"Reserved read");
   wr(0,1);
   // Deselect while a measurement is active; verify abort and immediate safe pins.
   fork
     wr(0,3);
     begin wait(dut.busy); cycles(10); ena=0; #1;
       if(uo[4:0]!==0 || uo[7:6]!==0) $fatal(1,"Deselect output safety");
       cycles(2); if(dut.busy || dut.enabled || dut.done || dut.take) $fatal(1,"Deselect state");
       if(dut.fword!==16'h1000 || dut.result_i!==0) $fatal(1,"Deselect clears all state");
     end
   join
   ena=1; cycles(8); rd(0,r); if(r!==0) $fatal(1,"Restart status");
   // Writing control=0 after completion keeps done and the completed result.
   wr(1,8'h00); wr(2,8'h10); wr(0,5); mode=4; measure();
   begin : stop_check
     reg signed [9:0] keep_i;
     keep_i=dut.result_i; wr(0,0); rd(0,r);
     if(r!==8'h04 || dut.result_i!==keep_i) $fatal(1,"Stop keeps result %h",r);
   end
   // Async reset also forces output safety before the next active clock edge.
   wr(0,1); #5 rst_n=0; #1;
   if(uo[4:0]!==0 || uo[7:6]!==0) $fatal(1,"Reset output safety");
   cycles(4); rst_n=1; cycles(8); rd(2,r); if(r!==8'h10) $fatal(1,"Reset frequency");
   if(windows!=8) $fatal(1,"Window coverage %0d",windows);
   $display("PASS: 8 exact 256-sample I/Q windows, SPI, boundaries, lock, partial frame, stop, reset, deselect and forwarded clock");
   $finish;
 end
 initial begin #20000000; $fatal(1,"Timeout"); end
endmodule
