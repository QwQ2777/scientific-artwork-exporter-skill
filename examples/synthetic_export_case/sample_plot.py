"""Minimal synthetic scientific plotting script exposing make_figure() for S06 testing.

Intentionally exercises common publication export pitfalls:
  - hairline strokes (0.25 pt) that must be lifted to min_linewidth_pt
  - semi-transparent shaded band (alpha=0.28) requiring vector-safe flattening for EPS/opaque PDF
  - scientific Unicode symbols (μM, ± SD, °C)
  - wide axis labels / suptitle that risk edge clipping at compact single-column width (85 mm)
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    rng = np.random.default_rng(42)
    x = np.linspace(0.0, 10.0, 80)
    y1 = 1.0 - np.exp(-0.45 * x) + 0.03 * rng.normal(size=x.size)
    y1_smooth = 1.0 - np.exp(-0.45 * x)
    sd1 = 0.06 + 0.02 * np.sin(0.5 * x)

    y2 = 0.78 * (1.0 - np.exp(-0.28 * x)) + 0.03 * rng.normal(size=x.size)
    y2_smooth = 0.78 * (1.0 - np.exp(-0.28 * x))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.0, 2.8))

    # Intentionally hairline linewidth (0.25 pt) and semi-transparent fill (alpha=0.28)
    ax1.fill_between(x, y1_smooth - sd1, y1_smooth + sd1, color="#0072B2", alpha=0.28, label="±1 SD band")
    ax1.plot(x, y1_smooth, color="#0072B2", linewidth=0.25, label="Wild-type (37 °C)")
    ax1.plot(x, y2_smooth, color="#D55E00", linewidth=0.30, linestyle="--", label="Mutant (37 °C)")
    ax1.set_xlabel("Concentration (μM)", fontsize=8.5)
    ax1.set_ylabel("Normalized Response (a.u.)", fontsize=8.5)
    ax1.set_title("A. Dose-Response", fontsize=9.0, fontweight="bold", loc="left")
    ax1.tick_params(labelsize=7.5, width=0.25)
    ax1.legend(frameon=True, fontsize=6.5, loc="lower right")
    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)
    for sp in ("bottom", "left"):
        ax1.spines[sp].set_linewidth(0.30)

    # Panel B: bar summary with error bars
    cats = ["Control", "10 μM", "50 μM"]
    means = [0.22, 0.58, 0.89]
    errs = [0.04, 0.06, 0.05]
    bars = ax2.bar(cats, means, yerr=errs, capsize=3, color=["#94A3B8", "#009E73", "#0072B2"], edgecolor="#1E293B", linewidth=0.3, alpha=0.85)
    ax2.set_ylabel("Relative Activity (± SD)", fontsize=8.5)
    ax2.set_title("B. Endpoint Assay", fontsize=9.0, fontweight="bold", loc="left")
    ax2.set_ylim(0, 1.15)
    ax2.tick_params(labelsize=7.5, width=0.25)
    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)
    for sp in ("bottom", "left"):
        ax2.spines[sp].set_linewidth(0.30)

    fig.suptitle("Synthetic Pharmacological Kinetics (ΔT = 37 °C)", fontsize=9.5, fontweight="bold", y=0.99)
    return fig
