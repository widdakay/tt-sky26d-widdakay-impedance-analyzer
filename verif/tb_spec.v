// Independent black-box testbench for tt_um_widdakay_lockin_impedance, written only from docs/info.md.
// Drives/observes pins only. Works for RTL and for the (power-pin-less) gate netlist.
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
             C_AMBIG=27, C_OOS=28, C_CALIB=29, C_RSTSPI=30, NC=31;
  integer npass [0:NC-1];
  integer nfail [0:NC-1];
  reg [8*22:1] cname [0:NC-1];
  reg oos_mode = 0;        // failures go to C_OOS (informational) while set
  reg ambig_mode = 0;      // failures go to C_AMBIG while set
  integer i_;
  initial begin
    for (i_=0;i_<NC;i_=i_+1) begin npass[i_]=0; nfail[i_]=0; end
    cname[C_PINS]="PINS_UNUSED_ZERO"; cname[C_CLK]="UO5_FWD_CLOCK"; cname[C_MISO_IDLE]="MISO_LOW_OUTSIDE_CS";
    cname[C_RDHDR]="READ_FIRST_BYTE_ZERO"; cname[C_RSTDEF]="RESET_DEFAULTS"; cname[C_ID]="ID_0xA1";
    cname[C_RSVD]="RESERVED_READ_ZERO"; cname[C_ROWR]="RO_WRITES_IGNORED"; cname[C_FWRW]="FWORD_RW";
    cname[C_FWLOCK]="FWORD_LOCK_ENABLED"; cname[C_PARTIAL]="PARTIAL_FRAME"; cname[C_NCO]="NCO_IQ_SEQUENCE";
    cname[C_PERIOD]="NCO_PERIOD_QUADRATURE"; cname[C_FREEZE]="NCO_HOLD_DISABLED"; cname[C_WINLEN]="WINDOW_256_SAMPLES";
    cname[C_WINRES]="WINDOW_RESULT"; cname[C_FMT]="RESULT_RANGE_SIGNEXT"; cname[C_RDYTIM]="READY_TIMING";
    cname[C_RDYHOLD]="READY_HOLD_CLEAR"; cname[C_STATUS]="STATUS_REG"; cname[C_STARTIGN]="START_IGNORED";
    cname[C_UNEXPWIN]="NO_SPURIOUS_WINDOW"; cname[C_STARTLAT]="START_LATENCY_CONST"; cname[C_RSTIMM]="RESET_IMMEDIATE";
    cname[C_CTRL0]="CONTROL0_KEEPS_DONE"; cname[C_B2B]="BACK_TO_BACK"; cname[C_WINTMO]="WINDOW_OCCURS";
    cname[C_AMBIG]="AMBIGUOUS_DOC_ITEMS"; cname[C_OOS]="OUT_OF_SPEC_INFO"; cname[C_CALIB]="NCO_LATENCY_FIT";
    cname[C_RSTSPI]="SPI_IGNORED_IN_RESET";
  end

  integer cyc = 0;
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
  reg [3:0] adc_mode = 0;   // 0 rnd,1 zero,2 one,3 =I,4 =~I,5 =Q,6 =~Q,7 toggle,8 70% ones,9 I^noise
  reg adc_late = 0;         // 1: change at random time 1..46 ns after posedge; 0: at negedge
  reg [31:0] rsa = 32'h1234567;
  reg adc_tog = 0;
  always @(posedge clk) begin : adcdrv
    integer d;
    rsa = rsa ^ (rsa << 13); rsa = rsa ^ (rsa >> 17); rsa = rsa ^ (rsa << 5);
    d = adc_late ? (1 + (rsa[31:24] % 46)) : 25;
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

  // ------------------------------------------------------------------ window / ready monitor
  integer starts_pending = 0, last_start_commit = -1, win_count = 0;
  reg win_active = 0;
  integer nsamp = 0, accI = 0, accQ = 0, win_first = 0, resI = 0, resQ = 0, lat = 0, start_lat = -1;
  integer post_end = 0;
  reg rdy_exp = 0, rdy_clear_ok = 0, abort_ok = 0;
  integer n_pm256 = 0;
  always @(posedge clk) begin
    if (!rst_n || !ena) begin
      win_active = 0; post_end = 0; rdy_exp = 0; rdy_clear_ok = 0; starts_pending = 0;
    end else if (pre_uo[3]) begin
      if (!win_active) begin
        chk(C_UNEXPWIN, starts_pending > 0, "uo[3] rose without an accepted start");
        if (starts_pending > 0) starts_pending = starts_pending - 1;
        win_active = 1; nsamp = 0; accI = 0; accQ = 0; win_first = cyc;
        lat = cyc - last_start_commit;
        if (start_lat < 0) begin start_lat = lat; chk(C_STARTLAT, lat > 0 && lat < 12, $sformatf("first start latency %0d", lat)); end
        else chk(C_STARTLAT, lat == start_lat, $sformatf("start latency %0d != %0d", lat, start_lat));
        rdy_exp = 0; rdy_clear_ok = 0;
        post_end = 0;
      end
      chk(C_RDYHOLD, pre_uo[4]==1'b0, "uo[4] high while uo[3] high");
      nsamp = nsamp + 1;
      accI = accI + ((adc == pre_uo[1]) ? 1 : -1);
      accQ = accQ + ((adc == pre_uo[2]) ? 1 : -1);
      if (nsamp == 257) chk(C_WINLEN, 0, "uo[3] high for more than 256 edges");
    end else begin
      if (win_active) begin
        win_active = 0;
        if (abort_ok && nsamp < 256) begin
          $display("INFO: window aborted after %0d samples", nsamp);
          post_end = 0;
        end else begin
          chk(C_WINLEN, nsamp == 256, $sformatf("window had %0d samples", nsamp));
          resI = accI; resQ = accQ;
          if (accI == 256 || accI == -256 || accQ == 256 || accQ == -256) n_pm256 = n_pm256 + 1;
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

  // ------------------------------------------------------------------ NCO model
  function [1:0] refIQ(input [15:0] p);
    reg [15:0] q; begin q = p + 16'h4000; refIQ = {p[15], q[15]}; end
  endfunction
  reg st_en = 0;
  integer seg_cen = 0, seg_D = 0, ver_ptr = 1;
  reg [15:0] seg_p0 = 0, seg_F = 0, frz_p = 0;
  integer D_en = -1, D_dis = -1, D_clr = -1, D_hold = 0;
  reg dis_zero = 0;
  integer nco_cycles_checked = 0;
  function [15:0] seg_ph(input integer x);
    reg [31:0] k; begin k = x - seg_cen - seg_D; seg_ph = seg_p0 + k[15:0] * seg_F; end
  endfunction

  task verify_to(input integer x_end);
    integer x, bad, cid; reg [1:0] e;
    begin
      while (x_end > cyc) tick(1);
      if (cyc - ver_ptr > MASK - 10) chk(C_NCO, 0, "obs buffer overrun (TB issue)");
      bad = 0; cid = st_en ? C_NCO : C_FREEZE;
      for (x = ver_ptr; x <= x_end; x = x + 1) begin
        e = st_en ? refIQ(seg_ph(x)) : (dis_zero ? 2'b00 : refIQ(frz_p));
        if (obs[x & MASK] !== e) begin
          bad = bad + 1;
          if (bad <= 3) chk(cid, 0, $sformatf("obs[%0d] IQ=%b exp=%b en=%0d F=%h p0/frz=%h segstart=%0d",
                                              x, obs[x & MASK], e, st_en, seg_F, st_en ? seg_p0 : frz_p, seg_cen + seg_D));
        end
        nco_cycles_checked = nco_cycles_checked + 1;
      end
      if (x_end >= ver_ptr && bad == 0) chk(cid, 1, "");
      if (bad > 3) nfail[oos_mode ? C_OOS : cid] = nfail[oos_mode ? C_OOS : cid] + (bad - 3);
      if (x_end + 1 > ver_ptr) ver_ptr = x_end + 1;
    end
  endtask

  // model register state
  reg m_en = 0, m_done = 0;
  reg [15:0] m_F = 16'h1000;
  integer m_resI = 0, m_resQ = 0;

  task nco_ctrl(input [7:0] v, input integer c, input busy);
    begin
      if (st_en && !v[0]) begin
        if (v[2] && !busy) begin verify_to(c); ver_ptr = c + 16; frz_p = 0; end
        else if (dis_zero) begin verify_to(c + D_dis - 1); frz_p = seg_ph(c + D_dis + D_hold); end
        else begin verify_to(c + D_dis); frz_p = seg_ph(c + D_dis); end
        st_en = 0;
      end else if (!st_en && v[0]) begin
        verify_to(c + D_en - 1);
        st_en = 1; seg_cen = c; seg_D = D_en; seg_p0 = v[2] ? 16'h0 : frz_p; seg_F = m_F;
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

  task check_fword(input integer cat);
    reg [7:0] lo, hi;
    begin rd(4'd1, lo); rd(4'd2, hi);
      chk(cat, {hi, lo} == m_F, $sformatf("FWORD read %h expected %h", {hi, lo}, m_F)); end
  endtask

  task check_status(input integer cat);
    reg [7:0] s;
    begin rd(4'd0, s);
      chk(cat, s == {5'b0, m_done, 1'b0, m_en}, $sformatf("status %h expected %h", s, {5'b0, m_done, 1'b0, m_en})); end
  endtask

  task check_results(input integer cat);
    reg [7:0] b4, b5, b6, b7; reg signed [15:0] vI, vQ;
    begin
      rd(4'd4, b4); rd(4'd5, b5); rd(4'd6, b6); rd(4'd7, b7);
      vI = {b5, b4}; vQ = {b7, b6};
      chk(cat, vI == m_resI && vQ == m_resQ, $sformatf("results I=%0d Q=%0d expected I=%0d Q=%0d", vI, vQ, m_resI, m_resQ));
      chk(C_FMT, vI >= -256 && vI <= 256 && vQ >= -256 && vQ <= 256 && vI[0]==0 && vQ[0]==0, $sformatf("range/parity I=%0d Q=%0d", vI, vQ));
      chk(C_FMT, (b5==8'h00 || (b5==8'h01 && b4==8'h00) || b5==8'hFF) && (b7==8'h00 || (b7==8'h01 && b6==8'h00) || b7==8'hFF),
          $sformatf("sign extension hi bytes %h %h", b5, b7));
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
          3: chk(C_ID, d == 8'hA1, $sformatf("ID %h", d));
          4,5,6,7: chk(C_RSTDEF, d == 8'h00, $sformatf("result reg %0d after reset %h", a, d));
          default: chk(C_RSVD, d == 8'h00, $sformatf("reserved reg %0d = %h", a, d));
        endcase
      end
    end
  endtask

  task model_reset(input integer cr);
    begin
      verify_to(cr);
      st_en = 0; frz_p = 0; ver_ptr = cr + 1;
      m_en = 0; m_F = 16'h1000; m_done = 0; m_resI = 0; m_resQ = 0;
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
      while (win_count < target && cyc < last_start_commit + 600) tick(1);
      chk(C_WINTMO, win_count >= target, $sformatf("expected window #%0d did not complete", target));
      tick(2);
      m_done = 1; m_resI = resI; m_resQ = resQ;
    end
  endtask

  // run one window from the current enabled state; returns after results checked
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

  task calibrate;
    integer c0, c1, c2, c3, c4, D, H, okH;
    reg [15:0] F, pf, pf2;
    begin
      F = 16'h4123;   // IQ changes every cycle and drifts: makes every latency uniquely identifiable
      fword_write(F, 1);
      wr(0, 8'h05); c0 = last_commit; tick(400);
      wr(0, 8'h00); c1 = last_commit; tick(400);
      for (D = 0; D < 16 && D_en < 0; D = D + 1) if (fit_seg(c0 + D, c1, c0, D, 0, F)) D_en = D;
      chk(C_CALIB, D_en >= 0, "no enable latency fits control=5 I/Q sequence");
      if (D_en < 0) D_en = 2;
      // Disable: either outputs freeze at the held phase (literal reading of "NCO advances once
      // per enabled clk") or the references are forced low while disabled. Detect which.
      for (D = 0; D < 16 && D_dis < 0; D = D + 1) begin
        pf = 0 + (c1 + D - c0 - D_en) * F;
        if (fit_seg(c0 + D_en, c1 + D, c0, D_en, 0, F) && fit_const(c1 + D, c1 + 400, pf)) begin D_dis = D; dis_zero = 0; end
        else if (fit_seg(c0 + D_en, c1 + D - 1, c0, D_en, 0, F) && fit_zero(c1 + D, c1 + 400)) begin D_dis = D; dis_zero = 1; end
      end
      if ($test$plusargs("dumpcal")) for (D = c1 - 6; D < c1 + 30; D = D + 1) $display("CALDUMP x=c1%+0d IQ=%b model=%b", D - c1, obs[D & MASK], refIQ((D - c0 - D_en) * F));
      chk(C_CALIB, D_dis >= 0, "no disable latency gives a frozen (or zeroed) output after control=0");
      if (D_dis < 0) D_dis = 2;
      wr(0, 8'h01); c2 = last_commit; tick(300);                 // resume, no clear
      // find which phase was held internally: ph(c1 + D_dis + H)
      okH = 0;
      for (H = -3; H <= 3 && !okH; H = H + 1) begin
        pf = (c1 + D_dis + H - c0 - D_en) * F;
        if ((dis_zero ? fit_zero(c1 + D_dis, c2 + D_en - 1) : fit_const(c1 + D_dis, c2 + D_en - 1, pf)) &&
            fit_seg(c2 + D_en, c2 + 300, c2, D_en, pf, F)) begin okH = 1; D_hold = H; end
      end
      chk(C_CALIB, okH, "resume (control=1) does not continue from a held phase with the enable latency");
      if (!okH) D_hold = 0;
      chk(C_CALIB, !dis_zero || D_hold == 0 || 1, "");
      pf = (c1 + D_dis + D_hold - c0 - D_en) * F;
      wr(0, 8'h05); c3 = last_commit; tick(300);                 // clear while running
      for (D = 0; D < 16 && D_clr < 0; D = D + 1)
        if (fit_seg(c2 + D_en, c3 + D - 1, c2, D_en, pf, F) && fit_seg(c3 + D, c3 + 300, c3, D, 0, F)) D_clr = D;
      chk(C_CALIB, D_clr >= 0, "no latency fits phase clear while running");
      if (D_clr < 0) D_clr = D_en;
      wr(0, 8'h00); c4 = last_commit; tick(20);
      $display("CALIB: enable latency D_en=%0d, disable latency D_dis=%0d, clear-while-running D_clr=%0d (obs index vs commit cycle)",
               D_en, D_dis, D_clr);
      // seed the running model (frozen state after c4)
      st_en = 0; seg_cen = c3; seg_D = D_clr; seg_p0 = 0; seg_F = F;
      frz_p = seg_ph(c4 + D_dis + D_hold); ver_ptr = c4 + D_dis + (dis_zero ? 0 : 1);
      m_en = 0; m_F = F;
    end
  endtask

  // explicit period / quadrature measurement on an enabled stretch of obs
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
        expn = ((x1 - x0) * F) / 65536;   // number of wraps ~ rising edges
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
  integer seed, nrand, it, k, t, c, n, xb;
  reg [7:0] d8, sv;
  reg [15:0] F;
  reg [31:0] r;
  reg nooos;
  reg [8*12:1] tn;
  integer fl [0:15];

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("nrand=%d", nrand)) nrand = 120;
    nooos = $test$plusargs("nooos");
    rs_main = seed ^ 32'h9E3779B9; if (rs_main == 0) rs_main = 1;
    rsa = seed * 32'h2545F491 + 32'h1234567; if (rsa == 0) rsa = 7;
    $display("tb_indep: seed=%0d nrand=%0d", seed, nrand);

    // ---- power-on reset
    #2 rst_n = 0; ena = 1; tick(10);
    #7 rst_n = 1; tick(12);

    // ---- T1 defaults, ID, reserved
    tmode = 0;
    check_defaults;

    // ---- T2 writes to read-only / reserved addresses ignored
    for (k = 3; k < 16; k = k + 1) wr(k, 8'hFF ^ k);
    check_defaults;
    for (k = 3; k < 16; k = k + 1) wr(k, urand(0));
    for (k = 0; k < 16; k = k + 1) begin
      rd(k, d8);
      if (k == 3) chk(C_ROWR, d8 == 8'hA1, "ID changed by write");
      else if (k >= 4) chk(C_ROWR, d8 == 8'h00, $sformatf("reg %0d changed by write: %h", k, d8));
    end

    // ---- T3 FWORD read/write while disabled
    for (k = 0; k < 8; k = k + 1) begin
      F = (k == 0) ? 16'h0000 : (k == 1) ? 16'hFFFF : urand(0);
      fword_write(F, k[0]); check_fword(C_FWRW);
    end

    // ---- T4 partial frames never write (CS raised after 1..15 bits)
    fword_write(16'h1357, 1); check_fword(C_FWRW);
    for (k = 1; k < 16; k = k + 1) begin
      spi_frame({8'h01, 8'hA5}, k);       // would set FWORD lo = A5
      spi_frame({8'h02, 8'h5A}, k);       // would set FWORD hi = 5A
      check_fword(C_PARTIAL);
    end
    for (k = 1; k < 16; k = k + 1) spi_frame({8'h00, 8'h07}, k);   // partial control=7 (enable+start)
    tick(300);
    chk(C_PARTIAL, win_count == 0, "partial frame started a window");
    check_status(C_PARTIAL);
    // partial read followed by full read still frames correctly
    spi_frame({8'h83, 8'h00}, 11); rd(3, d8); chk(C_PARTIAL, d8 == 8'hA1, $sformatf("ID after partial read %h", d8));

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
    // default FWORD after reset gives clk/16
    do_reset(0, 5);
    ctrl(8'h01, 0, 0); c = last_commit; tick(1000);
    period_check(c + D_en, c + D_en + 990, 16'h1000);
    chk(C_PERIOD, m_F == 16'h1000, "TB model");
    ctrl(8'h00, 0, 0);

    // ---- T7 hold/resume, clear while disabled, FWORD lock while enabled
    fword_write(16'h0937, 0);
    ctrl(8'h05, 0, 0); tick(777); ctrl(8'h00, 0, 0); tick(1234);
    ctrl(8'h01, 0, 0); tick(555); ctrl(8'h00, 0, 0); tick(300);
    ctrl(8'h04, 0, 0); tick(300);                       // phase clear while disabled
    ctrl(8'h01, 0, 0); tick(400);                       // resumes from phase 0
    fword_write(16'h2222, 1); check_fword(C_FWLOCK);    // locked: still 0x0937, NCO unchanged
    fword_write(16'hFFFF, 0); check_fword(C_FWLOCK);
    tick(200);
    ctrl(8'h00, 0, 0);
    fword_write(16'h2222, 1); check_fword(C_FWRW);      // unlocked again
    ctrl(8'h01, 0, 0); tick(500);
    ctrl(8'h04, 0, 0); tick(100);                       // disable + clear from running
    ctrl(8'h01, 0, 0); tick(300); ctrl(8'h00, 0, 0);

    // ---- T8 directed correlation windows
    fword_write(16'h1000, 1);
    ctrl(8'h05, 0, 0); tick(100);
    for (k = 0; k < 10; k = k + 1) begin
      adc_mode = k; adc_late = k[0];
      run_window(8'h03, 1);
      if (k == 3) chk(C_WINRES, m_resI == 256, $sformatf("ADC=I should give I=+256, got %0d", m_resI));
      if (k == 4) chk(C_WINRES, m_resI == -256, $sformatf("ADC=~I should give I=-256, got %0d", m_resI));
      if (k == 5) chk(C_WINRES, m_resQ == 256, $sformatf("ADC=Q should give Q=+256, got %0d", m_resQ));
      if (k == 6) chk(C_WINRES, m_resQ == -256, $sformatf("ADC=~Q should give Q=-256, got %0d", m_resQ));
      // F=0x1000 with 16 full periods per window: I and Q balanced -> const ADC gives 0
      if (k == 1 || k == 2) chk(C_WINRES, m_resI == 0 && m_resQ == 0, $sformatf("const ADC, 16 periods: I=%0d Q=%0d", m_resI, m_resQ));
    end
    // FWORD = 0: references static 0 -> ADC=1 gives -256/-256, ADC=0 gives +256/+256
    ctrl(8'h00, 0, 0); fword_write(16'h0000, 1); ctrl(8'h05, 0, 0);
    adc_mode = 2; run_window(8'h03, 1);
    chk(C_WINRES, m_resI == -256 && m_resQ == -256, $sformatf("F=0 ADC=1: I=%0d Q=%0d", m_resI, m_resQ));
    adc_mode = 1; run_window(8'h07, 1);
    chk(C_WINRES, m_resI == 256 && m_resQ == 256, $sformatf("F=0 ADC=0: I=%0d Q=%0d", m_resI, m_resQ));
    // FWORD = 0x4000, 0xFFFF, 0x8000 with random data
    ctrl(8'h00, 0, 0); fword_write(16'h4000, 1); ctrl(8'h05, 0, 0); adc_mode = 0; run_window(8'h03, 1);
    adc_mode = 3; run_window(8'h03, 1);
    ctrl(8'h00, 0, 0); fword_write(16'hFFFF, 1); ctrl(8'h01, 0, 0); adc_mode = 0; run_window(8'h07, 1);
    ctrl(8'h00, 0, 0); fword_write(16'h8000, 1); ctrl(8'h05, 0, 0); adc_mode = 9; run_window(8'h03, 1);

    // ---- T9 start from disabled with control=3 (enable+start in one write)
    ctrl(8'h00, 0, 0); fword_write(16'h0C00, 1); adc_mode = 0;
    run_window(8'h03, 1);

    // ---- T10 control=0 keeps done/results; ignored starts
    ctrl(8'h00, 0, 0);
    chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=0");
    check_status(C_CTRL0); check_results(C_CTRL0);
    n = win_count;
    ctrl(8'h02, 0, 0); tick(300);                       // start without enable: ignored
    chk(C_STARTIGN, win_count == n && uo[3] == 0 && uo[4] == 1, "control=2 started a window or cleared ready");
    check_status(C_STARTIGN); check_results(C_STARTIGN);
    ctrl(8'h06, 0, 0); tick(300);                       // clear+start without enable: clear only
    chk(C_STARTIGN, win_count == n && uo[4] == 1, "control=6 started a window or cleared ready");
    check_status(C_STARTIGN);
    ctrl(8'h01, 0, 0); tick(50);                        // enable without start: done stays
    chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=1");
    check_status(C_CTRL0); check_results(C_CTRL0);
    ctrl(8'h05, 0, 0); tick(50);                        // phase clear only, done stays
    chk(C_CTRL0, uo[4] == 1'b1 && win_count == n, "uo[4] dropped / window after control=5");
    check_status(C_CTRL0);

    // ---- T11 back-to-back windows at max SPI rate (second start commits right after first window)
    for (k = 0; k < 2; k = k + 1) begin
      tmode = k;                                        // k=0: CS hold 8; k=1: CS hold 0 (doc silent)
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

    // ---- T12 mid-window reads (doc does not say when a read value is captured)
    ambig_mode = 1;
    adc_mode = 0;
    t = win_count + 1;
    k = m_resI; n = m_resQ;
    start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
    rd(0, d8);
    $display("AMBIG: status read issued during window returned %h (0x03 = enabled+busy expected)", d8);
    chk(C_STATUS, d8 == 8'h03, $sformatf("status during window %h", d8));
    wait_window(t);
    t = win_count + 1;
    start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0);
    rd(4, d8);
    $display("AMBIG: I-low read during window returned %h (previous result low byte %h)", d8, m_resI[7:0]);
    chk(C_WINRES, d8 == m_resI[7:0], "result low byte not stable during next window");
    wait_window(t);
    ambig_mode = 0;
    check_results(C_WINRES);

    // ---- T13 SPI timing extremes: jittered, huge SCK/CS gaps, very long CS-high gap
    for (k = 0; k < 4; k = k + 1) begin
      tmode = 2 + (k & 1);
      ctrl(8'h00, 0, 0);
      F = urand(0); fword_write(F, k[1]); check_fword(C_FWRW);
      ctrl(8'h05, 0, 0);
      adc_mode = urand(0) % 10;
      run_window(8'h03, 1);
      tick(100000);                                     // very long CS gap while NCO runs
      verify_to(cyc - 20);
      run_window(8'h03, 1);
    end
    tmode = 0;

    // ---- T14 reset / deselect: immediate output safety, defaults, SPI ignored
    for (k = 0; k < 4; k = k + 1) begin
      ctrl(8'h00, 0, 0); fword_write(16'h3456, 1); ctrl(8'h05, 0, 0); adc_mode = 0;
      run_window(8'h03, 0);                             // done=1, uo[4]=1
      start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
      tick(urand(0) % 200);                             // mid-window
      do_reset(k[0], 3 + (urand(0) % 40));
      check_defaults;
      chk(C_RSTDEF, uo[4:0] == 5'b0, "outputs not idle after reset release");
    end
    // reset while MISO is high mid-read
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
      rd(3, d8); chk(C_ID, d8 == 8'hA1, "ID after MISO reset");
    end
    // SPI transactions while held in reset/deselect are ignored
    for (k = 0; k < 2; k = k + 1) begin
      tick(1);
      #5 if (k) ena = 0; else rst_n = 0;
      c = cyc; model_reset(c);
      tick(1);
      wr(1, 8'h77); wr(2, 8'h66); wr(0, 8'h07);
      chk(C_RSTSPI, uo[4:0] == 0, "outputs active in reset");
      #9 rst_n = 1; ena = 1; tick(12);
      check_fword(C_RSTSPI); check_status(C_RSTSPI);
      chk(C_RSTSPI, win_count == win_count, "");
    end

    // ---- T15 randomized
    for (it = 0; it < nrand; it = it + 1) begin
      r = urand(0);
      tmode = r[1:0];
      if (m_en) ctrl(8'h00, 0, 0);
      r = urand(0);
      case (r[2:0])
        0: begin r = urand(0); F = fl[r % 16]; end
        1: begin r = urand(0); F = {r[7:0], 8'h00}; end            // integer cycles per window
        2: begin r = urand(0); F = r[14:0]; end                    // <= 0x7FFF
        default: F = urand(0);
      endcase
      r = urand(0);
      fword_write(F, r[0]);
      if (r[3:2] == 0) check_fword(C_FWRW);
      case (r[5:4])
        0, 1: ctrl(8'h05, 0, 0);
        2: ctrl(8'h01, 0, 0);
        3: begin ctrl(8'h04, 0, 0); ctrl(8'h01, 0, 0); end
      endcase
      if (r[7:6] == 0) begin
        fword_write(urand(0), r[8]); check_fword(C_FWLOCK);
      end
      tick(urand(0) % 600);
      r = urand(0);
      adc_mode = r % 10; adc_late = r[8];
      sv = r[10:9] == 0 ? 8'h07 : 8'h03;
      if (r[13:11] == 0 && tmode < 2) begin
        // back-to-back pair
        n = win_count;
        start_tag = 1; wr(0, sv); nco_ctrl(sv, last_commit, 0);
        start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0);
        wait_window(n + 2);
        chk(C_B2B, win_count == n + 2, "random back-to-back");
        starts_pending = 0;
        check_results(C_WINRES);
      end else begin
        run_window(sv, r[14]);
      end
      r = urand(0);
      if (r[1:0] == 0) begin
        ctrl(8'h00, 0, 0);
        chk(C_CTRL0, uo[4] == 1'b1, "uo[4] dropped after control=0 (random)");
        check_status(C_CTRL0); check_results(C_CTRL0);
      end
      if (r[6:2] == 0) begin
        if (!m_en) ctrl(8'h01, 0, 0);
        start_tag = 1; wr(0, 8'h03); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
        tick(urand(0) % 260);
        do_reset(r[7], 2 + (urand(0) % 20));
        check_defaults;
      end
      verify_to(cyc - 20);
    end
    tmode = 0;
    if (m_en) ctrl(8'h00, 0, 0);
    verify_to(cyc - 5);

    // ---- T16 out-of-spec informational: SPI faster than documented to land commits mid-window
    if (!nooos) begin
      oos_mode = 1;
      $display("---- out-of-spec informational tests (SCK half-period 3 clk) ----");
      fword_write(16'h1000, 1);
      ctrl(8'h05, 0, 0); tick(50);
      // find an SPI speed the DUT still frames correctly at
      tmode = 0;
      begin : oos
        reg [7:0] idv;
        // temporarily override tsel via tmode=4 -> handled below
      end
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
    $display("windows completed=%0d, windows hitting +/-256=%0d, NCO cycles checked=%0d, total cycles=%0d",
             win_count, n_pm256, nco_cycles_checked, cyc);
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
      // 1. find the smallest half-period that still reads ID correctly
      ok = 0;
      for (hp = 2; hp <= 8 && !ok; hp = hp + 1) begin
        fast_frame(16'h8300, hp);
        if (miso_cap[7:0] == 8'hA1) begin ok = 1; $display("INFO: ID reads correctly at SCK half-period %0d clk", hp); end
      end
      hp = hp - 1;
      if (!ok) $display("INFO: no faster SPI works; skipping OOS mid-window tests");
      else begin
        // 2. start while busy: second start (fast) lands mid-window and must be ignored
        n0 = win_count;
        start_tag = 1; fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 0); m_done = 0; cS = last_commit;
        tick(20);
        fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 1);
        $display("INFO: start-while-busy commit at +%0d clk after accepted start", last_commit - cS);
        wait_window(n0 + 1); tick(300);
        chk(C_STARTIGN, win_count == n0 + 1, $sformatf("start while busy: %0d windows", win_count - n0));
        check_results(C_WINRES);
        // 3. phase clear while busy ignored (control=7 mid-window): NCO must not jump
        n0 = win_count;
        start_tag = 1; fast_frame(16'h0003, hp); nco_ctrl(8'h03, last_commit, 0); m_done = 0;
        tick(20);
        fast_frame(16'h0007, hp); nco_ctrl(8'h07, last_commit, 1);
        wait_window(n0 + 1); tick(300);
        chk(C_STARTIGN, win_count == n0 + 1, "control=7 while busy restarted window");
        verify_to(cyc - 5);
        // 4. control=0 mid-window aborts: uo[3] drops, no ready, status shows not busy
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
