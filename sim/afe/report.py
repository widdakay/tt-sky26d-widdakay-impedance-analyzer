"""Plots (PNG) and a single self-contained HTML report."""
from __future__ import annotations

import base64
import html
import io
import json
import math
import os
from typing import Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

INK, MUTED, GRID = "#1f2328", "#59636e", "#d8dee4"
C1, C2, C3, C4 = "#0969da", "#cf222e", "#1a7f37", "#8250df"
plt.rcParams.update({"font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False,
                     "axes.spines.right": False, "figure.dpi": 110})


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def _ok(r):
    return "error" not in r


def fig_sweep(res: List[dict], title: str) -> str:
    r = [x for x in res if _ok(x)]
    f = np.array([x["f"] for x in r])
    Z = np.array([complex(*x["Z"]) for x in r])
    Zt = np.array([complex(*x["Zt"]) for x in r])
    fig, ax = plt.subplots(2, 2, figsize=(9, 5.2))
    ax[0, 0].loglog(f, abs(Zt), color=MUTED, lw=1.5, label="truth")
    ax[0, 0].loglog(f, abs(Z), "o", color=C1, ms=4, label="measured")
    ax[0, 0].set_ylabel("|Z| [ohm]")
    ax[0, 0].legend(frameon=False)
    ax[1, 0].semilogx(f, np.degrees(np.angle(Zt)), color=MUTED, lw=1.5)
    ax[1, 0].semilogx(f, np.degrees(np.angle(Z)), "o", color=C1, ms=4)
    ax[1, 0].set_ylabel("phase [deg]")
    ax[1, 0].set_xlabel("f [Hz]")
    em = np.array([x["err_mag"] for x in r])
    ep = np.array([x["err_ph"] for x in r])
    un = np.array([x["rel_unc"] * 100 for x in r])
    bad = np.array([bool(x["fails"]) for x in r])
    ax[0, 1].axhline(0, color=MUTED, lw=0.8)
    ax[0, 1].errorbar(f, em, yerr=2 * np.nan_to_num(un), fmt="o", ms=4, color=C1, ecolor=GRID, capsize=0)
    if bad.any():
        ax[0, 1].plot(f[bad], em[bad], "x", color=C2, ms=8, label="headroom/slew limit hit")
        ax[0, 1].legend(frameon=False)
    ax[0, 1].set_xscale("log")
    ax[0, 1].set_ylabel("|Z| error [%] (bars: 2 sigma)")
    ax[1, 1].axhline(0, color=MUTED, lw=0.8)
    ax[1, 1].semilogx(f, ep, "o", color=C3, ms=4)
    ax[1, 1].set_ylabel("phase error [deg]")
    ax[1, 1].set_xlabel("f [Hz]")
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return _png(fig)


def fig_map(res: List[dict], title: str) -> str:
    zs = sorted({x["zcell"] for x in res})
    fs = sorted({x["fcell"] for x in res})
    M = np.full((len(zs), len(fs)), np.nan)
    P = np.full((len(zs), len(fs)), np.nan)
    T = np.full((len(zs), len(fs)), np.nan)
    B = np.zeros((len(zs), len(fs)), bool)
    for x in res:
        i, j = zs.index(x["zcell"]), fs.index(x["fcell"])
        if _ok(x):
            M[i, j] = abs(x["err_mag"])
            P[i, j] = abs(x["err_ph"])
            T[i, j] = x["time_s"]
            B[i, j] = bool(x["fails"])
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.6))
    from matplotlib.colors import BoundaryNorm, ListedColormap
    cmap = ListedColormap(["#1a7f37", "#8fd19e", "#f5d76e", "#f0883e", "#cf222e"])
    for a, D, lab, bounds in ((ax[0], M, "|Z| error [%]", [0, 0.3, 1, 3, 10, 1e9]),
                              (ax[1], P, "phase error [deg]", [0, 0.2, 0.6, 2, 6, 1e9])):
        im = a.imshow(D, origin="lower", aspect="auto", cmap=cmap, norm=BoundaryNorm(bounds, 5))
        for i in range(len(zs)):
            for j in range(len(fs)):
                if np.isfinite(D[i, j]):
                    t = f"{D[i, j]:.2g}" + ("*" if B[i, j] else "")
                    a.text(j, i, t, ha="center", va="center", fontsize=7, color="#1f2328")
                else:
                    a.text(j, i, "err", ha="center", va="center", fontsize=7, color="#cf222e")
        a.set_xticks(range(len(fs)), [_si(f) for f in fs], rotation=45)
        a.set_yticks(range(len(zs)), [_si(z) for z in zs])
        a.set_xlabel("f [Hz]")
        a.set_ylabel("|Z| [ohm]")
        a.set_title(lab, fontsize=9)
        a.grid(False)
        cb = fig.colorbar(im, ax=a, ticks=bounds[:-1])
        cb.ax.tick_params(labelsize=7)
    fig.suptitle(title + "   (* = an op-amp headroom/slew/current limit was hit)", fontsize=10)
    fig.tight_layout()
    return _png(fig)


