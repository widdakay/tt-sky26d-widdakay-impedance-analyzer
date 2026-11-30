// SFE1-derived v2: single-tile SKY130 coherent excitation and 1-bit I/Q engine.
// Features: 16-bit NCO; dual-mode excitation (7-bit quarter-wave 1st-order DS
// sine DAC or full-rate square bypass); multiplier-free 5-bit quarter-wave
// weighted-sine or rectangular correlation; programmable 1..256-window (256..65536
// sample) 21-bit signed accumulation; burst auto-increment SPI readout; and
// selectable posedge/negedge synchronous ADC capture. See docs/info.md.
`default_nettype none

module tt_um_widdakay_lockin_impedance (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    // ena is quasi-static (project selection) and folded into the shared reset:
    // async assertion clears control/outputs immediately; release is synchronized.
    wire arst_n = rst_n & ena;
    reg reset_meta, reset_n;
    always @(posedge clk or negedge arst_n) begin
        if (!arst_n) begin
            reset_meta <= 1'b0;
            reset_n    <= 1'b0;
        end else begin
            reset_meta <= 1'b1;
            reset_n    <= reset_meta;
        end
    end

    // SPI is sampled in clk domain; each SCK half-period must be >= 8 clk.
    reg [1:0] sck_sync;
    reg [2:0] cs_sync;
    reg [1:0] mosi_sync;
    reg shift_en, fall_en;
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            sck_sync  <= 2'b0;
            cs_sync   <= 3'b111;
            mosi_sync <= 2'b0;
            shift_en  <= 1'b0;
            fall_en   <= 1'b0;
        end else begin
            sck_sync  <= {sck_sync[0], ui_in[0]};
            cs_sync   <= {cs_sync[1:0], ui_in[1]};
            mosi_sync <= {mosi_sync[0], ui_in[2]};
            shift_en  <= sck_sync[0] & ~sck_sync[1] & ~cs_sync[1];
            fall_en   <= ~sck_sync[0] & sck_sync[1] & ~cs_sync[1];
        end
    end

    // SPI framing with auto-incrementing address for single-CSN burst reads.
    // Command byte: [7]=R/W (1=read, 0=write), [6:4]=0, [3:0]=start address.
    reg [2:0] bit_count;
    reg       command_seen;
    reg [6:0] rx_shift;
    reg [7:0] tx_shift;
    reg [3:0] address;
    reg       read_mode;
    reg       tx_load;

    wire [7:0] rx_byte   = {rx_shift[6:0], mosi_sync[1]};
    wire       byte_done = shift_en && (bit_count == 3'd7);
    wire       wr        = byte_done && command_seen && !read_mode;

    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            rx_shift  <= 7'b0;
            address   <= 4'b0;
            read_mode <= 1'b0;
        end else if (shift_en) begin
            rx_shift <= rx_byte[6:0];
            if (bit_count == 3'd7) begin
                if (!command_seen) begin
                    address   <= rx_byte[3:0];
                    read_mode <= rx_byte[7];
                end else if (read_mode) begin
                    address   <= address + 4'd1;
                end
            end
        end
    end

    reg [7:0] read_data;
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            bit_count    <= 3'b0;
            command_seen <= 1'b0;
            tx_shift     <= 8'b0;
            tx_load      <= 1'b0;
        end else begin
            tx_load <= (bit_count == 3'd0) && command_seen;
            if (cs_sync[2]) begin
                bit_count    <= 3'b0;
                command_seen <= 1'b0;
                tx_shift     <= 8'b0;
            end else begin
                if (shift_en) begin
                    bit_count <= bit_count + 3'd1;
                    if (bit_count == 3'd7) command_seen <= 1'b1;
                end
                if (fall_en) begin
                    if (tx_load) tx_shift <= read_data;
                    else         tx_shift <= {tx_shift[6:0], 1'b0};
                end
            end
        end
    end

    // Core control, 16-bit NCO, and power-of-2 multi-window state.
    // win_shift[3:0] = 0..8 selects 2^win_shift windows (1..256 windows = 256..65536 clk).
    // Values 9..15 clamp to 256 windows.
    reg        enabled, busy, done, res_valid;
    reg [15:0] fword, phase;
    reg [7:0]  sample_count;
    reg [3:0]  win_shift;
    reg [7:0]  win_count;

    // Configuration register (writable while disabled):
    // bit0: dac_en    (0 = square wave on uo[1], 1 = 7-bit 1st-order DS sine DAC)
    // bit1: sine_corr (0 = rectangular +/-1, 1 = 5-bit quarter-wave sine weights)
    // bit2: adc_neg   (0 = posedge clk capture, 1 = negedge clk capture via dfbbn_2)
    reg dac_en, sine_corr, adc_neg;

    // Capture-stage pipeline registers.
    reg       adc_q;
    reg [4:0] phase_d;
    reg       take, last_sample, last_win;
    reg       ref_i_o, ref_q_o;

    wire idle      = !busy && !take;
    wire ctrl_wr   = wr && (address == 4'd0);
    wire abort     = ctrl_wr && !rx_byte[0];
    wire start     = ctrl_wr && rx_byte[1] && rx_byte[0] && idle;
    wire enabled_n = ctrl_wr ? rx_byte[0] : enabled;
    wire [15:0] phase_n = (ctrl_wr && rx_byte[2] && idle) ? 16'd0
                        : enabled ? (phase + fword) : phase;

    // Power-of-2 window match: (2^win_shift - 1).
    reg at_last_win;
    always @* begin
        case (win_shift)
            4'd0:    at_last_win = 1'b1;            //   1 window  (   256 samples)
            4'd1:    at_last_win = win_count[0];    //   2 windows (   512 samples)
            4'd2:    at_last_win = &win_count[1:0]; //   4 windows ( 1,024 samples)
            4'd3:    at_last_win = &win_count[2:0]; //   8 windows ( 2,048 samples)
            4'd4:    at_last_win = &win_count[3:0]; //  16 windows ( 4,096 samples)
            4'd5:    at_last_win = &win_count[4:0]; //  32 windows ( 8,192 samples)
            4'd6:    at_last_win = &win_count[5:0]; //  64 windows (16,384 samples)
            4'd7:    at_last_win = &win_count[6:0]; // 128 windows (32,768 samples)
            default: at_last_win = &win_count[7:0]; // 256 windows (65,536 samples)
        endcase
    end

    // Dual-mode excitation on uo[1]:
    // 16-entry quarter-wave sine ROM -> 64 steps/cycle (spurs at 63f, 65f).
    // Subtractor-free offset binary aligned with phase_n[15] polarity:
    // phase_n[15]==0 -> {0, ~mag} (0..63), phase_n[15]==1 -> {1, mag} (64..127).
    reg  [6:0] dac_err;
    wire [3:0] dac_q = phase_n[14] ? ~phase_n[13:10] : phase_n[13:10];
    reg  [5:0] dac_mag;
    always @* begin
        case (dac_q)
            4'd0:    dac_mag = 6'd3;
            4'd1:    dac_mag = 6'd9;
            4'd2:    dac_mag = 6'd15;
            4'd3:    dac_mag = 6'd21;
            4'd4:    dac_mag = 6'd27;
            4'd5:    dac_mag = 6'd33;
            4'd6:    dac_mag = 6'd38;
            4'd7:    dac_mag = 6'd43;
            4'd8:    dac_mag = 6'd47;
            4'd9:    dac_mag = 6'd51;
            4'd10:   dac_mag = 6'd54;
            4'd11:   dac_mag = 6'd57;
            4'd12:   dac_mag = 6'd59;
            4'd13:   dac_mag = 6'd61;
            4'd14:   dac_mag = 6'd62;
            default: dac_mag = 6'd63;
        endcase
    end
    wire [6:0] dac_val = phase_n[15] ? {1'b1, dac_mag} : {1'b0, ~dac_mag};
    wire [7:0] dac_sum = {1'b0, dac_err} + {1'b0, dac_val};
    wire       exc_bit = dac_en ? dac_sum[7] : phase_n[15];

    // Selectable posedge vs negedge synchronous ADC input capture.
    // Under synthesis, instantiate sky130_fd_sc_hd__dfbbn_2 directly so CLK_N
    // stays a native clock-tree sink (dfrtn_1 is excluded in sky130 no_synth.cells).
    wire adc_neg_q;
`ifdef SYNTHESIS
    (* keep *) sky130_fd_sc_hd__dfbbn_2 u_adc_neg (
        .CLK_N   (clk),
        .D       (ui_in[3]),
        .Q       (adc_neg_q),
        .Q_N     (),
        .RESET_B (reset_n),
        .SET_B   (1'b1)
    );
`else
    reg adc_neg_r;
    always @(negedge clk or negedge reset_n) begin
        if (!reset_n) adc_neg_r <= 1'b0;
        else          adc_neg_r <= ui_in[3];
    end
    assign adc_neg_q = adc_neg_r;
`endif
    wire adc_mux = adc_neg ? adc_neg_q : ui_in[3];

    // Multiplier-free 5-bit quarter-wave sine correlation (N=32 mid-bin steps):
    // Magnitudes [2, 4, 7, 10, 12, 14, 15, 15] -> H3=-53.7dB, H5=-34.7dB,
    // H7=-41.7dB, H9=-57.6dB, H15=-41.8dB (first alias at 31f).
    // Valid at high FWORD (e.g., 0x4000 lands on 0/90/180/270 deg mid-bins).
    function automatic [3:0] sin5_mag(input [3:0] p);
        reg [2:0] q;
        begin
            q = p[3] ? ~p[2:0] : p[2:0];
            case (q)
                3'd0:    sin5_mag = 4'd2;
                3'd1:    sin5_mag = 4'd4;
                3'd2:    sin5_mag = 4'd7;
                3'd3:    sin5_mag = 4'd10;
                3'd4:    sin5_mag = 4'd12;
                3'd5:    sin5_mag = 4'd14;
                3'd6:    sin5_mag = 4'd15;
                default: sin5_mag = 4'd15;
            endcase
        end
    endfunction

    wire [4:0] phase_q_d = phase_d + 5'd8;
    wire       sgn_i     = phase_d[4];
    wire       sgn_q     = phase_q_d[4]; // equals phase_d[4] ^ phase_d[3]
    wire [3:0] mag_i     = sine_corr ? sin5_mag(phase_d[3:0])   : 4'd1;
    wire [3:0] mag_q     = sine_corr ? sin5_mag(phase_q_d[3:0]) : 4'd1;

    // 21-bit signed accumulators: max magnitude at 256 windows x 15 = 983,040
    // (< 2^20 = 1,048,576), so overflow is impossible in any mode or FWORD.
    // Sign-magnitude add/sub lets synthesis collapse upper bits to a half-adder.
    reg signed [20:0] sum_i, sum_q;
    wire sub_i = adc_q ^ sgn_i;
    wire sub_q = adc_q ^ sgn_q;
    wire [20:0] op_i = {{17{sub_i}}, sub_i ? ~mag_i : mag_i};
    wire [20:0] op_q = {{17{sub_q}}, sub_q ? ~mag_q : mag_q};
    wire signed [20:0] next_i = sum_i + $signed(op_i) + $signed({20'd0, sub_i});
    wire signed [20:0] next_q = sum_q + $signed(op_q) + $signed({20'd0, sub_q});

    wire at_last_sample = (sample_count == 8'd255);
    wire commit_last    = take && last_sample && last_win;

    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            enabled      <= 1'b0;
            busy         <= 1'b0;
            done         <= 1'b0;
            res_valid    <= 1'b0;
            fword        <= 16'h1000;
            phase        <= 16'd0;
            sample_count <= 8'd0;
            win_shift    <= 4'd0;
            win_count    <= 8'd0;
            dac_en       <= 1'b0;
            sine_corr    <= 1'b0;
            adc_neg      <= 1'b0;
            dac_err      <= 7'd0;
            ref_i_o      <= 1'b0;
            ref_q_o      <= 1'b0;
            adc_q        <= 1'b0;
            phase_d      <= 5'd0;
            take         <= 1'b0;
            last_sample  <= 1'b0;
            last_win     <= 1'b0;
        end else begin
            phase   <= phase_n;
            enabled <= enabled_n;
            if (enabled_n && dac_en) dac_err <= dac_sum[6:0];
            else                     dac_err <= 7'd0;
            ref_i_o <= exc_bit & enabled_n;
            ref_q_o <= (phase_n[15] ^ phase_n[14]) & enabled_n;

            // Configuration registers are locked while excitation is enabled.
            if (wr && !enabled) begin
                if (address == 4'd1) fword[7:0]  <= rx_byte;
                if (address == 4'd2) fword[15:8] <= rx_byte;
                if (address == 4'd4) win_shift   <= rx_byte[3:0];
                if (address == 4'd5) begin
                    dac_en    <= rx_byte[0];
                    sine_corr <= rx_byte[1];
                    adc_neg   <= rx_byte[2];
                end
            end

            // Capture stage.
            adc_q       <= adc_mux;
            phase_d     <= phase[15:11];
            take        <= busy;
            last_sample <= busy && at_last_sample;
            last_win    <= busy && at_last_win;

            if (busy) begin
                sample_count <= sample_count + 8'd1;
                if (at_last_sample) begin
                    if (at_last_win) busy <= 1'b0;
                    else             win_count <= win_count + 8'd1;
                end
            end

            if (commit_last && !abort) begin
                done      <= 1'b1;
                res_valid <= 1'b1;
            end

            // Control actions take priority over sampling.
            if (ctrl_wr) begin
                if (abort) begin
                    busy        <= 1'b0;
                    take        <= 1'b0;
                    last_sample <= 1'b0;
                    last_win    <= 1'b0;
                end else if (start) begin
                    busy         <= 1'b1;
                    done         <= 1'b0;
                    sample_count <= 8'd0;
                    win_count    <= 8'd0;
                end
            end
        end
    end

    // Non-reset datapath flops (dfxtp_2) for accumulators: cleared synchronously
    // on start; readout is gated to 0 by async-reset res_valid until first done.
    always @(posedge clk) begin
        if (start) begin
            sum_i <= 21'sd0;
            sum_q <= 21'sd0;
        end else if (take && !abort) begin
            sum_i <= next_i;
            sum_q <= next_q;
        end
    end

    // Sign-extended 24-bit readout registers (little-endian: addr 8..10 = I, 11..13 = Q).
    wire [23:0] i24 = res_valid ? {{3{sum_i[20]}}, sum_i} : 24'd0;
    wire [23:0] q24 = res_valid ? {{3{sum_q[20]}}, sum_q} : 24'd0;

    always @* begin
        case (address)
            4'd0:    read_data = {5'b0, done, !idle, enabled};
            4'd1:    read_data = fword[7:0];
            4'd2:    read_data = fword[15:8];
            4'd3:    read_data = 8'hA2;
            4'd4:    read_data = {4'b0, win_shift};
            4'd5:    read_data = {5'b0, adc_neg, sine_corr, dac_en};
            4'd8:    read_data = i24[7:0];
            4'd9:    read_data = i24[15:8];
            4'd10:   read_data = i24[23:16];
            4'd11:   read_data = q24[7:0];
            4'd12:   read_data = q24[15:8];
            4'd13:   read_data = q24[23:16];
            default: read_data = 8'd0;
        endcase
    end

    // Every output except the ungated forwarded clock comes from an async-reset flop.
    assign uo_out  = {2'b00, clk, done, busy, ref_q_o, ref_i_o, tx_shift[7] & ~ui_in[1]};
    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;
    wire _unused   = &{1'b0, ui_in[7:4], uio_in};
endmodule
`default_nettype wire
