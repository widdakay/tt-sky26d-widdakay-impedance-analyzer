// Independent black-box testbench for tt_um_widdakay_lockin_impedance (v2), written only
// from docs/info.md. Drives/observes pins only. Works for RTL and for the
// (power-pin-less) gate netlist.
//   +seed=N   main random seed (default 1)
//   +nrand=N  randomized iterations (default 120)
//   +nooos    skip out-of-spec informational tests
`timescale 1ns/1ps
`default_nettype none
module tb_indep;
  localparam integer MASK = 18'h3FFFF;           // obs ring buffer (262144 cycles)

  reg clk = 0, rst_n = 1, ena = 1;
  reg sck = 0, csn = 1, mosi = 0, adc = 0;
  reg [3:0] ui_hi = 4'h0;
  reg [7:0] uio_in = 8'h00;
  wire [7:0] ui_in = {ui_hi, adc, mosi, csn, sck};
  wire [7:0] uo, uio_out, uio_oe;

  tt_um_widdakay_lockin_impedance dut (.ui_in(ui_in), .uo_out(uo), .uio_in(uio_in), .uio_out(uio_out),
                         .uio_oe(uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));

  // ------------------------------------------------------------------ check bookkeeping
  localparam C_PINS=0, C_CLK=1, C_MISO_IDLE=2, C_RDHDR=3, C_RSTDEF=4, C_ID=5, C_RSVD=6, C_ROWR=7,
             C_FWRW=8, C_FWLOCK=9, C_PARTIAL=10, C_NCO=11, C_PERIOD=12, C_FREEZE=13, C_WINLEN=14,
             C_WINRES=15, C_FMT=16, C_RDYTIM=17, C_RDYHOLD=18, C_STATUS=19, C_STARTIGN=20,
             C_UNEXPWIN=21, C_STARTLAT=22, C_RSTIMM=23, C_CTRL0=24, C_B2B=25, C_WINTMO=26,
             C_AMBIG=27, C_OOS=28, C_CALIB=29, C_RSTSPI=30, C_CFG=31, C_BURST=32, C_DAC=33,
             C_ABORT=34, C_MULTIWIN=35, C_SINECORR=36, C_ADCNEG=37, NC=38;
  integer npass [0:NC-1];
  integer nfail [0:NC-1];
  reg [8*22:1] cname [0:NC-1];
  reg oos_mode = 0;        // failures go to C_OOS (informational) while set
  reg ambig_mode = 0;      // failures go to C_AMBIG while set
  integer i_;
  initial begin
    for (i_=0;i_<NC;i_=i_+1) begin npass[i_]=0; nfail[i_]=0; end
    cname[C_PINS]="PINS_UNUSED_ZERO"; cname[C_CLK]="UO5_FWD_CLOCK"; cname[C_MISO_IDLE]="MISO_LOW_OUTSIDE_CS";
    cname[C_RDHDR]="READ_FIRST_BYTE_ZERO"; cname[C_RSTDEF]="RESET_DEFAULTS"; cname[C_ID]="ID_0xA2";
    cname[C_RSVD]="RESERVED_READ_ZERO"; cname[C_ROWR]="RO_WRITES_IGNORED"; cname[C_FWRW]="FWORD_RW";
    cname[C_FWLOCK]="FWORD_LOCK_ENABLED"; cname[C_PARTIAL]="PARTIAL_FRAME"; cname[C_NCO]="NCO_IQ_SEQUENCE";
    cname[C_PERIOD]="NCO_PERIOD_QUADRATURE"; cname[C_FREEZE]="NCO_HOLD_DISABLED"; cname[C_WINLEN]="WINDOW_LENGTH";
    cname[C_WINRES]="WINDOW_RESULT"; cname[C_FMT]="RESULT_RANGE_SIGNEXT"; cname[C_RDYTIM]="READY_TIMING";
    cname[C_RDYHOLD]="READY_HOLD_CLEAR"; cname[C_STATUS]="STATUS_REG"; cname[C_STARTIGN]="START_IGNORED";
    cname[C_UNEXPWIN]="NO_SPURIOUS_WINDOW"; cname[C_STARTLAT]="START_LATENCY_CONST"; cname[C_RSTIMM]="RESET_IMMEDIATE";
    cname[C_CTRL0]="CONTROL0_KEEPS_DONE"; cname[C_B2B]="BACK_TO_BACK"; cname[C_WINTMO]="WINDOW_OCCURS";
    cname[C_AMBIG]="AMBIGUOUS_DOC_ITEMS"; cname[C_OOS]="OUT_OF_SPEC_INFO"; cname[C_CALIB]="NCO_LATENCY_FIT";
    cname[C_RSTSPI]="SPI_IGNORED_IN_RESET"; cname[C_CFG]="CFG_WINSHIFT_RW_LOCK"; cname[C_BURST]="BURST_READ";
    cname[C_DAC]="DS_DAC_SEQUENCE"; cname[C_ABORT]="ABORT_IN_FLIGHT"; cname[C_MULTIWIN]="MULTI_WINDOW";
    cname[C_SINECORR]="SINE_WEIGHTS"; cname[C_ADCNEG]="ADC_NEGEDGE_CAPTURE";
  end

  integer cyc = 0;
  integer dbg_from = -1, dbg_to = -1;   // +dbgfrom= +dbgto= trace control writes in a cycle range
  task chk(input integer id, input ok, input string msg);
    integer cid;
    begin
      cid = oos_mode ? C_OOS : (ambig_mode ? C_AMBIG : id);
      if (ok) npass[cid] = npass[cid] + 1;
      else begin
        nfail[cid] = nfail[cid] + 1;
        if (nfail[cid] <= 12)
          $display("%s [%0s%0s] t=%0t cyc=%0d: %0s", (oos_mode||ambig_mode) ? "INFO" : "FAIL",
                   cname[cid], (cid!=id) ? {"/",cname[id]} : "", $time, cyc, msg);
      end
    end
  endtask

  // ------------------------------------------------------------------ random
  reg [31:0] rs_main = 32'd1;
  function [31:0] urand(input integer dummy);
    begin
      rs_main = rs_main ^ (rs_main << 13); rs_main = rs_main ^ (rs_main >> 17); rs_main = rs_main ^ (rs_main << 5);
      urand = rs_main;
    end
  endfunction

  // ------------------------------------------------------------------ model register state
  reg m_en = 0, m_done = 0, m_res_ok = 1;
  reg [15:0] m_F = 16'h1000;
  reg [3:0] m_ws = 0;
  reg [2:0] m_cfg = 0;
  wire m_dac = m_cfg[0], m_sine = m_cfg[1], m_neg = m_cfg[2];
  integer m_resI = 0, m_resQ = 0, m_resN = 256;
  reg m_res_sine = 0;
  function integer win_len(input [3:0] ws);
    begin win_len = 256 << ((ws > 4'd8) ? 8 : ws); end
  endfunction

  // ------------------------------------------------------------------ clock + pre-edge sampling
  // Edge n happens at t = 50n-25 ns. All TB-driven SPI changes happen at clk negedge.
  reg [7:0] pre_uo = 0;
  reg [1:0] obs [0:MASK];         // obs[n] = {uo[1],uo[2]} 1 ns before rising edge n
  integer csn_hi_cnt = 100, miso_lat_max = 0;
  integer nreset_imm_nonzero = 0;
  initial begin
    forever begin
      #24;
      pre_uo = uo;
      obs[(cyc+1) & MASK] = {uo[1], uo[2]};
      chk(C_PINS, uo[7:6]==2'b00 && uio_out==8'h00 && uio_oe==8'h00, $sformatf("uo=%b uio_out=%h uio_oe=%h", uo, uio_out, uio_oe));
      chk(C_CLK, uo[5]===1'b0, "uo[5] not low while clk low");
      if (!rst_n || !ena) chk(C_RSTIMM, uo[4:0]==5'b0, $sformatf("uo[4:0]=%b during reset/deselect", uo[4:0]));
      if (csn) csn_hi_cnt = csn_hi_cnt + 1; else csn_hi_cnt = 0;
      if (csn && uo[0] && csn_hi_cnt > miso_lat_max) miso_lat_max = csn_hi_cnt;
      if (csn && csn_hi_cnt > 4) chk(C_MISO_IDLE, uo[0]==1'b0, "uo[0] high with CSN high");
      #1 clk = 1; cyc = cyc + 1;
      #12 chk(C_CLK, uo[5]===1'b1, "uo[5] not high while clk high");
      #13 clk = 0;
    end
  end

  // ------------------------------------------------------------------ ADC stream driver
  // Posedge capture: ui[3] before rising edge n is sample n. Negedge capture (CFG.adc_neg):
  // ui[3] at the falling edge before rising edge n is sample n; the driver then never
  // changes ui[3] within 2 ns of a falling edge.
  reg [3:0] adc_mode = 0;   // 0 rnd,1 zero,2 one,3 =I,4 =~I,5 =Q,6 =~Q,7 toggle,8 70% ones,9 I^noise
  reg adc_late = 0;         // 1: change at random time 1..46 ns after posedge; 0: at negedge (+30 ns if adc_neg)
  reg [31:0] rsa = 32'h1234567;
  reg adc_tog = 0;
  reg adc_ns = 0;           // ui[3] at the most recent falling edge
  always @(negedge clk) adc_ns = adc;
  always @(posedge clk) begin : adcdrv
    integer d;
    rsa = rsa ^ (rsa << 13); rsa = rsa ^ (rsa >> 17); rsa = rsa ^ (rsa << 5);
    if (adc_late) begin
      d = 1 + (rsa[31:24] % 46);
      if (m_neg && d >= 23 && d <= 27) d = d + 6;
    end else d = m_neg ? 30 : 25;
    #(d);
    rsa = rsa ^ (rsa << 13); rsa = rsa ^ (rsa >> 17); rsa = rsa ^ (rsa << 5);
    case (adc_mode)
      0: adc = rsa[7];
      1: adc = 1'b0;
      2: adc = 1'b1;
      3: adc = uo[1];
      4: adc = ~uo[1];
      5: adc = uo[2];
      6: adc = ~uo[2];
      7: begin adc_tog = ~adc_tog; adc = adc_tog; end
      8: adc = (rsa[15:8] < 8'd179);
      default: adc = uo[1] ^ (rsa[15:8] < 8'd40);
    endcase
  end

  // ------------------------------------------------------------------ reference model (docs/info.md)
  function [1:0] refIQ(input [15:0] p);
    reg [15:0] q; begin q = p + 16'h4000; refIQ = {p[15], q[15]}; end
  endfunction
  // correlation weight magnitude M[j], j = k[3] ? 7-k[2:0] : k[2:0]
  function integer mag5(input [3:0] p);
    reg [2:0] j;
    begin
      j = p[3] ? (3'd7 - p[2:0]) : p[2:0];
      case (j) 0: mag5 = 2; 1: mag5 = 4; 2: mag5 = 7; 3: mag5 = 10; 4: mag5 = 12; 5: mag5 = 14; default: mag5 = 15; endcase
    end
  endfunction
  // DS DAC value: phase[15] ? 64+S[j] : 63-S[j], j = phase[14] ? 15-phase[13:10] : phase[13:10]
  function [6:0] dval(input [15:0] p);
    reg [3:0] j; integer s;
    begin
      j = p[14] ? (4'd15 - p[13:10]) : p[13:10];
      case (j)
        0: s = 3;   1: s = 9;   2: s = 15;  3: s = 21;  4: s = 27;  5: s = 33;  6: s = 38;  7: s = 43;
        8: s = 47;  9: s = 51;  10: s = 54; 11: s = 57; 12: s = 59; 13: s = 61; 14: s = 62; default: s = 63;
      endcase
      dval = p[15] ? (64 + s) : (63 - s);
    end
  endfunction

  // NCO segment model (latencies fitted once by calibrate)
  reg st_en = 0;
  integer seg_cen = 0, seg_D = 0, ver_ptr = 1;
  reg [15:0] seg_p0 = 0, seg_F = 0, frz_p = 0;
  reg seg_dac = 0;
  reg [6:0] dsm_err = 0;
  integer dsm_next = 0;
  integer D_en = -1, D_dis = -1, D_clr = -1, D_hold = 0;
  reg dis_zero = 0;
  integer nco_cycles_checked = 0, dac_cycles_checked = 0;
  function [15:0] seg_ph(input integer x);
    reg [31:0] k; begin k = x - seg_cen - seg_D; seg_ph = seg_p0 + k[15:0] * seg_F; end
  endfunction

  // ------------------------------------------------------------------ window / ready monitor
  integer starts_pending = 0, last_start_commit = -1, win_count = 0;
  reg win_active = 0;
  integer nsamp = 0, accIp = 0, accQp = 0, win_first = 0, win_N = 256, resI = 0, resQ = 0, lat = 0, start_lat = -1;
  integer post_end = 0;
  reg rdy_exp = 0, rdy_clear_ok = 0, abort_ok = 0;
  integer n_fullscale = 0, n_multiwin = 0, n_sinewin = 0, n_dacwin = 0, n_negwin = 0;
  reg adcbuf [0:65535];
  integer done_first = 0, done_n = 0, done_Ip = 0, done_Qp = 0;

  // expected I/Q of a completed window from the model phase of each sampling edge
  task window_model(input integer x0, input integer n);
    integer j_, wi, wq; reg [15:0] p; reg [4:0] ki, kq;
    begin
      resI = 0; resQ = 0;
      for (j_ = 0; j_ < n; j_ = j_ + 1) begin
        p = seg_ph(x0 + j_); ki = p[15:11]; kq = ki + 5'd8;
        wi = m_sine ? mag5(ki[3:0]) : 1;
        wq = m_sine ? mag5(kq[3:0]) : 1;
        resI = resI + ((adcbuf[j_] == ki[4]) ? wi : -wi);
        resQ = resQ + ((adcbuf[j_] == kq[4]) ? wq : -wq);
      end
    end
  endtask

  always @(posedge clk) begin : winmon
    reg s;
    s = m_neg ? adc_ns : adc;
    if (!rst_n || !ena) begin
      win_active = 0; post_end = 0; rdy_exp = 0; rdy_clear_ok = 0; starts_pending = 0;
    end else if (pre_uo[3]) begin
      if (!win_active) begin
        chk(C_UNEXPWIN, starts_pending > 0, "uo[3] rose without an accepted start");
        if (starts_pending > 0) starts_pending = starts_pending - 1;
        if (cyc >= dbg_from && cyc <= dbg_to) $display("TRACE cyc=%0d window start N=%0d", cyc, win_len(m_ws));
        win_active = 1; nsamp = 0; accIp = 0; accQp = 0; win_first = cyc; win_N = win_len(m_ws);
        lat = cyc - last_start_commit;
        if (start_lat < 0) begin start_lat = lat; chk(C_STARTLAT, lat > 0 && lat < 12, $sformatf("first start latency %0d", lat)); end
        else chk(C_STARTLAT, lat == start_lat, $sformatf("start latency %0d != %0d", lat, start_lat));
        rdy_exp = 0; rdy_clear_ok = 0;
        post_end = 0;
      end
      chk(C_RDYHOLD, pre_uo[4]==1'b0, "uo[4] high while uo[3] high");
      if (nsamp < 65536) adcbuf[nsamp] = s;
      nsamp = nsamp + 1;
      accIp = accIp + ((s == pre_uo[1]) ? 1 : -1);
      accQp = accQp + ((s == pre_uo[2]) ? 1 : -1);
      if (nsamp == win_N + 1) chk(C_WINLEN, 0, $sformatf("uo[3] high for more than %0d edges", win_N));
    end else begin
      if (win_active) begin
        win_active = 0;
        if (abort_ok && nsamp < win_N) begin
          $display("INFO: window aborted after %0d of %0d samples", nsamp, win_N);
          post_end = 0;
        end else begin
          chk(C_WINLEN, nsamp == win_N, $sformatf("window had %0d samples, expected %0d (WIN_SHIFT=%0d)", nsamp, win_N, m_ws));
          if (win_N > 256) chk(C_MULTIWIN, nsamp == win_N, $sformatf("multi-window: %0d samples, expected %0d", nsamp, win_N));
          // Scored in wait_window, after the TB has applied the model update for the
          // starting control write (with jittered SPI that can come after the window ends).
          done_first = win_first; done_n = (nsamp < win_N) ? nsamp : win_N; done_Ip = accIp; done_Qp = accQp;
          if (win_N > 256) n_multiwin = n_multiwin + 1;
          if (m_sine) n_sinewin = n_sinewin + 1;
          if (m_dac) n_dacwin = n_dacwin + 1;
          if (m_neg) n_negwin = n_negwin + 1;
          chk(C_RDYTIM, pre_uo[4]==1'b0, "uo[4] already high at first edge after uo[3] fell");
          post_end = 1;
        end
      end else if (post_end == 1) begin
        chk(C_RDYTIM, pre_uo[4]==1'b1, "uo[4] not high one clk after uo[3] fell");
        post_end = 0; rdy_exp = 1; win_count = win_count + 1;
      end else if (pre_uo[4] !== rdy_exp) begin
        if (rdy_exp && rdy_clear_ok) rdy_exp = 0;
        else chk(C_RDYHOLD, 0, $sformatf("uo[4]=%b but expected %b (no accepted start/reset)", pre_uo[4], rdy_exp));
      end
    end
  end

  // ------------------------------------------------------------------ SPI master (mode 0)
  integer tmode = 0;           // 0 min timing; 1 min + CS hold 0; 2 jitter; 3 jitter + huge gaps
  integer last_commit = -1;
  reg start_tag = 0;
  reg [15:0] miso_cap;
  reg [7:0] brx [0:31];
  task tick(input integer n); begin repeat (n) @(negedge clk); end endtask

  function integer tsel(input integer base);
    reg [31:0] r;
    begin
      if (tmode < 2) tsel = base;
      else begin
        r = urand(0);
        tsel = base + (r % 33);
        if (tmode == 3 && r[31:26] == 6'd0) tsel = tsel + 2000 + (r[19:8] % 3000);
      end
    end
  endfunction

  // Must be called at a clk negedge. nbits<16 => partial frame (CSN raised early).
  task spi_frame(input [15:0] word, input integer nbits);
    integer i;
    begin
      csn = 0; sck = 0; mosi = word[15];
      tick(tsel(8));                       // >= 8 clk from CSN low to first SCK rise
      for (i = 0; i < nbits; i = i + 1) begin
        miso_cap = {miso_cap[14:0], uo[0]};   // master samples MISO at its rising edge
        sck = 1;
        if (i == 15) begin
          last_commit = cyc;
          if (start_tag) begin
            starts_pending = starts_pending + 1; last_start_commit = cyc; rdy_clear_ok = 1; start_tag = 0;
          end
        end
        tick(tsel(8));
        sck = 0;
        if (i < 15) mosi = word[14-i]; else mosi = urand(0) & 1;
        if (i < nbits-1) tick(tsel(8));
      end
      tick((tmode == 1) ? 0 : tsel(8));     // CS hold after last fall (doc silent; 0 in tmode 1)
      csn = 1;
      tick(tsel(8));                       // >= 8 clk CSN high
      start_tag = 0;
    end
  endtask

  // Burst read: command byte then nb dummy bytes in one CSN assertion.
  // brx[0] = byte returned during the command, brx[1..nb] = registers a, a+1, ... (mod 16).
  task rd_burst(input [3:0] a, input integer nb);
    integer i, nbits; reg [7:0] cmd;
    begin
      cmd = {4'b1000, a}; nbits = 8 * (nb + 1);
      csn = 0; sck = 0; mosi = cmd[7];
      tick(tsel(8));
      for (i = 0; i < nbits; i = i + 1) begin
        brx[i/8] = {brx[i/8][6:0], uo[0]};
        sck = 1;
        tick(tsel(8));
        sck = 0;
        if (i < 7) mosi = cmd[6-i]; else mosi = urand(0) & 1;
        if (i < nbits-1) tick(tsel(8));
      end
      tick((tmode == 1) ? 0 : tsel(8));
      csn = 1;
      tick(tsel(8));
      chk(C_RDHDR, brx[0] == 8'h00, $sformatf("burst read a=%0d first byte %h", a, brx[0]));
    end
  endtask

  task wr(input [3:0] a, input [7:0] d); begin spi_frame({4'b0000, a, d}, 16); end endtask
  task rd(input [3:0] a, output [7:0] d);
    reg [7:0] dummy;
    begin
      dummy = urand(0);
      spi_frame({4'b1000, a, dummy}, 16);
      chk(C_RDHDR, miso_cap[15:8] == 8'h00, $sformatf("read a=%0d first byte %h", a, miso_cap[15:8]));
      d = miso_cap[7:0];
    end
  endtask

  // ------------------------------------------------------------------ NCO / DAC sequence checker
  task verify_to(input integer x_end);
    integer x, bad, cid; reg [1:0] e; reg [15:0] p; reg [7:0] sum8;
    begin
      while (x_end > cyc) tick(1);
      if (cyc - ver_ptr > MASK - 10) chk(C_NCO, 0, "obs buffer overrun (TB issue)");
      bad = 0; cid = st_en ? (seg_dac ? C_DAC : C_NCO) : C_FREEZE;
      for (x = ver_ptr; x <= x_end; x = x + 1) begin
        if (st_en) begin
          p = seg_ph(x); e = refIQ(p);
          if (seg_dac) begin
            if (x != dsm_next) chk(C_DAC, 0, $sformatf("TB: DS model not contiguous (x=%0d next=%0d)", x, dsm_next));
            sum8 = {1'b0, dsm_err} + {1'b0, dval(p)};
            e[1] = sum8[7]; dsm_err = sum8[6:0]; dsm_next = x + 1;
            dac_cycles_checked = dac_cycles_checked + 1;
          end
        end else e = dis_zero ? 2'b00 : refIQ(frz_p);
        if (obs[x & MASK] !== e) begin
          bad = bad + 1;
          if (bad <= 3) chk(cid, 0, $sformatf("obs[%0d] IQ=%b exp=%b en=%0d dac=%0d F=%h p0/frz=%h segstart=%0d",
                                              x, obs[x & MASK], e, st_en, seg_dac, seg_F, st_en ? seg_p0 : frz_p, seg_cen + seg_D));
        end
        nco_cycles_checked = nco_cycles_checked + 1;
      end
      if (x_end >= ver_ptr && bad == 0) chk(cid, 1, "");
      if (bad > 3) nfail[oos_mode ? C_OOS : cid] = nfail[oos_mode ? C_OOS : cid] + (bad - 3);
      if (x_end + 1 > ver_ptr) ver_ptr = x_end + 1;
    end
  endtask

  task nco_ctrl(input [7:0] v, input integer c, input busy);
    begin
      if (c >= dbg_from && c <= dbg_to)
        $display("TRACE cyc=%0d nco_ctrl v=%h commit=%0d busy=%0d st_en=%0d m_ws=%0d m_cfg=%0d win_active=%0d", cyc, v, c, busy, st_en, m_ws, m_cfg, win_active);
      if (st_en && !v[0]) begin
        if (v[2] && !busy) begin verify_to(c); ver_ptr = c + 16; frz_p = 0; end
        else if (dis_zero) begin verify_to(c + D_dis - 1); frz_p = seg_ph(c + D_dis + D_hold); end
        else begin verify_to(c + D_dis); frz_p = seg_ph(c + D_dis); end
        st_en = 0;
      end else if (!st_en && v[0]) begin
        verify_to(c + D_en - 1);
        st_en = 1; seg_cen = c; seg_D = D_en; seg_p0 = v[2] ? 16'h0 : frz_p; seg_F = m_F;
        seg_dac = m_dac; dsm_err = 0; dsm_next = c + D_en;
      end else if (st_en && v[0] && v[2] && !busy) begin
        verify_to(c + D_clr - 1);
        seg_cen = c; seg_D = D_clr; seg_p0 = 16'h0;
      end else if (!st_en && v[2] && !busy) begin
        verify_to(c); ver_ptr = c + 16; frz_p = 0;
      end
    end
  endtask

  // control write with model update. exp_start: TB expects the start to be accepted.
  task ctrl(input [7:0] v, input exp_start, input busy);
    begin
      if (exp_start) start_tag = 1;
      wr(4'd0, v);
      nco_ctrl(v, last_commit, busy);
      if (exp_start) m_done = 0;
      m_en = v[0];
    end
  endtask

  task fword_write(input [15:0] f, input lo_first);
    begin
      if (lo_first) begin wr(4'd1, f[7:0]); if (!m_en) m_F[7:0] = f[7:0]; wr(4'd2, f[15:8]); if (!m_en) m_F[15:8] = f[15:8]; end
      else begin wr(4'd2, f[15:8]); if (!m_en) m_F[15:8] = f[15:8]; wr(4'd1, f[7:0]); if (!m_en) m_F[7:0] = f[7:0]; end
    end
  endtask

  task cfg_write(input [7:0] wsb, input [7:0] cfgb);
    begin
      wr(4'd4, wsb);  if (!m_en) m_ws = wsb[3:0];
      wr(4'd5, cfgb); if (!m_en) m_cfg = cfgb[2:0];
    end
  endtask

  task check_fword(input integer cat);
    reg [7:0] lo, hi;
    begin rd(4'd1, lo); rd(4'd2, hi);
      chk(cat, {hi, lo} == m_F, $sformatf("FWORD read %h expected %h", {hi, lo}, m_F)); end
  endtask

  task check_cfg(input integer cat);
    reg [7:0] a, b;
    begin rd(4'd4, a); rd(4'd5, b);
      chk(cat, a == {4'b0, m_ws} && b == {5'b0, m_cfg}, $sformatf("WIN_SHIFT/CFG read %h/%h expected %h/%h", a, b, m_ws, m_cfg)); end
  endtask

  task check_status(input integer cat);
    reg [7:0] s;
    begin rd(4'd0, s);
      chk(cat, s == {5'b0, m_done, 1'b0, m_en}, $sformatf("status %h expected %h", s, {5'b0, m_done, 1'b0, m_en})); end
  endtask

  // model register contents while idle (results only meaningful while m_res_ok)
  function [7:0] mreg(input [3:0] a);
    reg [23:0] i24, q24;
    begin
      i24 = m_resI; q24 = m_resQ;
      case (a)
        0: mreg = {5'b0, m_done, 1'b0, m_en};
        1: mreg = m_F[7:0];
        2: mreg = m_F[15:8];
        3: mreg = 8'hA2;
        4: mreg = {4'b0, m_ws};
        5: mreg = {5'b0, m_cfg};
        8: mreg = i24[7:0];   9: mreg = i24[15:8];  10: mreg = i24[23:16];
        11: mreg = q24[7:0]; 12: mreg = q24[15:8]; 13: mreg = q24[23:16];
        default: mreg = 8'h00;
      endcase
    end
  endfunction

  task check_burst(input [3:0] a, input integer nb, input integer cat);
    integer i; reg [3:0] ad; integer bad;
    begin
      rd_burst(a, nb); bad = 0;
      for (i = 1; i <= nb; i = i + 1) begin
        ad = a + i - 1;
        if ((m_res_ok || ad < 8 || ad > 13) && brx[i] !== mreg(ad)) begin
          bad = bad + 1;
          if (bad <= 2) chk(cat, 0, $sformatf("burst from %0d len %0d: byte %0d (addr %0d) = %h expected %h", a, nb, i, ad, brx[i], mreg(ad)));
        end
      end
      if (bad == 0) chk(cat, 1, "");
    end
  endtask

  task check_results(input integer cat);
    reg [7:0] b [0:5]; reg signed [23:0] vI, vQ; integer lim, k_; reg [31:0] r;
    begin
      r = urand(0);
      if (r[2:0] == 0) begin
        for (k_ = 0; k_ < 6; k_ = k_ + 1) rd(8 + k_, b[k_]);
      end else begin
        rd_burst(8, 6);
        for (k_ = 0; k_ < 6; k_ = k_ + 1) b[k_] = brx[k_ + 1];
      end
      vI = {b[2], b[1], b[0]}; vQ = {b[5], b[4], b[3]};
      if (m_res_ok)
        chk(cat, vI == m_resI && vQ == m_resQ, $sformatf("results I=%0d Q=%0d expected I=%0d Q=%0d", vI, vQ, m_resI, m_resQ));
      chk(C_FMT, vI[23:20] == {4{vI[20]}} && vQ[23:20] == {4{vQ[20]}}, $sformatf("sign extension I=%h Q=%h", vI, vQ));
      if (m_res_ok) begin
        lim = m_res_sine ? 15 * m_resN : m_resN;
        chk(C_FMT, vI >= -lim && vI <= lim && vQ >= -lim && vQ <= lim && (m_res_sine || (vI[0] == 0 && vQ[0] == 0)),
            $sformatf("range/parity I=%0d Q=%0d (N=%0d sine=%0d)", vI, vQ, m_resN, m_res_sine));
      end
    end
  endtask

  task check_defaults;
    reg [7:0] d; integer a;
    begin
      for (a = 0; a < 16; a = a + 1) begin
        rd(a, d);
        case (a)
          0: chk(C_RSTDEF, d == 8'h00, $sformatf("status after reset %h", d));
          1: chk(C_RSTDEF, d == 8'h00, $sformatf("FWORD lo after reset %h", d));
          2: chk(C_RSTDEF, d == 8'h10, $sformatf("FWORD hi after reset %h", d));
          3: chk(C_ID, d == 8'hA2, $sformatf("ID %h", d));
          4: chk(C_RSTDEF, d == 8'h00, $sformatf("WIN_SHIFT after reset %h", d));
          5: chk(C_RSTDEF, d == 8'h00, $sformatf("CFG after reset %h", d));
          8,9,10,11,12,13: chk(C_RSTDEF, d == 8'h00, $sformatf("result reg %0d after reset %h", a, d));
          default: chk(C_RSVD, d == 8'h00, $sformatf("reserved reg %0d = %h", a, d));
        endcase
      end
      check_burst(0, 16, C_RSTDEF);
    end
  endtask

  task model_reset(input integer cr);
    begin
      verify_to(cr);
      st_en = 0; frz_p = 0; ver_ptr = cr + 1;
      m_en = 0; m_F = 16'h1000; m_done = 0; m_resI = 0; m_resQ = 0; m_res_ok = 1; m_ws = 0; m_cfg = 0;
      rdy_exp = 0; rdy_clear_ok = 0; starts_pending = 0; win_active = 0; post_end = 0; start_tag = 0;
    end
  endtask

  // async assert at a random sub-cycle instant, hold, async release, settle; ends on a negedge
  task do_reset(input use_ena, input integer hold);
    integer cr, d; reg [4:0] prev_uo;
    begin
      d = 1 + (urand(0) % 46); if (d >= 24) d = d + 2;   // avoid the TB pre-sample (t+24) and clk edge (t+25) instants
      #(d);
      cr = cyc;
      model_reset(cr);
      prev_uo = uo[4:0];
      if (use_ena) ena = 0; else rst_n = 0;
      #0.1;
      chk(C_RSTIMM, uo[4:0] == 5'b0, $sformatf("%0s: uo[4:0]=%b 0.1ns after assert (was %b)", use_ena ? "ena" : "rst_n", uo[4:0], prev_uo));
      chk(C_RSTIMM, uo[5] === clk, "uo[5] != clk right after reset assert");
      if (prev_uo != 0) nreset_imm_nonzero = nreset_imm_nonzero + 1;
      tick(hold);
      d = 1 + (urand(0) % 48); #(d);
      if (use_ena) ena = 1; else rst_n = 1;
      tick(12);
    end
  endtask

  task wait_window(input integer target);
    begin
      while (win_count < target && cyc < last_start_commit + 600 + win_len(m_ws)) tick(1);
      chk(C_WINTMO, win_count >= target, $sformatf("expected window #%0d did not complete", target));
      tick(2);
      window_model(done_first, done_n);
      if (!m_dac && !m_sine)
        chk(C_WINRES, resI == done_Ip && resQ == done_Qp,
            $sformatf("model I/Q %0d/%0d disagree with pin-derived %0d/%0d", resI, resQ, done_Ip, done_Qp));
      if (!m_sine && (resI == done_n || resI == -done_n || resQ == done_n || resQ == -done_n)) n_fullscale = n_fullscale + 1;
      m_done = 1; m_resI = resI; m_resQ = resQ; m_res_ok = 1; m_resN = win_len(m_ws); m_res_sine = m_sine;
    end
  endtask

  // run one integration from the current enabled state; returns after results checked
  task run_window(input [7:0] sv, input check_stat);
    integer t;
    begin
      t = win_count + 1;
      ctrl(sv, 1, 0);
      wait_window(t);
      check_results(C_WINRES);
      chk(C_RDYHOLD, uo[4] == 1'b1, "uo[4] low after completed window");
      if (check_stat) check_status(C_STATUS);
    end
  endtask

  // pick a WIN_SHIFT value, weighted towards short integrations
  function [3:0] pick_ws(input [31:0] r);
    begin
      if (r[3:0] < 8) pick_ws = 0;
      else if (r[3:0] < 11) pick_ws = 1;
      else if (r[3:0] < 13) pick_ws = 2;
      else if (r[3:0] < 15) pick_ws = 3 + (r[5:4] % 3);
      else pick_ws = (r[9:6] == 0) ? (8 + r[12:10]) : (5 + r[7:6] % 3);
    end
  endfunction

  // ------------------------------------------------------------------ fit helpers (calibration only)
  function fit_seg(input integer x0, input integer x1, input integer cen, input integer D, input [15:0] p0, input [15:0] F);
    integer x; reg [31:0] k; reg [15:0] p;
    begin
      fit_seg = 1;
      for (x = x0; x <= x1; x = x + 1) begin
        k = x - cen - D; p = p0 + k[15:0] * F;
        if (obs[x & MASK] !== refIQ(p)) fit_seg = 0;
      end
    end
  endfunction
  function fit_zero(input integer x0, input integer x1);
    integer x;
    begin fit_zero = 1; for (x = x0; x <= x1; x = x + 1) if (obs[x & MASK] !== 2'b00) fit_zero = 0; end
  endfunction
  function fit_const(input integer x0, input integer x1, input [15:0] p);
    integer x;
    begin fit_const = 1; for (x = x0; x <= x1; x = x + 1) if (obs[x & MASK] !== refIQ(p)) fit_const = 0; end
  endfunction

  // Square mode only (CFG=0).
  task calibrate;
    integer c0, c1, c2, c3, c4, D, H, okH;
    reg [15:0] F, pf;
    begin
      F = 16'h4123;   // IQ changes every cycle and drifts: makes every latency uniquely identifiable
      fword_write(F, 1);
      wr(0, 8'h05); c0 = last_commit; tick(400);
      wr(0, 8'h00); c1 = last_commit; tick(400);
      for (D = 0; D < 16 && D_en < 0; D = D + 1) if (fit_seg(c0 + D, c1, c0, D, 0, F)) D_en = D;
      chk(C_CALIB, D_en >= 0, "no enable latency fits control=5 I/Q sequence");
      if (D_en < 0) D_en = 2;
      for (D = 0; D < 16 && D_dis < 0; D = D + 1) begin
        pf = 0 + (c1 + D - c0 - D_en) * F;
        if (fit_seg(c0 + D_en, c1 + D, c0, D_en, 0, F) && fit_const(c1 + D, c1 + 400, pf)) begin D_dis = D; dis_zero = 0; end
        else if (fit_seg(c0 + D_en, c1 + D - 1, c0, D_en, 0, F) && fit_zero(c1 + D, c1 + 400)) begin D_dis = D; dis_zero = 1; end
      end
      chk(C_CALIB, D_dis >= 0, "no disable latency gives a frozen (or zeroed) output after control=0");
      if (D_dis < 0) D_dis = 2;
      wr(0, 8'h01); c2 = last_commit; tick(300);                 // resume, no clear
      okH = 0;
      for (H = -3; H <= 3 && !okH; H = H + 1) begin
        pf = (c1 + D_dis + H - c0 - D_en) * F;
        if ((dis_zero ? fit_zero(c1 + D_dis, c2 + D_en - 1) : fit_const(c1 + D_dis, c2 + D_en - 1, pf)) &&
            fit_seg(c2 + D_en, c2 + 300, c2, D_en, pf, F)) begin okH = 1; D_hold = H; end
      end
      chk(C_CALIB, okH, "resume (control=1) does not continue from a held phase with the enable latency");
      if (!okH) D_hold = 0;
      pf = (c1 + D_dis + D_hold - c0 - D_en) * F;
      wr(0, 8'h05); c3 = last_commit; tick(300);                 // clear while running
      for (D = 0; D < 16 && D_clr < 0; D = D + 1)
        if (fit_seg(c2 + D_en, c3 + D - 1, c2, D_en, pf, F) && fit_seg(c3 + D, c3 + 300, c3, D, 0, F)) D_clr = D;
      chk(C_CALIB, D_clr >= 0, "no latency fits phase clear while running");
      if (D_clr < 0) D_clr = D_en;
      wr(0, 8'h00); c4 = last_commit; tick(20);
      $display("CALIB: enable latency D_en=%0d, disable latency D_dis=%0d, clear-while-running D_clr=%0d (obs index vs commit cycle)",
               D_en, D_dis, D_clr);
      st_en = 0; seg_cen = c3; seg_D = D_clr; seg_p0 = 0; seg_F = F; seg_dac = 0;
      frz_p = seg_ph(c4 + D_dis + D_hold); ver_ptr = c4 + D_dis + (dis_zero ? 0 : 1);
      m_en = 0; m_F = F;
    end
  endtask

  // explicit period / quadrature measurement on an enabled stretch of obs (square mode)
  task period_check(input integer x0, input integer x1, input [15:0] F);
    integer x, P, lastI, nI, bad, q4; reg [31:0] expn;
    begin
      bad = 0; lastI = -1; nI = 0;
      for (x = x0 + 1; x <= x1; x = x + 1) if (obs[x & MASK][1] && !obs[(x-1) & MASK][1]) begin
        nI = nI + 1;
        if (F != 0 && (65536 % F) == 0) begin
          P = 65536 / F;
          if (lastI >= 0 && x - lastI != P) bad = bad + 1;
          if (P >= 4) begin
            q4 = x - P/4;   // Q (MSB(phase+0x4000)) must rise a quarter period BEFORE I
            if (q4 - 1 >= x0 && !(obs[q4 & MASK][0] && !obs[(q4-1) & MASK][0])) bad = bad + 1;
          end
        end
        lastI = x;
      end
      if (F == 0) chk(C_PERIOD, nI == 0, $sformatf("F=0 but %0d I edges", nI));
      else if (F <= 16'h8000) begin
        expn = ((x1 - x0) * F) / 65536;
        chk(C_PERIOD, bad == 0 && (nI >= expn - 1) && (nI <= expn + 1),
            $sformatf("F=%h: %0d I rising edges in %0d clk (exp ~%0d), %0d period/quadrature errors", F, nI, x1 - x0, expn, bad));
      end
      if (F == 16'h8000) begin
        bad = 0; for (x = x0; x <= x1; x = x + 1) if (obs[x & MASK][1] != obs[x & MASK][0]) bad = bad + 1;
        chk(C_PERIOD, bad == 0, "F=0x8000: Q should equal I");
      end
    end
  endtask

  // ------------------------------------------------------------------ test sequence
  integer seed, nrand, it, k, t, c, n, xb, cv, wv, N, W, ones, x;
  reg [7:0] d8, d9, sv;
  reg [15:0] F;
  reg [31:0] r;
  reg nooos;
  integer fl [0:15];
  integer cfgs [0:7];

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("nrand=%d", nrand)) nrand = 120;
    nooos = $test$plusargs("nooos");
    if (!$value$plusargs("dbgfrom=%d", dbg_from)) dbg_from = -1;
    if (!$value$plusargs("dbgto=%d", dbg_to)) dbg_to = -1;
    rs_main = seed ^ 32'h9E3779B9; if (rs_main == 0) rs_main = 1;
    rsa = seed * 32'h2545F491 + 32'h1234567; if (rsa == 0) rsa = 7;
    $display("tb_indep: seed=%0d nrand=%0d", seed, nrand);

    // ---- power-on reset
    #2 rst_n = 0; ena = 1; tick(10);
    #7 rst_n = 1; tick(12);

    // ---- T1 defaults, ID, reserved (single and burst reads)
    tmode = 0;
    check_defaults;

    // ---- T2 writes to read-only / reserved addresses ignored
    for (k = 3; k < 16; k = k + 1) if (k != 4 && k != 5) wr(k, 8'hFF ^ k);
    check_defaults;
    for (k = 3; k < 16; k = k + 1) if (k != 4 && k != 5) wr(k, urand(0));
    for (k = 0; k < 16; k = k + 1) begin
      rd(k, d8);
      if (k == 3) chk(C_ROWR, d8 == 8'hA2, "ID changed by write");
      else if (k >= 6) chk(C_ROWR, d8 == 8'h00, $sformatf("reg %0d changed by write: %h", k, d8));
    end

    // ---- T3 FWORD read/write while disabled
    for (k = 0; k < 8; k = k + 1) begin
      F = (k == 0) ? 16'h0000 : (k == 1) ? 16'hFFFF : urand(0);
      fword_write(F, k[0]); check_fword(C_FWRW);
    end

    // ---- T3b WIN_SHIFT / CFG read/write while disabled (only the documented bits read back)
    for (k = 0; k < 12; k = k + 1) begin
      cfg_write((k == 0) ? 8'hFF : urand(0), (k == 0) ? 8'hFF : urand(0));
      check_cfg(C_CFG);
    end
    cfg_write(8'h00, 8'h00); check_cfg(C_CFG);

    // ---- T3c burst reads from every start address, all lengths up to 18 bytes (address wraps mod 16)
    fword_write(urand(0), 1); cfg_write(8'h03, 8'h05);
    for (k = 0; k < 16; k = k + 1) check_burst(k, 1 + (k + urand(0)) % 18, C_BURST);
    check_burst(15, 18, C_BURST);
    cfg_write(8'h00, 8'h00);

    // ---- T4 partial frames never write (CS raised after 1..15 bits)
    fword_write(16'h1357, 1); check_fword(C_FWRW);
    for (k = 1; k < 16; k = k + 1) begin
      spi_frame({8'h01, 8'hA5}, k);
      spi_frame({8'h02, 8'h5A}, k);
      spi_frame({8'h04, 8'h07}, k);
      spi_frame({8'h05, 8'h07}, k);
      check_fword(C_PARTIAL);
    end
    check_cfg(C_PARTIAL);
    for (k = 1; k < 16; k = k + 1) spi_frame({8'h00, 8'h07}, k);   // partial control=7 (enable+start)
    tick(300);
    chk(C_PARTIAL, win_count == 0, "partial frame started a window");
    check_status(C_PARTIAL);
    spi_frame({8'h83, 8'h00}, 11); rd(3, d8); chk(C_PARTIAL, d8 == 8'hA2, $sformatf("ID after partial read %h", d8));

    // ---- T5 NCO latency calibration (fit once, then held constant everywhere)
    calibrate;

    // ---- T6 NCO directed FWORDs: exact sequence + explicit period/quadrature
    fl[0]=16'h1000; fl[1]=16'h0000; fl[2]=16'h0001; fl[3]=16'h0100; fl[4]=16'h4000; fl[5]=16'h8000;
    fl[6]=16'hFFFF; fl[7]=16'h0003; fl[8]=16'h4001; fl[9]=16'h7FFF; fl[10]=16'hC000; fl[11]=16'h0800;
    fl[12]=16'h2000; fl[13]=16'h0200; fl[14]=16'h1234; fl[15]=16'h8001;
    for (k = 0; k < 16; k = k + 1) begin
      F = fl[k];
      fword_write(F, 1);
      ctrl(8'h05, 0, 0); c = last_commit;
      n = (F == 16'h0001 || F == 16'hFFFF) ? 140000 : (F == 16'h0003) ? 90000 : (F < 16'h0100 && F != 0) ? 2*65536/F + 100 : 3000;
      tick(n);
      ctrl(8'h00, 0, 0);
      period_check(c + D_en, c + D_en + n - 10, F);
    end
    do_reset(0, 5);
    ctrl(8'h01, 0, 0); c = last_commit; tick(1000);
    period_check(c + D_en, c + D_en + 990, 16'h1000);
    chk(C_PERIOD, m_F == 16'h1000, "TB model");
    ctrl(8'h00, 0, 0);

    // ---- T6b DS DAC on uo[1]: bit-exact sequence (checked by verify_to) and DC balance
    cfg_write(8'h00, 8'h01);
    for (k = 0; k < 10; k = k + 1) begin
      F = (k == 0) ? 16'h0400 : (k == 1) ? 16'h1000 : (k == 2) ? 16'h0000 : (k == 3) ? 16'h4000 :
          (k == 4) ? 16'hFFFF : (k == 5) ? 16'h0040 : urand(0);
      fword_write(F, 1);
      ctrl(8'h05, 0, 0); c = last_commit;
      tick((F == 16'h0040) ? 4200 : 3000);
      if (F == 16'h0400) begin
        // 46 whole periods, one sample per ROM step: sum(value) = 46*4064, so ones = 1460 +/- 1
        ones = 0; for (x = c + D_en; x < c + D_en + 46*64; x = x + 1) ones = ones + obs[x & MASK][1];
        chk(C_DAC, ones >= 1459 && ones <= 1461, $sformatf("DS DAC F=0x0400: %0d ones in 46 periods, expected ~1460", ones));
      end
      if (k == 6) begin ctrl(8'h05, 0, 0); tick(500); end      // phase clear while running keeps the DS state
      ctrl(8'h00, 0, 0);
      if (k == 7) begin ctrl(8'h01, 0, 0); tick(700); ctrl(8'h00, 0, 0); end   // resume: DS restarts from 0
    end
    cfg_write(8'h00, 8'h00);

    // ---- T7 hold/resume, clear while disabled, FWORD/CFG lock while enabled
    fword_write(16'h0937, 0);
    ctrl(8'h05, 0, 0); tick(777); ctrl(8'h00, 0, 0); tick(1234);
    ctrl(8'h01, 0, 0); tick(555); ctrl(8'h00, 0, 0); tick(300);
    ctrl(8'h04, 0, 0); tick(300);
    ctrl(8'h01, 0, 0); tick(400);
    fword_write(16'h2222, 1); check_fword(C_FWLOCK);
    fword_write(16'hFFFF, 0); check_fword(C_FWLOCK);
    cfg_write(8'h07, 8'h07); check_cfg(C_CFG);                       // locked: still 0/0
    tick(200);
    ctrl(8'h00, 0, 0);
    fword_write(16'h2222, 1); check_fword(C_FWRW);
    ctrl(8'h01, 0, 0); tick(500);
    ctrl(8'h04, 0, 0); tick(100);
    ctrl(8'h01, 0, 0); tick(300); ctrl(8'h00, 0, 0);

    // ---- T8 directed correlation windows over every CFG and three WIN_SHIFT values
    cfgs[0]=0; cfgs[1]=2; cfgs[2]=1; cfgs[3]=3; cfgs[4]=4; cfgs[5]=6; cfgs[6]=5; cfgs[7]=7;
    fword_write(16'h1000, 1);
    for (cv = 0; cv < 8; cv = cv + 1) for (wv = 0; wv < 3; wv = wv + 1) begin
      cfg_write((wv == 0) ? 0 : (wv == 1) ? 1 : 3, cfgs[cv]);
      ctrl(8'h05, 0, 0); tick(100);
      N = win_len(m_ws); W = m_sine ? (79 * N) / 8 : N;   // F=0x1000 visits 16 bins: mean weight 9.875
      for (k = 0; k < 10; k = k + 1) begin
        if (wv == 0 || k == 0 || k == 3 || k == 6) begin   // all ADC modes on single windows
          adc_mode = k; adc_late = k[0];
          run_window(8'h03, 1);
          if (!m_dac && !m_neg) begin
            if (k == 3) chk(m_sine ? C_SINECORR : C_WINRES, m_resI == W,  $sformatf("ADC=I cfg=%0d N=%0d: I=%0d exp %0d", m_cfg, N, m_resI, W));
            if (k == 4) chk(m_sine ? C_SINECORR : C_WINRES, m_resI == -W, $sformatf("ADC=~I cfg=%0d N=%0d: I=%0d exp %0d", m_cfg, N, m_resI, -W));
            if (k == 5) chk(m_sine ? C_SINECORR : C_WINRES, m_resQ == W,  $sformatf("ADC=Q cfg=%0d N=%0d: Q=%0d exp %0d", m_cfg, N, m_resQ, W));
            if (k == 6) chk(m_sine ? C_SINECORR : C_WINRES, m_resQ == -W, $sformatf("ADC=~Q cfg=%0d N=%0d: Q=%0d exp %0d", m_cfg, N, m_resQ, -W));
          end
          if (k == 1 || k == 2) chk(m_sine ? C_SINECORR : C_WINRES, m_resI == 0 && m_resQ == 0,
                                    $sformatf("const ADC, whole periods, cfg=%0d: I=%0d Q=%0d", m_cfg, m_resI, m_resQ));
        end
      end
      ctrl(8'h00, 0, 0);
    end
    // FWORD = 0: static references. Rectangular: ADC=1 -> -N/-N, ADC=0 -> +N/+N.
    // Sine weights at phase 0: I bin 0 (weight 2), Q bin 8 (weight 15).
    cfg_write(8'h00, 8'h00); fword_write(16'h0000, 1); ctrl(8'h05, 0, 0);
    adc_mode = 2; run_window(8'h03, 1);
    chk(C_WINRES, m_resI == -256 && m_resQ == -256, $sformatf("F=0 ADC=1: I=%0d Q=%0d", m_resI, m_resQ));
    adc_mode = 1; run_window(8'h07, 1);
    chk(C_WINRES, m_resI == 256 && m_resQ == 256, $sformatf("F=0 ADC=0: I=%0d Q=%0d", m_resI, m_resQ));
    ctrl(8'h00, 0, 0); cfg_write(8'h01, 8'h02); ctrl(8'h05, 0, 0);
    adc_mode = 2; run_window(8'h03, 1);
    chk(C_SINECORR, m_resI == -2*512 && m_resQ == -15*512, $sformatf("F=0 sine ADC=1 N=512: I=%0d Q=%0d (exp -1024/-7680)", m_resI, m_resQ));
    adc_mode = 1; run_window(8'h07, 1);
    chk(C_SINECORR, m_resI == 2*512 && m_resQ == 15*512, $sformatf("F=0 sine ADC=0 N=512: I=%0d Q=%0d", m_resI, m_resQ));
    // FWORD = 0x4000, 0xFFFF, 0x8000 with random data, square and sine weights
    for (cv = 0; cv < 2; cv = cv + 1) begin
      ctrl(8'h00, 0, 0); cfg_write(8'h00, cv ? 8'h02 : 8'h00);
      fword_write(16'h4000, 1); ctrl(8'h05, 0, 0); adc_mode = 0; run_window(8'h03, 1);
      adc_mode = 3; run_window(8'h03, 1);
      if (cv) chk(C_SINECORR, m_resI == (2 + 15) * 128, $sformatf("F=0x4000 sine ADC=I: I=%0d exp %0d", m_resI, 17*128));
      ctrl(8'h00, 0, 0); fword_write(16'hFFFF, 1); ctrl(8'h01, 0, 0); adc_mode = 0; run_window(8'h07, 1);
      ctrl(8'h00, 0, 0); fword_write(16'h8000, 1); ctrl(8'h05, 0, 0); adc_mode = 9; run_window(8'h03, 1);
    end
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00);

    // ---- T8b multi-window lengths: WIN_SHIFT 0..8, and 9/15 clamp to 256 windows
    fword_write(16'h1000, 1);
    for (wv = 0; wv <= 10; wv = wv + 1) begin
      ctrl(8'h00, 0, 0);
      cfg_write((wv <= 8) ? wv : (wv == 9) ? 9 : 15, (wv == 8 || wv == 10) ? 8'h02 : 8'h00);
      ctrl(8'h05, 0, 0);
      adc_mode = (wv == 10) ? 4 : 3; adc_late = 0;
      run_window(8'h03, 1);
      N = win_len(m_ws); W = m_sine ? (79 * N) / 8 : N;
      chk(C_MULTIWIN, m_resI == ((wv == 10) ? -W : W), $sformatf("WIN_SHIFT=%0d sine=%0d ADC=%0sI: I=%0d expected %0d",
          m_ws, m_sine, (wv == 10) ? "~" : "", m_resI, (wv == 10) ? -W : W));
    end
    ctrl(8'h00, 0, 0); cfg_write(8'h02, 8'h00); ctrl(8'h05, 0, 0);
    adc_mode = 0; run_window(8'h03, 1);                              // random data, 1024 samples
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00);

    // ---- T8c negedge capture: same stimulus, sample instants half a clock apart
    // With the ADC toggling 30 ns after each rising edge, negedge capture sees the
    // previous value, so ADC=I (late copy of uo[1]) at F=0x8000 flips sign.
    fword_write(16'h8000, 1);
    for (cv = 0; cv < 2; cv = cv + 1) begin
      ctrl(8'h00, 0, 0); cfg_write(8'h00, cv ? 8'h04 : 8'h00); ctrl(8'h05, 0, 0);
      adc_mode = 3; adc_late = 0;
      run_window(8'h03, 1);
      if (cv) chk(C_ADCNEG, m_resI == -256, $sformatf("negedge capture, ADC = uo[1] changed 30 ns after the edge at F=0x8000: I=%0d exp -256", m_resI));
      else chk(C_ADCNEG, m_resI == 256, $sformatf("posedge capture, ADC = uo[1] at F=0x8000: I=%0d exp 256", m_resI));
      adc_mode = 0; adc_late = 1; run_window(8'h03, 1);
      adc_mode = 7; adc_late = 0; run_window(8'h03, 1);
    end
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00); adc_late = 0;

    // ---- T9 start from disabled with control=3 (enable+start in one write)
    fword_write(16'h0C00, 1); adc_mode = 0;
    run_window(8'h03, 1);

    // ---- T10 control=0 keeps done/results; ignored starts
    ctrl(8'h00, 0, 0);
    chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=0");
    check_status(C_CTRL0); check_results(C_CTRL0);
    n = win_count;
    ctrl(8'h02, 0, 0); tick(300);
    chk(C_STARTIGN, win_count == n && uo[3] == 0 && uo[4] == 1, "control=2 started a window or cleared ready");
    check_status(C_STARTIGN); check_results(C_STARTIGN);
    ctrl(8'h06, 0, 0); tick(300);
    chk(C_STARTIGN, win_count == n && uo[4] == 1, "control=6 started a window or cleared ready");
    check_status(C_STARTIGN);
    ctrl(8'h01, 0, 0); tick(50);
    chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=1");
    check_status(C_CTRL0); check_results(C_CTRL0);
    ctrl(8'h05, 0, 0); tick(50);
    chk(C_CTRL0, uo[4] == 1'b1 && win_count == n, "uo[4] dropped / window after control=5");
    check_status(C_CTRL0);
    for (k = 0; k < 4; k = k + 1) check_burst(urand(0) % 16, 1 + urand(0) % 16, C_BURST);

    // ---- T11 back-to-back single windows at max SPI rate
    for (k = 0; k < 2; k = k + 1) begin
      tmode = k;
      adc_mode = 0;
      n = win_count;
      start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); c = last_commit;
      start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0);
      $display("B2B tmode=%0d: start commits %0d clk apart; first window sampled edges %0d..%0d after commit 1",
               tmode, last_commit - c, start_lat, start_lat + 255);
      wait_window(n + 2);
      chk(C_B2B, win_count == n + 2, $sformatf("back-to-back: %0d windows instead of 2", win_count - n));
      check_results(C_B2B); check_status(C_B2B);
      starts_pending = 0;
    end
    tmode = 0;

    // ---- T11b start / phase_clear while busy are ignored (in spec with WIN_SHIFT >= 1)
    for (k = 0; k < 2; k = k + 1) begin
      ctrl(8'h00, 0, 0); cfg_write(8'h02, k ? 8'h03 : 8'h00); fword_write(16'h0A40, 1); ctrl(8'h05, 0, 0); tick(30);
      adc_mode = 0;
      n = win_count;
      ctrl(8'h03, 1, 0);
      ctrl(8'h03, 0, 1);                                   // start while busy
      ctrl(8'h07, 0, 1);                                   // phase clear + start while busy
      chk(C_STARTIGN, uo[3] == 1'b1, "integration not running after ignored writes (TB timing)");
      wait_window(n + 1); tick(400);
      chk(C_STARTIGN, win_count == n + 1, $sformatf("start while busy: %0d integrations", win_count - n));
      check_results(C_WINRES); check_status(C_STATUS);
      verify_to(cyc - 5);
    end

    // ---- T11c control=0 / control=4 abort an integration in flight
    for (k = 0; k < 3; k = k + 1) begin
      ctrl(8'h00, 0, 0); cfg_write(8'h02 + k, 8'h00 + k); ctrl(8'h05, 0, 0); tick(20);
      n = win_count;
      ctrl(8'h03, 1, 0);
      tick(50 + urand(0) % 200);
      abort_ok = 1;
      ctrl((k == 1) ? 8'h04 : 8'h00, 0, 1);
      chk(C_ABORT, uo[3] == 1'b0, "uo[3] still high after abort");
      tick(win_len(m_ws) + 200);
      abort_ok = 0;
      chk(C_ABORT, win_count == n && uo[4] == 1'b0, $sformatf("abort: %0d integrations completed, uo[4]=%b", win_count - n, uo[4]));
      check_status(C_ABORT);
      m_res_ok = 0;
      check_results(C_ABORT);                              // format only: results undefined after abort
      ctrl(8'h05, 0, 0); adc_mode = 8; run_window(8'h03, 1);   // a following integration is exact again
    end
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00);

    // ---- T12 reads during an integration
    cfg_write(8'h02, 8'h00); ctrl(8'h05, 0, 0);
    adc_mode = 0;
    t = win_count + 1;
    start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
    rd(0, d8);
    chk(C_STATUS, d8 == 8'h03, $sformatf("status during integration %h (expected 0x03 enabled+busy)", d8));
    rd(8, d8);
    $display("INFO: I[7:0] read during integration returned %h (partial sum; undefined by spec)", d8);
    wait_window(t);
    check_results(C_WINRES);
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00);

    // ---- T13 SPI timing extremes: jittered, huge SCK/CS gaps, very long CS-high gap
    for (k = 0; k < 4; k = k + 1) begin
      tmode = 2 + (k & 1);
      ctrl(8'h00, 0, 0);
      F = urand(0); fword_write(F, k[1]); check_fword(C_FWRW);
      cfg_write(urand(0) % 3, urand(0)); check_cfg(C_CFG);
      ctrl(8'h05, 0, 0);
      adc_mode = urand(0) % 10;
      run_window(8'h03, 1);
      check_burst(urand(0) % 16, 1 + urand(0) % 17, C_BURST);
      tick(100000);
      verify_to(cyc - 20);
      run_window(8'h03, 1);
    end
    tmode = 0;
    ctrl(8'h00, 0, 0); cfg_write(8'h00, 8'h00);

    // ---- T14 reset / deselect: immediate output safety, defaults, SPI ignored
    for (k = 0; k < 4; k = k + 1) begin
      ctrl(8'h00, 0, 0); fword_write(16'h3456, 1); cfg_write(8'h01, 8'h07); ctrl(8'h05, 0, 0); adc_mode = 0;
      run_window(8'h03, 0);
      start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
      tick(urand(0) % 400);
      do_reset(k[0], 3 + (urand(0) % 40));
      check_defaults;
      chk(C_RSTDEF, uo[4:0] == 5'b0, "outputs not idle after reset release");
    end
    for (k = 0; k < 2; k = k + 1) begin
      tick(1);
      fork
        spi_frame({8'h83, 8'h00}, 16);
        begin
          wait (csn == 1'b0); @(posedge uo[0]); #3;
          c = cyc; model_reset(c);
          if (k) ena = 0; else rst_n = 0;
          #0.1 chk(C_RSTIMM, uo[0] == 1'b0 && uo[4:0] == 0, "MISO not low immediately on reset");
          nreset_imm_nonzero = nreset_imm_nonzero + 1;
        end
      join
      #13 rst_n = 1; ena = 1; tick(12);
      rd(3, d8); chk(C_ID, d8 == 8'hA2, "ID after MISO reset");
    end
    for (k = 0; k < 2; k = k + 1) begin
      tick(1);
      #5 if (k) ena = 0; else rst_n = 0;
      c = cyc; model_reset(c);
      tick(1);
      wr(1, 8'h77); wr(2, 8'h66); wr(4, 8'h05); wr(5, 8'h07); wr(0, 8'h07);
      chk(C_RSTSPI, uo[4:0] == 0, "outputs active in reset");
      #9 rst_n = 1; ena = 1; tick(12);
      check_fword(C_RSTSPI); check_cfg(C_RSTSPI); check_status(C_RSTSPI);
    end

    // ---- T15 randomized
    for (it = 0; it < nrand; it = it + 1) begin
      r = urand(0);
      tmode = r[1:0];
      if (m_en) ctrl(8'h00, 0, 0);
      r = urand(0);
      case (r[2:0])
        0: begin r = urand(0); F = fl[r % 16]; end
        1: begin r = urand(0); F = {r[7:0], 8'h00}; end
        2: begin r = urand(0); F = r[14:0]; end
        default: F = urand(0);
      endcase
      r = urand(0);
      fword_write(F, r[0]);
      if (r[3:2] == 0) check_fword(C_FWRW);
      if (r[12:10] != 0) begin
        cfg_write({urand(0) & 32'hF0} | pick_ws(urand(0)), urand(0));
        if (r[13]) check_cfg(C_CFG);
      end
      case (r[5:4])
        0, 1: ctrl(8'h05, 0, 0);
        2: ctrl(8'h01, 0, 0);
        3: begin ctrl(8'h04, 0, 0); ctrl(8'h01, 0, 0); end
      endcase
      if (r[7:6] == 0) begin
        fword_write(urand(0), r[8]); check_fword(C_FWLOCK);
        cfg_write(urand(0), urand(0)); check_cfg(C_CFG);
      end
      tick(urand(0) % 600);
      r = urand(0);
      adc_mode = r % 10; adc_late = r[8];
      sv = r[10:9] == 0 ? 8'h07 : 8'h03;
      if (r[13:11] == 0 && tmode < 2 && m_ws == 0) begin
        n = win_count;
        start_tag = 1; wr(0, sv); nco_ctrl(sv, last_commit, 0);
        start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0);
        wait_window(n + 2);
        chk(C_B2B, win_count == n + 2, "random back-to-back");
        starts_pending = 0;
        check_results(C_WINRES);
      end else if (r[13:11] == 1 && m_ws >= 1 && tmode < 2) begin
        n = win_count;
        ctrl(sv, 1, 0);
        ctrl(r[14] ? 8'h07 : 8'h03, 0, 1);
        wait_window(n + 1); tick(300);
        chk(C_STARTIGN, win_count == n + 1, "random start while busy");
        check_results(C_WINRES);
      end else if (r[13:11] == 2 && m_ws >= 2 && tmode < 2) begin
        n = win_count;
        ctrl(sv, 1, 0);
        tick(urand(0) % 200);
        abort_ok = 1; ctrl(r[14] ? 8'h04 : 8'h00, 0, 1);
        tick(win_len(m_ws) + 100); abort_ok = 0;
        chk(C_ABORT, win_count == n && uo[4] == 1'b0, "random abort");
        m_res_ok = 0;
        check_status(C_ABORT);
        ctrl(8'h01, 0, 0);
        run_window(8'h03, 1);
      end else begin
        run_window(sv, r[14]);
      end
      r = urand(0);
      if (r[1:0] == 0) begin
        ctrl(8'h00, 0, 0);
        chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=0 (random)");
        check_status(C_CTRL0); check_results(C_CTRL0);
      end
      if (r[9:7] == 0) check_burst(urand(0) % 16, 1 + urand(0) % 18, C_BURST);
      if (r[6:2] == 0) begin
        if (!m_en) ctrl(8'h01, 0, 0);
        start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
        tick(urand(0) % 260);
        do_reset(r[10], 2 + (urand(0) % 20));
        check_defaults;
      end
      verify_to(cyc - 20);
    end
    tmode = 0;
    if (m_en) ctrl(8'h00, 0, 0);
    verify_to(cyc - 5);

    // ---- T16 out-of-spec informational: SPI faster than documented
    if (!nooos) begin
      oos_mode = 1;
      $display("---- out-of-spec informational tests (fast SCK) ----");
      cfg_write(8'h00, 8'h00);
      fword_write(16'h1000, 1);
      ctrl(8'h05, 0, 0); tick(50);
      tmode = 0;
      oos_tests;
      oos_mode = 0;
    end

    // ---- summary
    tick(20);
    $display("");
    $display("==================== tb_indep summary (seed=%0d) ====================", seed);
    xb = 0;
    for (k = 0; k < NC; k = k + 1) begin
      $display("%-22s pass=%7d fail=%5d %0s", cname[k], npass[k], nfail[k],
               (k == C_AMBIG || k == C_OOS) ? "(informational)" : (nfail[k] ? "<-- FAIL" : ""));
      if (k != C_AMBIG && k != C_OOS) xb = xb + nfail[k];
    end
    $display("integrations completed=%0d (multi-window %0d, sine-weighted %0d, DS DAC %0d, negedge %0d), full-scale rectangular=%0d",
             win_count, n_multiwin, n_sinewin, n_dacwin, n_negwin, n_fullscale);
    $display("NCO cycles checked=%0d (DS DAC %0d), total cycles=%0d", nco_cycles_checked, dac_cycles_checked, cyc);
    $display("start latency (first sampling edge - commit edge)=%0d clk; max MISO-high after CSN rise=%0d clk; resets with nonzero outputs=%0d",
             start_lat, miso_lat_max, nreset_imm_nonzero);
    $display("D_en=%0d D_dis=%0d D_clr=%0d D_hold=%0d; references while disabled: %0s", D_en, D_dis, D_clr, D_hold,
             dis_zero ? "forced low (phase held internally)" : "frozen at held phase");
    if (xb == 0) $display("RESULT: PASS"); else $display("RESULT: FAIL (%0d failing checks)", xb);
    $finish;
  end

  // fast SPI frame (half period hp) used only in out-of-spec tests
  task fast_frame(input [15:0] word, input integer hp);
    integer i;
    begin
      csn = 0; sck = 0; mosi = word[15]; tick(hp);
      for (i = 0; i < 16; i = i + 1) begin
        miso_cap = {miso_cap[14:0], uo[0]};
        sck = 1;
        if (i == 15) begin
          last_commit = cyc;
          if (start_tag) begin starts_pending = starts_pending + 1; last_start_commit = cyc; rdy_clear_ok = 1; start_tag = 0; end
        end
        tick(hp); sck = 0;
        if (i < 15) mosi = word[14-i];
        if (i < 15) tick(hp);
      end
      tick(hp); csn = 1; tick(hp);
    end
  endtask

  task oos_tests;
    integer hp, ok, n0, cS, x;
    reg [7:0] s;
    begin
      ok = 0;
      for (hp = 2; hp <= 8 && !ok; hp = hp + 1) begin
        fast_frame(16'h8300, hp);
        if (miso_cap[7:0] == 8'hA2) begin ok = 1; $display("INFO: ID reads correctly at SCK half-period %0d clk", hp); end
      end
      hp = hp - 1;
      if (!ok) $display("INFO: no faster SPI works; skipping OOS mid-window tests");
      else begin
        // single 256-sample window: second start lands mid-window only with fast SPI
        n0 = win_count;
        start_tag = 1; fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 0); m_done = 0; cS = last_commit;
        tick(20);
        fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 1);
        $display("INFO: start-while-busy commit at +%0d clk after accepted start", last_commit - cS);
        wait_window(n0 + 1); tick(300);
        chk(C_STARTIGN, win_count == n0 + 1, $sformatf("start while busy: %0d windows", win_count - n0));
        check_results(C_WINRES);
        n0 = win_count;
        start_tag = 1; fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
        tick(20);
        fast_frame(16'h0007, hp); nco_ctrl(8'h07, last_commit, 1);
        wait_window(n0 + 1); tick(300);
        chk(C_STARTIGN, win_count == n0 + 1, "control=7 while busy restarted window");
        verify_to(cyc - 5);
        n0 = win_count;
        start_tag = 1; fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
        tick(20);
        abort_ok = 1;
        fast_frame(16'h0000, hp); nco_ctrl(8'h00, last_commit, 1); m_en = 0;
        cS = last_commit;
        x = 0; while (uo[3] && x < 300) begin tick(1); x = x + 1; end
        $display("INFO: uo[3] fell %0d clk after control=0 returned (commit+%0d)", x, cyc - cS);
        tick(300);
        abort_ok = 0;
        chk(C_CTRL0, win_count == n0 && uo[4] == 1'b0, $sformatf("abort: windows=%0d uo[4]=%b", win_count - n0, uo[4]));
        fast_frame(16'h8000, hp); s = miso_cap[7:0];
        $display("INFO: status after abort = %h", s);
        chk(C_CTRL0, s[1:0] == 2'b00, $sformatf("status after abort %h", s));
      end
    end
  endtask
endmodule
`default_nettype wire
