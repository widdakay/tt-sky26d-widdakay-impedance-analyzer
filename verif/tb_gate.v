// Compact pin-only bench for routed netlists (v2). Rectangular/square windows are
// checked against a pin scoreboard; sine weights, the DS DAC and negedge capture
// against values the datasheet fixes exactly.
`timescale 1ns/1ps
module tb_gate;
 reg clk=0; always #25 clk=~clk;
 reg rst_n=0, ena=0;
 reg [7:0] ui=8'h02;
 wire [7:0] uo, uio_out, uio_oe;
 tt_um_widdakay_lockin_impedance dut(.ui_in(ui),.uo_out(uo),.uio_in(8'b0),
  .uio_out(uio_out),.uio_oe(uio_oe),.ena(ena),.clk(clk),.rst_n(rst_n));
 reg [7:0] r;
 reg [7:0] b [0:15];
 integer mode=0, k, ones, x;
 reg [15:0] lfsr=16'h5678;
 integer samples=0,ei=0,eq=0;
 reg signed [23:0] vi, vq;
 reg was_busy=0, adc_value, ri, rq;
 always @(negedge clk) begin
   lfsr={lfsr[14:0],lfsr[15]^lfsr[13]^lfsr[12]^lfsr[10]};
   case(mode)
    0:ui[3]=0;
    1:ui[3]=1;
    2:ui[3]=uo[1];
    3:ui[3]=uo[2];
    6:;
    default:ui[3]=lfsr[0];
   endcase
 end
 // mode 6: copy of uo[1] 30 ns after the rising edge (after the falling edge)
 always @(posedge clk) if (mode == 6) #30 ui[3] = uo[1];
 // Pin-only scoreboard. References before the edge correspond to that sample.
 always @(posedge clk) begin
  adc_value=ui[3]; ri=uo[1]; rq=uo[2];
  if(uo[3]) begin samples=samples+1;
    ei=ei+((adc_value^ri)?-1:1);eq=eq+((adc_value^rq)?-1:1); end
  #1;
  if(!was_busy && uo[3]) begin samples=0;ei=0;eq=0;end
  was_busy=uo[3];
 end
 task cycles(input integer n); repeat(n) @(negedge clk); endtask
 task transfer(input [7:0] data,output [7:0] result);
 integer bi;
 begin result=0;
  for(bi=7;bi>=0;bi=bi-1) begin ui[2]=data[bi];cycles(8);ui[0]=1;
   cycles(8);result={result[6:0],uo[0]};ui[0]=0;end
 end
 endtask
 task xfer(input [7:0] cmd,input [7:0] data,input integer n);
 reg [7:0] first; integer i;
 begin ui[1]=0;cycles(8);transfer(cmd,first);
  if(first!==0)$fatal(1,"Gate first read byte %h",first);
  for(i=0;i<n;i=i+1) transfer(data,b[i]);
  cycles(8);ui[1]=1;cycles(8);end
 endtask
 task wr(input [3:0] a,input [7:0] d); xfer({4'b0,a},d,1); endtask
 task rd(input [3:0] a,output [7:0] d); begin xfer({4'h8,a},0,1); d=b[0]; end endtask
 task cfg(input [3:0] ws,input [2:0] c); begin wr(4,ws); wr(5,c); end endtask
 // run one integration and burst-read the results into vi/vq
 task integrate(input integer n);
 begin wr(0,3);wait(uo[4]);cycles(2);
  if(samples!=n) $fatal(1,"Gate sample count %0d expected %0d",samples,n);
  xfer(8'h88,0,6); vi={b[2],b[1],b[0]}; vq={b[5],b[4],b[3]};
 end
 endtask
 task measure(input integer n);
 begin integrate(n);
  if(vi!=ei) $fatal(1,"Gate I: %0d expected %0d",vi,ei);
  if(vq!=eq) $fatal(1,"Gate Q: %0d expected %0d",vq,eq);
 end
 endtask
 initial begin
  cycles(4);rst_n=1;ena=1;cycles(8);
  rd(3,r);if(r!==8'hA2)$fatal(1,"Gate ID %h",r);
  xfer(8'h80,0,16);
  for(k=0;k<16;k=k+1) if(b[k]!==((k==2)?8'h10:(k==3)?8'hA2:8'h00))$fatal(1,"Gate default reg %0d = %h",k,b[k]);
  // F=0: +/-256 endpoints; then 512-sample windows on an odd FWORD
  wr(1,0);wr(2,0);wr(0,5);
  mode=0;measure(256);if(ei!=256)$fatal(1,"Gate positive endpoint");
  mode=1;measure(256);if(ei!=-256)$fatal(1,"Gate negative endpoint");
  wr(0,0);wr(1,8'h39);wr(2,8'h17);cfg(1,0);wr(0,5);
  for(k=2;k<6;k=k+1)begin mode=k;measure(512);end
  // sine weights at F=0 (phase 0): I bin 0 weight 2, Q bin 8 weight 15
  wr(0,0);wr(1,0);wr(2,0);cfg(0,2);wr(0,5);
  mode=1;integrate(256);
  if(vi!=-512 || vq!=-3840)$fatal(1,"Gate sine weights: I=%0d Q=%0d expected -512/-3840",vi,vq);
  // DS DAC: 46 whole periods at F=0x0400 hold 1460 +/- 1 ones on uo[1]
  wr(0,0);wr(1,0);wr(2,8'h04);cfg(0,1);wr(0,5);cycles(100);
  ones=0; for(x=0;x<46*64;x=x+1) begin @(posedge clk); #1 ones=ones+uo[1]; end
  if(ones<1459 || ones>1461)$fatal(1,"Gate DS DAC density %0d",ones);
  // negedge capture: uo[1] copied 30 ns after the edge at F=0x8000 flips sign
  wr(0,0);wr(1,0);wr(2,8'h80);cfg(0,0);wr(0,5);
  mode=6;integrate(256);if(vi!=256)$fatal(1,"Gate posedge capture %0d",vi);
  wr(0,0);cfg(0,4);wr(0,5);
  mode=6;integrate(256);if(vi!=-256)$fatal(1,"Gate negedge capture %0d",vi);
  // Deselect mid-window: immediate safe outputs (uo[5] is the free-running clock).
  mode=0;
  fork wr(0,3); begin wait(uo[3]); cycles(10); ena=0; #1;
    if(uo[4:0]!==0 || uo[7:6]!==0 || uio_out!==0 || uio_oe!==0)$fatal(1,"Gate deselect");
  end join
  @(negedge clk); #12.5 if(uo[5]!==1'b0)$fatal(1,"Gate forwarded clock low");
  #25 if(uo[5]!==1'b1)$fatal(1,"Gate forwarded clock high");
  ena=1;cycles(8);rd(0,r);if(r!==0)$fatal(1,"Gate restart status");
  xfer(8'h81,0,13);
  for(k=0;k<13;k=k+1) if(b[k]!==((k==1)?8'h10:(k==2)?8'hA2:8'h00))$fatal(1,"Gate deselect clears reg %0d = %h",k+1,b[k]);
  $display("PASS: pin-only gate test, SPI single/burst, rectangular windows (256/512) incl. +/-256 and random data, sine weights, DS DAC density, negedge capture, deselect, forwarded clock");
  $finish;
 end
 initial begin #50000000;$fatal(1,"Gate timeout");end
endmodule
