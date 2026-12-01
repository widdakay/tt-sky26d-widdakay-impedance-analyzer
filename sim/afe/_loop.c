/* Exact discrete-time board simulation with the 1-bit modulator in the loop (see engine.py).
 *
 * Step k (from decision instant k-1 to decision instant k):
 *   x <- Phi x + F[k] + ge*early + gl*late + gj*(early-late)*jit[k]
 *       late  = d[k-1-nd] (DAC level set by decision k-1-nd), early = d[k-2-nd]
 *   rows  y = Cy x + YD[k] + dy*late          (min/max kept per row)
 *   comparator node v = cv.x + vd[k] + dv*late + vn[k]
 *   decision q[k] = (pol*(v - thr -+ hyst/2) + cmpn[k] > 0); d[k] = q[k]*lvl[k] - vhalf
 * Indices below k0 in d[] that are negative use dbar (the DAC level before the record).
 * Called per chunk [k0, k1); F and YD are given for the chunk only. Limits are tracked from
 * step kcheck on (the record's first measurement window), not during start-up.
 */
#include <stdint.h>

void board_loop(int k0, int k1, int n, int ny,
                const double *Phi, double *x, const double *F,
                const double *ge, const double *gl, const double *gj,
                const double *Cy, const double *YD, const double *dy,
                const double *cv, const double *vd, double dv, const double *vn,
                const double *lvl, const double *cmpn, const double *jit,
                double thr, double hyst, double vhalf, int nd, int pol, double dbar,
                int loop, int kcheck, int8_t *q, double *d, double *ymin, double *ymax, double *vout)
{
    double xn[1024];
    if (n > 1024) return;
    for (int k = k0; k < k1; k++) {
        int kc = k - k0;
        double late = 0.0, early = 0.0;
        if (loop) {
            late = (k - 1 - nd >= 0) ? d[k - 1 - nd] : dbar;
            early = (k - 2 - nd >= 0) ? d[k - 2 - nd] : dbar;
        }
        double dj = (early - late) * jit[k];
        const double *f = F + (long)kc * n;
        for (int i = 0; i < n; i++) {
            const double *pr = Phi + (long)i * n;
            double s = f[i];
            for (int j = 0; j < n; j++) s += pr[j] * x[j];
            if (loop) s += ge[i] * early + gl[i] * late + gj[i] * dj;
            xn[i] = s;
        }
        for (int i = 0; i < n; i++) x[i] = xn[i];
        const double *yd = YD + (long)kc * ny;
        for (int r = 0; r < ny && k >= kcheck; r++) {
            const double *cr = Cy + (long)r * n;
            double s = yd[r] + dy[r] * late;
            for (int j = 0; j < n; j++) s += cr[j] * x[j];
            if (s < ymin[r]) ymin[r] = s;
            if (s > ymax[r]) ymax[r] = s;
        }
        double v = vd[kc] + dv * late + vn[k];
        for (int j = 0; j < n; j++) v += cv[j] * x[j];
        vout[k] = v;
        int qprev = (k > 0) ? q[k - 1] : (dbar > 0);
        double th = thr + (qprev ? -0.5 * hyst : 0.5 * hyst);
        int qk = (pol * (v - th) + cmpn[k]) > 0.0;
        q[k] = (int8_t)qk;
        d[k] = qk * lvl[k] - vhalf;
    }
}
