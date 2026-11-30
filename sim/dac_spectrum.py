"""Spectrum of the CFG.dac_en=1 bit stream (bit-exact model) vs FWORD: docs/validation.md."""
import numpy as np
from sim.afe import chip as C
rows=[]
Fs = sorted(set([1,2,3,5,7,16,31,64,100,128,200,255,256,257,300,383,512,640,700,800,900,1000,1023,1024]))
for F in Fs:
    P = 65536//np.gcd(F,65536)          # clk per NCO period (whole number of cycles)
    cyc = F*P//65536
    reps = max(1, 2**17//P)
    n = P*reps
    ph,en = C.nco(n+P, F, [0], 0)
    b = C.excitation(ph,en,1)[P:].astype(float)   # skip first period
    m = np.arange(n)+P
    X = np.fft.rfft(b-b.mean())/n*2
    k1 = cyc*reps
    a1 = abs(X[k1])
    def h(k): 
        i = k*k1
        return 20*np.log10(abs(X[i])/a1) if i < len(X) else np.nan
    # worst spur below 10*f, excluding fundamental
    lim = min(len(X), 10*k1)
    sp = np.abs(X[1:lim]); sp[k1-1]=0
    worst = 20*np.log10(sp.max()/a1)
    rows.append((F, 65536/F, a1, h(2),h(3),h(5),h(7), worst))
print(" FWORD   clk/cyc   A1     H2     H3     H5     H7   worst<10f")
for r in rows: print(f"{r[0]:6d} {r[1]:8.1f} {r[2]:.3f} {r[3]:6.1f} {r[4]:6.1f} {r[5]:6.1f} {r[6]:6.1f} {r[7]:6.1f}")