def fig_lines(series: Dict[str, List[dict]], x: str, ys: List[str], ylabels: List[str], title: str,
              logx=True, logy=False) -> str:
    fig, ax = plt.subplots(1, len(ys), figsize=(4.6 * len(ys), 3.2))
    ax = np.atleast_1d(ax)
    cols = [C1, C2, C3, C4, "#bf8700", MUTED]
    for a, y, yl in zip(ax, ys, ylabels):
        for (name, rr), c in zip(series.items(), cols):
            rr = [r for r in rr if _ok(r)]
            a.plot([r[x] for r in rr], [r[y] for r in rr], "o-", color=c, ms=3.5, lw=1.2, label=name)
        if logx:
            a.set_xscale("log")
        if logy:
            a.set_yscale("log")
        a.set_ylabel(yl)
        a.set_xlabel(x)
    ax[0].legend(frameon=False, fontsize=8)
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return _png(fig)


def fig_hist(res: List[dict], title: str) -> str:
    r = [x for x in res if _ok(x)]
    fig, ax = plt.subplots(1, 2, figsize=(8, 3))
    ax[0].hist([x["err_mag"] for x in r], bins=12, color=C1)
    ax[0].set_xlabel("|Z| error [%]")
    ax[1].hist([x["err_ph"] for x in r], bins=12, color=C3)
    ax[1].set_xlabel("phase error [deg]")
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return _png(fig)


def fig_psd(nb: dict, title: str) -> str:
    fig, ax = plt.subplots(figsize=(6, 3))
    ax.loglog(nb["fg"], np.sqrt(np.maximum(nb["S"], 1e-40)), color=C1)
    ax.set_xlabel("f [Hz] (aliased into 0..fs/2)")
    ax.set_ylabel("V/rtHz at comparator")
    ax.set_title(title, fontsize=9)
    fig.tight_layout()
    return _png(fig)


def _si(v):
    for e, s in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(v) >= e:
            return f"{v / e:.3g}{s}"
    return f"{v:.3g}"


def table(rows: List[dict], cols: List[str], fmt: Dict[str, str] = None) -> str:
    fmt = fmt or {}
    h = "<table><thead><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in cols) + "</tr></thead><tbody>"
    for r in rows:
        h += "<tr>"
        for c in cols:
            v = r.get(c, "")
            if isinstance(v, float) and c in fmt:
                v = format(v, fmt[c])
            elif isinstance(v, float):
                v = f"{v:.4g}"
            elif isinstance(v, (list, tuple)):
                v = ", ".join(map(str, v))
            h += f"<td>{html.escape(str(v))}</td>"
        h += "</tr>"
    return h + "</tbody></table>"


CSS = """
:root{--ink:#1f2328;--muted:#59636e;--line:#d8dee4;--bg:#ffffff;--soft:#f6f8fa;--accent:#0969da}
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;color:var(--ink);
background:var(--bg);margin:0;padding:24px 16px;max-width:1100px;margin:auto}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
p,li{color:var(--ink)} .muted{color:var(--muted)} img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;font-size:12px;margin:8px 0;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:3px 7px;text-align:right;white-space:nowrap} th{background:var(--soft)}
code{background:var(--soft);padding:1px 4px;border-radius:4px}
.verdict{border-left:4px solid var(--accent);background:var(--soft);padding:8px 12px;border-radius:4px}
"""


def page(title: str, sections: List[tuple], subtitle: str = "") -> str:
    body = f"<h1>{html.escape(title)}</h1><p class='muted'>{html.escape(subtitle)}</p>"
    for h2, content in sections:
        body += f"<h2>{html.escape(h2)}</h2>{content}"
    return (f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title>"
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def img(b64: str) -> str:
    return f"<img src='data:image/png;base64,{b64}'>"


def save(path: str, text: str):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


def dump(path: str, obj):
    def conv(o):
        if isinstance(o, (np.floating, np.integer)):
            return o.item()
        if isinstance(o, complex):
            return [o.real, o.imag]
        if isinstance(o, np.ndarray):
            return o.tolist()
        return str(o)
    save(path, json.dumps(obj, indent=1, default=conv))
