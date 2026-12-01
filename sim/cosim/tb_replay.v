// Replays a stimulus file on src/project.v and writes uo_out[4:0] after every rising clk edge.
// One line per clk: hex {arst_n, ui3_fall, ui_in[7:0]} (10 bits). ui_in[3] is applied for the
// falling edge as ui3_fall, then as ui_in[3] for the rising edge. Used by sim/cosim/run.py.
`timescale 1ns/1ps
`default_nettype none
module tb_replay;
    reg  [7:0] ui_in = 8'h02;
    reg        rst_n = 1'b0, clk = 1'b0;
    wire [7:0] uo_out, uio_out, uio_oe;
    tt_um_widdakay_lockin_impedance dut (
        .ui_in(ui_in), .uo_out(uo_out), .uio_in(8'h00), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n));

    reg [9:0] mem [0:4194303];
    integer n, i, fo;
    reg [8*256-1:0] fin, fout;
    initial begin
        if (!$value$plusargs("in=%s", fin)) $fatal(1, "+in= missing");
        if (!$value$plusargs("out=%s", fout)) $fatal(1, "+out= missing");
        if (!$value$plusargs("n=%d", n)) $fatal(1, "+n= missing");
        $readmemh(fin, mem, 0, n - 1);
        fo = $fopen(fout, "w");
        for (i = 0; i < n; i = i + 1) begin
            // first half: inputs for the falling edge
            rst_n = mem[i][9];
            ui_in = {mem[i][7:4], mem[i][8], mem[i][2:0]};
            #10 clk = 1'b0;            // falling edge (clk already low on the first cycle)
            #5  ui_in[3] = mem[i][3];
            #10 clk = 1'b1;            // rising edge
            #2  $fwrite(fo, "%02h\n", uo_out[4:0]);
        end
        $fclose(fo);
        $finish;
    end
endmodule
`default_nettype wire
