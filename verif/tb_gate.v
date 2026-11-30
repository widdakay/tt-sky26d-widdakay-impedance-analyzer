`timescale 1ns/1ps
module tb_gate;
 reg clk=0; always #25 clk=~clk;
 reg rst_n=0, ena=0;
 reg [7:0] ui=8'h02;
 wire [7:0] uo, uio_out, uio_oe;
 tt_um_widdakay_lockin_impedance dut(.ui_in(ui),.uo_out(uo),.uio_in(8'b0),
  .uio_out(uio_out),.uio_oe(uio_oe),.ena(ena),.clk(clk),.rst_n(rst_n));
 reg [7:0] r, lo, hi;
 integer mode=0, k;
 reg [15:0] lfsr=16'h5678;
 integer samples=0,ei=0,eq=0;
 reg was_busy=0, adc_value, ri, rq;
 always @(negedge clk) begin
   lfsr={lfsr[14:0],lfsr[15]^lfsr[13]^lfsr[12]^lfsr[10]};
   case(mode)
    0:ui[3]=0;
    1:ui[3]=1;
    2:ui[3]=uo[1];
    3:ui[3]=uo[2];
    default:ui[3]=lfsr[0];
   endcase
 end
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
 integer b;
 begin result=0;
  for(b=7;b>=0;b=b-1) begin ui[2]=data[b];cycles(8);ui[0]=1;
   cycles(8);result={result[6:0],uo[0]};ui[0]=0;end
 end
 endtask
 task transaction(input [7:0] cmd,input [7:0] data,output [7:0] result);
 reg [7:0] ignore;
 begin ui[1]=0;cycles(8);transfer(cmd,ignore);transfer(data,result);
  cycles(8);ui[1]=1;cycles(8);end
 endtask
 task wr(input [3:0] a,input [7:0] d);
 reg [7:0] ignore;transaction({4'b0,a},d,ignore);endtask
 task rd(input [3:0] a,output [7:0] d);transaction({4'h8,a},0,d);endtask
 task measure;
 begin wr(0,3);wait(uo[4]);cycles(2);
  if(samples!=256) $fatal(1,"Gate sample count %0d",samples);
  rd(4,lo);rd(5,hi);
  if($signed({hi,lo})!=ei) $fatal(1,"Gate I: %0d expected %0d",$signed({hi,lo}),ei);
  rd(6,lo);rd(7,hi);
  if($signed({hi,lo})!=eq) $fatal(1,"Gate Q: %0d expected %0d",$signed({hi,lo}),eq);
 end
 endtask
 initial begin
  cycles(4);rst_n=1;ena=1;cycles(8);
  rd(3,r);if(r!==8'hA1)$fatal(1,"Gate ID %h",r);
  wr(1,0);wr(2,0);wr(0,5);
  mode=0;measure();if(ei!=256)$fatal(1,"Gate positive endpoint");
  mode=1;measure();if(ei!=-256)$fatal(1,"Gate negative endpoint");
  wr(0,0);wr(1,8'h39);wr(2,8'h17);wr(0,5);
  for(k=2;k<6;k=k+1)begin mode=k;measure();end
  // Deselect mid-window: immediate safe outputs (uo[5] is the free-running clock).
  fork wr(0,3); begin wait(uo[3]); cycles(10); ena=0; #1;
    if(uo[4:0]!==0 || uo[7:6]!==0 || uio_out!==0 || uio_oe!==0)$fatal(1,"Gate deselect");
  end join
  // Forwarded clock keeps running while deselected; sample mid-phase (cell delays).
  @(negedge clk); #12.5 if(uo[5]!==1'b0)$fatal(1,"Gate forwarded clock low");
  #25 if(uo[5]!==1'b1)$fatal(1,"Gate forwarded clock high");
  ena=1;cycles(8);rd(0,r);if(r!==0)$fatal(1,"Gate restart status");
  rd(2,r);if(r!==8'h10)$fatal(1,"Gate deselect clears frequency");
  $display("PASS: pin-only gate test, SPI and 6 exact I/Q windows including +/-256 and random data, deselect, forwarded clock");
  $finish;
 end
 initial begin #20000000;$fatal(1,"Gate timeout");end
endmodule
