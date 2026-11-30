// SFE1-derived single-tile digital measurement engine. See docs/info.md.
`default_nettype none
module tt_um_widdakay_lockin_impedance (
    input wire [7:0] ui_in, output wire [7:0] uo_out,
    input wire [7:0] uio_in, output wire [7:0] uio_out,
    output wire [7:0] uio_oe, input wire ena, input wire clk, input wire rst_n
);
    // ena is quasi-static (project selection). It is folded into the one reset:
    // asynchronous assertion clears every flop (and so every output except the
    // forwarded clock) immediately; release is synchronized to clk.
    wire arst_n = rst_n & ena;
    reg reset_meta, reset_n;
    always @(posedge clk or negedge arst_n)
        if (!arst_n) begin reset_meta <= 0; reset_n <= 0; end
        else begin reset_meta <= 1; reset_n <= reset_meta; end
    // SPI is sampled in clk domain; each SCK half-period must be >= 8 clk.
    reg [1:0] sck_sync;
    reg [2:0] cs_sync;
    reg [1:0] mosi_sync;
    // Edge strobes are registered from one synchronizer stage earlier, so they
    // are high on exactly the same clk edge as sck_sync[1]&~sck_sync[2]&~cs_sync[2]
    // would be (old three-stage SCK chain), but are driven by a flop instead of a logic cone.
    reg shift_en, fall_en;
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            sck_sync <= 0; cs_sync <= 7; mosi_sync <= 0;
            shift_en <= 0; fall_en <= 0;
        end else begin
            sck_sync <= {sck_sync[0], ui_in[0]};
            cs_sync <= {cs_sync[1:0], ui_in[1]};
            mosi_sync <= {mosi_sync[0], ui_in[2]};
            shift_en <= sck_sync[0] & ~sck_sync[1] & ~cs_sync[1];
            fall_en <= ~sck_sync[0] & sck_sync[1] & ~cs_sync[1];
        end
    end
    reg [2:0] bit_count;
    reg command_seen;
    reg [6:0] rx_shift;
    reg [7:0] tx_shift;
    reg [3:0] address;
    reg read_mode;
    wire [7:0] rx_byte = {rx_shift[6:0], mosi_sync[1]};
    wire byte_done = shift_en && bit_count == 7;
    wire wr = byte_done && command_seen && !read_mode;
    reg [7:0] read_data;
    reg enabled, busy, done;
    reg [15:0] fword, phase;
    reg [7:0] sample_count;
    reg signed [9:0] sum_i, sum_q, result_i, result_q;
    // Reference outputs are flops driving the pins directly (glitch-free, matched).
    reg ref_i_o, ref_q_o;
    // Capture stage: the ADC bit and the pin references present before the same
    // clk edge, plus a valid flag. The accumulate stage uses them one edge later.
    reg adc_q, ref_i_d, ref_q_d, take, last;
    wire idle = !busy && !take;
    wire signed [9:0] next_i = sum_i + ((adc_q ^ ref_i_d) ? -10'sd1 : 10'sd1);
    wire signed [9:0] next_q = sum_q + ((adc_q ^ ref_q_d) ? -10'sd1 : 10'sd1);
    wire ctrl_wr = wr && address == 0;
    wire abort = ctrl_wr && !rx_byte[0];
    wire start = ctrl_wr && rx_byte[1] && rx_byte[0] && idle;
    wire enabled_n = ctrl_wr ? rx_byte[0] : enabled;
    wire [15:0] phase_n = (ctrl_wr && rx_byte[2] && idle) ? 16'd0
                        : enabled ? phase + fword : phase;
    always @* begin
        case (address)
            0: read_data = {5'b0, done, !idle, enabled};
            1: read_data = fword[7:0];
            2: read_data = fword[15:8];
            3: read_data = 8'hA1;
            4: read_data = result_i[7:0];
            5: read_data = {{6{result_i[9]}}, result_i[9:8]};
            6: read_data = result_q[7:0];
            7: read_data = {{6{result_q[9]}}, result_q[9:8]};
            default: read_data = 0;
        endcase
    end
    // One command byte and one data byte per CS assertion. Command: bit7 read,
    // bits6:4 zero, bits3:0 register. No burst or auto-increment.
    // shift_en/fall_en already imply CS low (they include ~cs_sync[1] one edge
    // earlier, i.e. ~cs_sync[2] now), so the shift registers are enabled directly
    // by those flops and only the frame counters are cleared by CS high.
    // tx_load is registered: bit_count/command_seen only change on shift_en
    // edges, at least 8 clk before the next fall_en, so it is always settled.
    reg tx_load;
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            rx_shift <= 0; address <= 0; read_mode <= 0;
        end else if (shift_en) begin
            rx_shift <= rx_byte[6:0];
            if (bit_count == 7 && !command_seen) begin
                address <= rx_byte[3:0];
                read_mode <= rx_byte[7];
            end
        end
    end
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            bit_count <= 0; command_seen <= 0; tx_shift <= 0; tx_load <= 0;
        end else begin
            tx_load <= bit_count == 0 && command_seen;
            if (cs_sync[2]) begin
                bit_count <= 0; command_seen <= 0; tx_shift <= 0;
            end else begin
                if (shift_en) begin
                    bit_count <= bit_count + 1'b1;
                    if (bit_count == 7) command_seen <= 1;
                end
                if (fall_en) begin
                    if (tx_load) tx_shift <= read_data;
                    else tx_shift <= {tx_shift[6:0], 1'b0};
                end
            end
        end
    end
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            enabled <= 0; busy <= 0; done <= 0;
            fword <= 16'h1000; phase <= 0; sample_count <= 0;
            sum_i <= 0; sum_q <= 0; result_i <= 0; result_q <= 0;
            ref_i_o <= 0; ref_q_o <= 0;
            adc_q <= 0; ref_i_d <= 0; ref_q_d <= 0; take <= 0; last <= 0;
        end else begin
            // NCO and references use the next-state values, so the pins always
            // show the phase/enable held in the registers (no one-clk lag after a
            // phase clear or enable). Each sample therefore sees phase 0 first
            // after control=7, and live references after control=3 from disabled.
            phase <= phase_n;
            enabled <= enabled_n;
            ref_i_o <= phase_n[15] & enabled_n;
            ref_q_o <= (phase_n[15] ^ phase_n[14]) & enabled_n; // MSB of phase + quarter
            if (wr && !enabled) begin
                if (address == 1) fword[7:0] <= rx_byte;
                if (address == 2) fword[15:8] <= rx_byte;
            end
            // Capture stage: one sample per edge while busy (uo[3] high).
            adc_q <= ui_in[3]; ref_i_d <= ref_i_o; ref_q_d <= ref_q_o;
            take <= busy; last <= busy && sample_count == 255;
            if (busy) begin
                sample_count <= sample_count + 1'b1;
                if (sample_count == 255) busy <= 0;
            end
            // Accumulate stage.
            if (take) begin
                sum_i <= next_i; sum_q <= next_q;
                if (last) begin
                    result_i <= next_i; result_q <= next_q; done <= 1;
                end
            end
            // Control actions take priority over sampling.
            if (ctrl_wr) begin
                if (abort) begin
                    // Abort discards the window in flight; old results stay.
                    busy <= 0; take <= 0; last <= 0;
                    if (take) begin
                        sum_i <= sum_i; sum_q <= sum_q;
                        result_i <= result_i; result_q <= result_q; done <= done;
                    end
                end
                if (start) begin
                    busy <= 1; done <= 0; sample_count <= 0;
                    sum_i <= 0; sum_q <= 0;
                end
            end
        end
    end
    // Every output except the forwarded clock comes straight from a flop that the
    // shared reset clears asynchronously. MISO is additionally gated by raw CSN.
    assign uo_out = {2'b00, clk, done, busy, ref_q_o, ref_i_o,
                     tx_shift[7] & ~ui_in[1]};
    assign uio_out = 0;
    assign uio_oe = 0;
    wire unused = &{1'b0, ui_in[7:4], uio_in};
endmodule
`default_nettype wire
