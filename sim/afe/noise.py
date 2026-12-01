"""Noise: PSD of every registered source at an observed row, with aliasing, and Gaussian
sequence synthesis with a given PSD.

The comparator samples its input instantaneously at fs, so noise above fs/2 folds:
    S_alias(f) = sum_{n=-K..K} S(|f + n fs|),  0 <= f <= fs/2
Sequences are synthesised by shaping white noise in the frequency domain (exact second-order
statistics for a stationary Gaussian process over the record).
"""
from __future__ import annotations

import numpy as np


def modal_psd(modal, cx_row, du_row, noise_meta: dict, f: np.ndarray) -> np.ndarray:
    """One-sided PSD [V^2/Hz] at the output row (cx_row @ x + du_row @ u) from all noise inputs."""
    ss = modal.ss
    names = [k for k in noise_meta if k in ss.inputs]
    if not names:
        return np.zeros_like(f)
    cols = np.array([ss.inputs[k] for k in names])
    c = cx_row @ modal.V                                   # (n,)
    bt = modal.bt[:, cols]                                 # (n, mn)
    d = du_row[cols]
    S = np.zeros_like(f, dtype=float)
    lam = modal.lam_c
    step = 4096
    psds = None
    for i0 in range(0, len(f), step):
        fi = f[i0:i0 + step]
        R = c[None, :] / (2j * np.pi * fi[:, None] - lam[None, :])
        H = R @ bt + d[None, :]                            # (nf, mn)
        P = np.stack([np.asarray(noise_meta[k](fi), float) for k in names], axis=1)
        S[i0:i0 + step] = (np.abs(H) ** 2 * P).sum(axis=1)
    return S


def aliased(psd_fun, fs: float, f_lo: float, K: int = 10, npts: int = 2500):
    """Return (f_grid, S_alias) on [f_lo, fs/2]."""
    fg = np.unique(np.concatenate([np.logspace(np.log10(f_lo), np.log10(fs / 2), npts),
                                   np.linspace(fs / 2 / npts, fs / 2, npts)]))
    allf = np.abs(fg[None, :] + fs * np.arange(-K, K + 1)[:, None]).ravel()
    allf = np.maximum(allf, f_lo)
    S = psd_fun(allf).reshape(2 * K + 1, -1).sum(axis=0)
    return fg, S


def synth(N: int, fs: float, fg: np.ndarray, Sg: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Gaussian sequence (length N, rate fs) with one-sided PSD interpolated from (fg, Sg)."""
    if N == 0 or not np.any(Sg > 0):
        return np.zeros(N)
    fb = np.fft.rfftfreq(N, 1 / fs)
    Sp = np.maximum(Sg, 1e-300)
    Sb = np.exp(np.interp(np.log(np.maximum(fb, fg[0])), np.log(fg), np.log(Sp)))
    Sb[0] = 0.0
    X = np.fft.rfft(rng.standard_normal(N))
    return np.fft.irfft(X * np.sqrt(Sb * fs / 2), n=N)


def rms(fg, Sg, f1, f2):
    m = (fg >= f1) & (fg <= f2)
    return float(np.sqrt(np.trapezoid(Sg[m], fg[m]))) if m.sum() > 1 else 0.0
