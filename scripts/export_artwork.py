#!/usr/bin/env python3
"""Standardized scientific artwork exporter and real on-disk preflight engine (S06).

Mandated CLI usage:
    python3 export_artwork.py <requirements.json> <plot_script.py> <output_dir>

Optional flags:
    --strict            Exit with code 1 if preflight.json all_pass is False.
    --write-preview-dir Optional scratch directory (outside output_dir) for PNG inspection copies.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any

MM_PER_INCH = 25.4
PT_PER_INCH = 72.0
MM_PER_PT = MM_PER_INCH / PT_PER_INCH

TIFF_COMPRESSION_MAP = {
    "lzw": ("tiff_lzw", "lzw"),
    "tiff_lzw": ("tiff_lzw", "lzw"),
    "deflate": ("tiff_adobe_deflate", "deflate"),
    "zip": ("tiff_adobe_deflate", "deflate"),
    "adobe_deflate": ("tiff_adobe_deflate", "deflate"),
    "tiff_adobe_deflate": ("tiff_adobe_deflate", "deflate"),
    "packbits": ("packbits", "packbits"),
    "none": ("raw", "none"),
    "raw": ("raw", "none"),
    "uncompressed": ("raw", "none"),
}

TIFF_TAG_259_NAME = {
    1: "none",
    5: "lzw",
    8: "deflate",
    32946: "deflate",
    32773: "packbits",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _first_present(d: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def normalize_requirements(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize diverse journal/case technical specification JSON schemas into one canonical dict."""
    # Flatten common nested sub-dicts gently (without mutating raw)
    flat: dict[str, Any] = dict(raw)
    for subk in ("output", "export", "dimensions", "size", "physical_size", "typography", "color", "font", "raster", "vector", "limits"):
        sub = raw.get(subk)
        if isinstance(sub, dict):
            for k, v in sub.items():
                flat.setdefault(k, v)

    file_name = str(_first_present(flat, ("file_name", "filename", "output_file", "output_filename", "target_file"), "artwork_export.pdf"))
    ext = Path(file_name).suffix.lower().lstrip(".")
    fmt_raw = _first_present(flat, ("format", "file_format", "target_format"), ext)
    fmt = str(fmt_raw or ext or "pdf").strip().upper()
    if fmt == "TIF":
        fmt = "TIFF"
    if fmt not in ("TIFF", "PDF", "EPS"):
        if ext in ("tif", "tiff"):
            fmt = "TIFF"
        elif ext == "eps":
            fmt = "EPS"
        else:
            fmt = "PDF"

    # Physical size in mm
    w_mm = _first_present(flat, ("width_mm", "target_width_mm", "physical_width_mm"))
    h_mm = _first_present(flat, ("height_mm", "target_height_mm", "physical_height_mm"))

    if w_mm is None and isinstance(flat.get("size_mm"), (list, tuple)) and len(flat["size_mm"]) == 2:
        w_mm, h_mm = flat["size_mm"][0], flat["size_mm"][1]
    if w_mm is None and isinstance(flat.get("physical_size_mm"), dict):
        w_mm = _first_present(flat["physical_size_mm"], ("width", "width_mm", "w"))
        h_mm = _first_present(flat["physical_size_mm"], ("height", "height_mm", "h"))
    if w_mm is None and isinstance(flat.get("physical_size_mm"), (list, tuple)) and len(flat["physical_size_mm"]) == 2:
        w_mm, h_mm = flat["physical_size_mm"][0], flat["physical_size_mm"][1]

    if w_mm is None:
        w_cm = _first_present(flat, ("width_cm", "target_width_cm"))
        h_cm = _first_present(flat, ("height_cm", "target_height_cm"))
        if w_cm is not None:
            w_mm = float(w_cm) * 10.0
        if h_cm is not None:
            h_mm = float(h_cm) * 10.0

    if w_mm is None:
        w_in = _first_present(flat, ("width_in", "width_inches", "target_width_in"))
        h_in = _first_present(flat, ("height_in", "height_inches", "target_height_in"))
        if w_in is None and isinstance(flat.get("figsize_in"), (list, tuple)) and len(flat["figsize_in"]) == 2:
            w_in, h_in = flat["figsize_in"][0], flat["figsize_in"][1]
        if w_in is not None:
            w_mm = float(w_in) * MM_PER_INCH
        if h_in is not None:
            h_mm = float(h_in) * MM_PER_INCH

    if w_mm is None and "width" in flat:
        unit = str(flat.get("unit", flat.get("size_unit", "mm"))).lower()
        factor = MM_PER_INCH if unit in ("in", "inch", "inches") else (10.0 if unit == "cm" else 1.0)
        w_mm = float(flat["width"]) * factor
        if "height" in flat and flat["height"] is not None:
            h_mm = float(flat["height"]) * factor

    w_mm_f = float(w_mm) if w_mm is not None else None
    h_mm_f = float(h_mm) if h_mm is not None else None
    size_tol_mm = float(_first_present(flat, ("size_tolerance_mm", "dimension_tolerance_mm", "tolerance_mm"), 0.5))

    dpi_val = _first_present(flat, ("dpi", "resolution_dpi", "target_dpi", "min_dpi", "resolution"))
    dpi = int(round(float(dpi_val))) if dpi_val is not None else (300 if fmt == "TIFF" else 300)

    cm_raw = _first_present(flat, ("color_mode", "color_space", "colorspace", "colour_mode"))
    color_mode = None
    if cm_raw is not None:
        c = str(cm_raw).strip().upper()
        if c in ("GRAY", "GREY", "GRAYSCALE", "GREYSCALE", "L"):
            color_mode = "L"
        elif c in ("RGB", "SRGB"):
            color_mode = "RGB"
        elif c in ("CMYK", "DEVICECMYK"):
            color_mode = "CMYK"
        elif c == "RGBA":
            color_mode = "RGBA"
        else:
            color_mode = c
    elif fmt == "TIFF":
        color_mode = "RGB"

    comp_raw = _first_present(flat, ("compression", "tiff_compression"))
    comp_canon = None
    pil_comp = "tiff_lzw"
    if comp_raw is not None:
        ck = str(comp_raw).strip().lower()
        pil_comp, comp_canon = TIFF_COMPRESSION_MAP.get(ck, ("tiff_lzw", ck))
    elif fmt == "TIFF":
        pil_comp, comp_canon = ("tiff_lzw", "lzw")

    allow_trans = _first_present(flat, ("allow_transparency", "transparency_allowed", "transparent", "transparent_background"))
    flatten_trans = _first_present(flat, ("flatten_transparency", "no_transparency", "opaque"))
    if flatten_trans is True:
        allow_transparency = False
    elif allow_trans is not None:
        allow_transparency = bool(allow_trans)
    else:
        allow_transparency = False if fmt in ("EPS", "TIFF") else True
    if fmt == "EPS":
        # PostScript EPS does not natively support alpha transparency
        allow_transparency = False

    bg_color = str(_first_present(flat, ("background_color", "facecolor", "canvas_bg"), "#FFFFFF"))

    embed_fonts_raw = _first_present(flat, ("embed_fonts", "font_embedding", "require_embedded_fonts"))
    embed_fonts = bool(embed_fonts_raw) if embed_fonts_raw is not None else (fmt in ("PDF", "EPS"))

    ft_raw = _first_present(flat, ("font_type", "pdf_fonttype", "ps_fonttype", "fonttype"))
    font_type = 42
    if ft_raw is not None:
        sft = str(ft_raw).lower()
        font_type = 3 if ("3" in sft and "42" not in sft) else 42

    font_family = _first_present(flat, ("font_family", "font", "preferred_font"))

    preserve_vec_raw = _first_present(flat, ("preserve_vector", "vector_required", "require_vector", "keep_vector"))
    preserve_vector = bool(preserve_vec_raw) if preserve_vec_raw is not None else (fmt in ("PDF", "EPS"))

    min_lw_raw = _first_present(flat, ("min_linewidth_pt", "min_line_width_pt", "min_stroke_pt", "min_linewidth"))
    min_lw_pt = float(min_lw_raw) if min_lw_raw is not None else None

    max_mb_raw = _first_present(flat, ("max_file_size_mb", "max_size_mb", "file_size_limit_mb"))
    max_bytes_raw = _first_present(flat, ("max_file_size_bytes", "max_size_bytes"))
    max_mb = float(max_mb_raw) if max_mb_raw is not None else (float(max_bytes_raw) / (1024 * 1024) if max_bytes_raw is not None else None)

    return {
        "file_name": file_name,
        "format": fmt,
        "width_mm": w_mm_f,
        "height_mm": h_mm_f,
        "size_tolerance_mm": size_tol_mm,
        "dpi": dpi,
        "dpi_required": dpi_val is not None or fmt == "TIFF",
        "color_mode": color_mode,
        "compression": comp_canon,
        "pil_compression": pil_comp,
        "allow_transparency": allow_transparency,
        "background_color": bg_color,
        "embed_fonts": embed_fonts,
        "font_type": font_type,
        "font_family": font_family,
        "preserve_vector": preserve_vector,
        "min_linewidth_pt": min_lw_pt,
        "max_file_size_mb": max_mb,
        "raw": raw,
    }


def configure_matplotlib_for_export(req: dict[str, Any]) -> None:
    import matplotlib  # type: ignore
    from matplotlib import font_manager  # type: ignore

    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = int(req["font_type"])
    matplotlib.rcParams["ps.fonttype"] = int(req["font_type"])
    matplotlib.rcParams["svg.fonttype"] = "none"
    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["mathtext.fontset"] = "dejavusans"

    installed = {f.name for f in font_manager.fontManager.ttflist}
    preferred: list[str] = []
    if req.get("font_family"):
        for part in str(req["font_family"]).split(","):
            p = part.strip().strip("'\"")
            if p and p in installed:
                preferred.append(p)
    for fb in ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans", "Noto Sans CJK SC", "WenQuanYi Micro Hei", "Microsoft YaHei", "SimHei"):
        if fb in installed and fb not in preferred:
            preferred.append(fb)
    if "DejaVu Sans" not in preferred:
        preferred.append("DejaVu Sans")
    matplotlib.rcParams["font.sans-serif"] = preferred


def load_figure_from_script(script_path: Path) -> Any:
    from matplotlib.figure import Figure  # type: ignore

    script_abs = script_path.resolve()
    parent_str = str(script_abs.parent)
    added_path = False
    if parent_str not in sys.path:
        sys.path.insert(0, parent_str)
        added_path = True
    try:
        spec = importlib.util.spec_from_file_location("user_plot_script_mod", str(script_abs))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to import plot script: {script_abs}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not hasattr(mod, "make_figure") or not callable(mod.make_figure):
            raise AttributeError(f"Plot script {script_abs.name} does not expose a callable make_figure()")
        result = mod.make_figure()
        if isinstance(result, Figure):
            return result
        if isinstance(result, (tuple, list)):
            for item in result:
                if isinstance(item, Figure):
                    return item
        raise TypeError(f"make_figure() returned {type(result).__name__}, expected matplotlib.figure.Figure")
    finally:
        if added_path and parent_str in sys.path:
            sys.path.remove(parent_str)


def enforce_min_linewidth(fig: Any, min_lw_pt: float) -> dict[str, Any]:
    from matplotlib.collections import Collection  # type: ignore
    from matplotlib.lines import Line2D  # type: ignore
    from matplotlib.patches import Patch  # type: ignore
    import numpy as np  # type: ignore

    before_lws: list[float] = []
    after_lws: list[float] = []
    lifted = 0

    def lift_scalar(lw: Any) -> float | None:
        nonlocal lifted
        if lw is None:
            return None
        v = float(lw)
        if v <= 0.0:
            return v
        before_lws.append(v)
        if v < min_lw_pt:
            lifted += 1
            after_lws.append(min_lw_pt)
            return min_lw_pt
        after_lws.append(v)
        return v

    # Ensure dynamic tick creation during draw/tight_layout also respects min_lw_pt
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            for kw_attr in ("_major_tick_kw", "_minor_tick_kw"):
                kw = getattr(axis, kw_attr, None)
                if isinstance(kw, dict) and "width" in kw and kw["width"] is not None:
                    nv = lift_scalar(kw["width"])
                    if nv is not None:
                        kw["width"] = nv
                elif isinstance(kw, dict) and float(fig.canvas.manager is None and 0.8 or 0.8) < min_lw_pt:
                    kw["width"] = min_lw_pt
            # Also explicitly update tick_params if min_lw_pt exceeds matplotlib default (0.8 pt)
            for which_mode, kw_attr in (("major", "_major_tick_kw"), ("minor", "_minor_tick_kw")):
                kw = getattr(axis, kw_attr, {})
                cur_w = kw.get("width")
                if cur_w is not None and float(cur_w) < min_lw_pt:
                    axis.set_tick_params(which=which_mode, width=min_lw_pt)
                elif cur_w is None and min_lw_pt > 0.6:
                    axis.set_tick_params(which=which_mode, width=min_lw_pt)

    # Walk EVERY artist in the entire Figure hierarchy (lines, spines, ticks, legends, errorbars, bars, collections)
    for artist in fig.findobj():
        if not artist.get_visible():
            continue
        if isinstance(artist, Line2D):
            if artist.get_linestyle() not in ("None", "none", ""):
                nv = lift_scalar(artist.get_linewidth())
                if nv is not None:
                    artist.set_linewidth(nv)
            if artist.get_marker() not in ("None", "none", "", None):
                nv_m = lift_scalar(artist.get_markeredgewidth())
                if nv_m is not None:
                    artist.set_markeredgewidth(nv_m)
        elif isinstance(artist, Patch):
            ec = artist.get_edgecolor()
            has_ec = isinstance(ec, (tuple, list, np.ndarray)) and len(ec) >= 4 and float(ec[3]) > 0
            if has_ec:
                nv = lift_scalar(artist.get_linewidth())
                if nv is not None:
                    artist.set_linewidth(nv)
        elif isinstance(artist, Collection):
            lws = artist.get_linewidths()
            if lws is not None and len(lws) > 0:
                new_lws = []
                changed = False
                for w in lws:
                    wf = float(w)
                    if wf > 0:
                        before_lws.append(wf)
                        if wf < min_lw_pt:
                            new_lws.append(min_lw_pt)
                            after_lws.append(min_lw_pt)
                            lifted += 1
                            changed = True
                        else:
                            new_lws.append(wf)
                            after_lws.append(wf)
                    else:
                        new_lws.append(wf)
                if changed:
                    artist.set_linewidths(new_lws)

    return {
        "lifted_artists": lifted,
        "min_before_pt": round(min(before_lws), 4) if before_lws else None,
        "min_after_pt": round(min(after_lws), 4) if after_lws else None,
    }


def flatten_figure_transparency(fig: Any, bg_hex: str) -> int:
    """Algebraically composite alpha < 1 across EVERY artist (including legend handles/frames,
    fill_between PolyCollections, patches, lines, images) onto opaque bg_hex, keeping pure vectors."""
    from matplotlib.collections import Collection  # type: ignore
    from matplotlib.image import _ImageBase  # type: ignore
    from matplotlib.lines import Line2D  # type: ignore
    from matplotlib.patches import Patch  # type: ignore
    from matplotlib.text import Text  # type: ignore
    import matplotlib.colors as mcolors  # type: ignore
    import numpy as np  # type: ignore

    bg_rgb = np.array(mcolors.to_rgb(bg_hex), dtype=float)
    flattened = 0

    def blend_rgba(rgba: Any, artist_alpha: float | None = None) -> tuple[float, float, float, float]:
        nonlocal flattened
        r, g, b, a = mcolors.to_rgba(rgba)
        eff_a = a if artist_alpha is None else (artist_alpha if a >= 0.999 else a * artist_alpha)
        if eff_a >= 0.999:
            return (r, g, b, 1.0)
        if eff_a <= 0.001:
            return (r, g, b, 0.0)
        flattened += 1
        blended = eff_a * np.array([r, g, b]) + (1.0 - eff_a) * bg_rgb
        return (float(blended[0]), float(blended[1]), float(blended[2]), 1.0)

    fig.patch.set_alpha(1.0)
    fig.patch.set_facecolor(bg_hex)

    for artist in fig.findobj():
        a = artist.get_alpha()
        if isinstance(artist, Patch):
            fc = artist.get_facecolor()
            ec = artist.get_edgecolor()
            need_fc = (a is not None and a < 0.999) or (len(fc) == 4 and 0.001 < float(fc[3]) < 0.999)
            need_ec = (a is not None and a < 0.999) or (len(ec) == 4 and 0.001 < float(ec[3]) < 0.999)
            if a is not None and a < 0.999:
                artist.set_alpha(1.0)
            if need_fc:
                nf = blend_rgba(fc, a)
                artist.set_facecolor(nf if nf[3] > 0 else "none")
            if need_ec:
                ne = blend_rgba(ec, a)
                artist.set_edgecolor(ne if ne[3] > 0 else "none")
        elif isinstance(artist, Line2D):
            c_rgba = mcolors.to_rgba(artist.get_color())
            if (a is not None and a < 0.999) or (0.001 < c_rgba[3] < 0.999):
                nc = blend_rgba(c_rgba, a)
                artist.set_alpha(1.0)
                artist.set_color(nc[:3])
        elif isinstance(artist, Collection):
            fcs = artist.get_facecolors()
            ecs = artist.get_edgecolors()
            if a is not None and a < 0.999:
                artist.set_alpha(1.0)
            if fcs is not None and len(fcs) > 0:
                new_fcs = [blend_rgba(c, a) for c in fcs]
                artist.set_facecolors(new_fcs)
            if ecs is not None and len(ecs) > 0:
                new_ecs = [blend_rgba(c, a) for c in ecs]
                artist.set_edgecolors(new_ecs)
        elif isinstance(artist, _ImageBase):
            if a is not None and a < 0.999:
                artist.set_alpha(1.0)
                flattened += 1
        elif isinstance(artist, Text):
            if a is not None and a < 0.999:
                nc = blend_rgba(artist.get_color(), a)
                artist.set_alpha(1.0)
                artist.set_color(nc[:3])
            bp = artist.get_bbox_patch()
            if bp is not None:
                ba = bp.get_alpha()
                if ba is not None and ba < 0.999:
                    nf = blend_rgba(bp.get_facecolor(), ba)
                    bp.set_alpha(1.0)
                    bp.set_facecolor(nf[:3])

    return flattened


def ensure_exact_size_without_clipping(fig: Any, req: dict[str, Any]) -> dict[str, Any]:
    """Lock exact target physical size and reflow margins inward if any artist overflows [0, 1]."""
    cur_w_in, cur_h_in = fig.get_size_inches()
    target_w_in = (req["width_mm"] / MM_PER_INCH) if req["width_mm"] is not None else float(cur_w_in)
    target_h_in = (req["height_mm"] / MM_PER_INCH) if req["height_mm"] is not None else float(cur_h_in)

    fig.set_size_inches(target_w_in, target_h_in, forward=True)
    fig.set_dpi(req["dpi"])

    def measure_overflow() -> tuple[float, float, float, float]:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        tb = fig.get_tightbbox(renderer)
        if tb is None:
            return (0.0, 0.0, 0.0, 0.0)
        left_over = max(0.0, -tb.x0 / target_w_in)
        right_over = max(0.0, (tb.x1 - target_w_in) / target_w_in)
        bot_over = max(0.0, -tb.y0 / target_h_in)
        top_over = max(0.0, (tb.y1 - target_h_in) / target_h_in)
        return (left_over, right_over, bot_over, top_over)

    ov0 = measure_overflow()
    reflow_actions: list[str] = []

    if max(ov0) > 0.002:
        try:
            fig.tight_layout(pad=0.5)
            reflow_actions.append("tight_layout(pad=0.5)")
        except Exception:
            pass
        ov1 = measure_overflow()
    else:
        ov1 = ov0

    # Iterative affine inset of all axes if legends/suptitles/ticks still overflow
    cur_ov = ov1
    for step in range(4):
        if max(cur_ov) <= 0.002 or not fig.axes:
            break
        lo, ro, bo, to = cur_ov
        pad = 0.015
        dx_l = lo + (pad if lo > 0 else 0.0)
        dx_r = ro + (pad if ro > 0 else 0.0)
        dy_b = bo + (pad if bo > 0 else 0.0)
        dy_t = to + (pad if to > 0 else 0.0)

        sx = max(0.55, 1.0 - dx_l - dx_r)
        sy = max(0.55, 1.0 - dy_b - dy_t)
        for ax in fig.axes:
            pos = ax.get_position()
            nx0 = dx_l + pos.x0 * sx
            ny0 = dy_b + pos.y0 * sy
            nw = pos.width * sx
            nh = pos.height * sy
            ax.set_position([nx0, ny0, nw, nh])
        # Keep figure suptitle safely inside top boundary if it overflowed
        if to > 0 and getattr(fig, "_suptitle", None) is not None:
            st = fig._suptitle
            st_x, st_y = st.get_position()
            st.set_position((st_x, min(st_y, 0.965)))
        reflow_actions.append(f"affine_axes_inset_pass_{step + 1}")
        cur_ov = measure_overflow()

    # Re-assert exact size in case any layout step nudged it
    fig.set_size_inches(target_w_in, target_h_in, forward=True)
    final_ov = measure_overflow()

    return {
        "target_size_in": [round(target_w_in, 4), round(target_h_in, 4)],
        "initial_overflow_frac": [round(v, 4) for v in ov0],
        "final_overflow_frac": [round(v, 4) for v in final_ov],
        "edge_clipping_detected": max(final_ov) > 0.005,
        "reflow_actions": reflow_actions,
    }


def audit_embedded_rasters(fig: Any) -> list[dict[str, Any]]:
    """Honest native effective PPI audit for any embedded AxesImage inside the Figure."""
    out: list[dict[str, Any]] = []
    fig.canvas.draw()
    w_in, h_in = fig.get_size_inches()
    for idx, ax in enumerate(fig.axes):
        pos = ax.get_position()
        ax_w_in = max(1e-6, pos.width * w_in)
        ax_h_in = max(1e-6, pos.height * h_in)
        for im_i, im in enumerate(ax.images):
            arr = im.get_array()
            if arr is not None and hasattr(arr, "shape") and len(arr.shape) >= 2:
                arr_h, arr_w = int(arr.shape[0]), int(arr.shape[1])
                out.append(
                    {
                        "axes_index": idx,
                        "image_index": im_i,
                        "native_array_px": [arr_w, arr_h],
                        "display_size_in": [round(ax_w_in, 3), round(ax_h_in, 3)],
                        "effective_native_ppi": [round(arr_w / ax_w_in, 1), round(arr_h / ax_h_in, 1)],
                    }
                )
    return out


def export_figure_file(fig: Any, req: dict[str, Any], out_path: Path) -> dict[str, Any]:
    fmt = req["format"]
    dpi = int(req["dpi"])
    bg = req["background_color"]
    use_alpha = bool(req["allow_transparency"])
    export_notes: dict[str, Any] = {"format": fmt, "ghostscript_used": False}

    if fmt == "TIFF":
        from PIL import Image  # type: ignore

        buf = io.BytesIO()
        fig.savefig(
            buf,
            format="png",
            dpi=dpi,
            facecolor="none" if use_alpha else bg,
            transparent=use_alpha,
        )
        buf.seek(0)
        with Image.open(buf) as raw_im:
            im = raw_im.copy()

        target_mode = req["color_mode"] or "RGB"
        if not use_alpha and im.mode in ("RGBA", "LA", "PA"):
            import matplotlib.colors as mcolors  # type: ignore

            rgb_f = mcolors.to_rgb(bg)
            bg_rgb = tuple(int(round(c * 255)) for c in rgb_f)
            canvas = Image.new("RGB", im.size, bg_rgb)
            rgba = im.convert("RGBA")
            canvas.paste(rgba, mask=rgba.split()[3])
            im = canvas

        if target_mode == "RGB":
            im = im.convert("RGB")
        elif target_mode == "CMYK":
            im = im.convert("RGB").convert("CMYK")
            export_notes["cmyk_method"] = "pillow_rgb_to_cmyk"
        elif target_mode == "L":
            im = im.convert("L")
        elif target_mode == "RGBA":
            im = im.convert("RGBA")

        im.save(
            out_path,
            format="TIFF",
            compression=req["pil_compression"],
            dpi=(float(dpi), float(dpi)),
        )
        return export_notes

    if fmt == "PDF":
        fig.savefig(
            out_path,
            format="pdf",
            dpi=dpi,
            facecolor="none" if use_alpha else bg,
            transparent=use_alpha,
        )
        if req.get("color_mode") == "CMYK":
            gs_bin = shutil.which("gs") or shutil.which("gswin64c")
            if gs_bin:
                tmp_cmyk = out_path.with_suffix(".cmyk_tmp.pdf")
                res = subprocess.run(
                    [
                        gs_bin,
                        "-dSAFER",
                        "-dBATCH",
                        "-dNOPAUSE",
                        "-sDEVICE=pdfwrite",
                        "-sProcessColorModel=DeviceCMYK",
                        "-sColorConversionStrategy=CMYK",
                        "-dAutoRotatePages=/None",
                        f"-sOutputFile={tmp_cmyk}",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0 and tmp_cmyk.is_file() and tmp_cmyk.stat().st_size > 100:
                    tmp_cmyk.replace(out_path)
                    export_notes["ghostscript_used"] = True
                    export_notes["cmyk_method"] = "ghostscript_DeviceCMYK"
                else:
                    if tmp_cmyk.exists():
                        tmp_cmyk.unlink()
                    export_notes["cmyk_warning"] = f"Ghostscript CMYK conversion failed: {res.stderr[:200]}"
            else:
                export_notes["cmyk_warning"] = "Ghostscript unavailable in container; PDF exported in Matplotlib native RGB."
        return export_notes

    if fmt == "EPS":
        fig.savefig(
            out_path,
            format="eps",
            dpi=dpi,
            facecolor=bg,
        )
        return export_notes

    raise ValueError(f"Unsupported format: {fmt}")


# ---------------------------------------------------------------------------
# REAL ON-DISK FILE INSPECTORS (TIFF / PDF / EPS)
# ---------------------------------------------------------------------------

def _rational_to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if hasattr(val, "numerator") and hasattr(val, "denominator"):
        return float(val.numerator) / float(val.denominator) if val.denominator else None
    if isinstance(val, tuple) and len(val) == 2 and val[1]:
        return float(val[0]) / float(val[1])
    try:
        return float(val)
    except Exception:
        return None


def inspect_tiff_on_disk(path: Path) -> dict[str, Any]:
    import numpy as np  # type: ignore
    from PIL import Image  # type: ignore

    info: dict[str, Any] = {
        "readable": False,
        "format": None,
        "tools_used": ["pillow_tiff_readback"],
    }
    try:
        with Image.open(path) as im:
            im.load()
            info["readable"] = True
            info["format"] = im.format
            info["width_px"] = im.width
            info["height_px"] = im.height
            info["color_mode"] = im.mode
            info["bands"] = list(im.getbands())
            info["has_alpha_channel"] = "A" in im.getbands()

            tags = getattr(im, "tag_v2", {}) or {}
            res_unit = int(tags.get(296, 2))  # 2=inch, 3=cm
            x_res = _rational_to_float(tags.get(282))
            y_res = _rational_to_float(tags.get(283))
            if x_res is None or y_res is None:
                dpi_info = im.info.get("dpi")
                if isinstance(dpi_info, tuple) and len(dpi_info) == 2:
                    x_res, y_res = float(dpi_info[0]), float(dpi_info[1])
                    res_unit = 2

            if x_res is not None and y_res is not None:
                dpi_x = x_res * 2.54 if res_unit == 3 else x_res
                dpi_y = y_res * 2.54 if res_unit == 3 else y_res
                info["dpi_x"] = round(dpi_x, 2)
                info["dpi_y"] = round(dpi_y, 2)
                info["width_mm"] = round((im.width / dpi_x) * MM_PER_INCH, 2)
                info["height_mm"] = round((im.height / dpi_y) * MM_PER_INCH, 2)

            comp_code = tags.get(259)
            info["compression_tag_259"] = int(comp_code) if comp_code is not None else None
            info["compression"] = TIFF_TAG_259_NAME.get(int(comp_code), str(comp_code)) if comp_code is not None else im.info.get("compression")

            rgb_arr = np.asarray(im.convert("RGB"), dtype=np.float32)
            info["rgb_std"] = round(float(rgb_arr.std()), 3)
            info["is_blank"] = float(rgb_arr.std()) < 1.0
    except Exception as exc:
        info["error"] = str(exc)
    return info


def inspect_pdf_on_disk(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    info: dict[str, Any] = {
        "readable": False,
        "format": None,
        "tools_used": ["pdf_binary_stream_parser"],
    }
    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
        info["error"] = "Invalid PDF header or missing %%EOF"
        return info

    info["readable"] = True
    info["format"] = "PDF"
    ver_m = re.match(rb"%PDF-(\d+\.\d+)", raw[:20])
    info["pdf_version"] = ver_m.group(1).decode("ascii") if ver_m else None

    # Extract /MediaBox
    mb_m = re.search(
        rb"/MediaBox\s*\[\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s*\]",
        raw,
    )
    if mb_m:
        x0, y0, x1, y1 = (float(mb_m.group(i)) for i in range(1, 5))
        info["width_pt"] = round(x1 - x0, 3)
        info["height_pt"] = round(y1 - y0, 3)
        info["width_mm"] = round((x1 - x0) * MM_PER_PT, 2)
        info["height_mm"] = round((y1 - y0) * MM_PER_PT, 2)

    # Inspect fonts and embedded font streams
    base_fonts = sorted({m.decode("latin1") for m in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", raw)})
    font_subtypes = sorted({m.decode("latin1") for m in re.findall(rb"/Subtype\s*/(TrueType|Type0|Type1|Type3|CIDFontType2|CIDFontType0)\b", raw)})
    embedded_font_streams = len(re.findall(rb"/FontFile[23]?\s+\d+\s+\d+\s+R", raw))
    info["base_fonts"] = base_fonts
    info["font_subtypes"] = font_subtypes
    info["embedded_font_streams"] = embedded_font_streams
    info["has_type3_fonts"] = "Type3" in font_subtypes
    info["fonts_embedded"] = (embedded_font_streams > 0) or (len(base_fonts) == 0 and "Type3" in font_subtypes)

    # Check transparency markers in raw objects
    ca_vals = [float(x) for x in re.findall(rb"/(?:ca|CA)\s+(0?\.\d+)", raw)]
    has_smask = bool(re.search(rb"/SMask\s+\d+", raw))
    has_trans_group = bool(re.search(rb"/S\s*/Transparency\b", raw))
    has_transparency = any(v < 0.999 for v in ca_vals) or has_smask or has_trans_group
    info["has_transparency"] = has_transparency
    info["alpha_values_below_1"] = sorted({round(v, 3) for v in ca_vals if v < 0.999})

    # Embedded raster images in PDF
    img_xobjs = len(re.findall(rb"/Subtype\s*/Image\b", raw))
    info["embedded_image_xobjects"] = img_xobjs

    # Decompress FlateDecode streams to measure real vector ops, text ops, stroke widths & color ops
    vec_ops = 0
    text_ops = 0
    stroke_widths: list[float] = []
    color_ops: set[str] = set()
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        chunk = m.group(1)
        data = None
        try:
            data = zlib.decompress(chunk)
        except Exception:
            if b"BT" in chunk or b" m\n" in chunk or b" re\n" in chunk:
                data = chunk
        if not data:
            continue
        txt = data.decode("latin1", errors="ignore")
        vec_ops += len(re.findall(r"\b(?:m|l|c|re|S|s|f|F|B)\b", txt))
        text_ops += len(re.findall(r"\b(?:Tj|TJ)\b", txt))
        for sw_m in re.findall(r"(?:^|\s)(\d*\.?\d+)\s+w(?:\s|$)", txt):
            val = float(sw_m)
            if val > 0:
                stroke_widths.append(val)
        if re.search(r"(?:\d*\.?\d+\s+){3}(?:RG|rg)\b", txt):
            color_ops.add("RGB")
        if re.search(r"(?:\d*\.?\d+\s+){4}(?:K|k)\b", txt):
            color_ops.add("CMYK")
        if re.search(r"(?:^|\s)\d*\.?\d+\s+(?:G|g)\b", txt):
            color_ops.add("GRAY")

    info["vector_ops_count"] = vec_ops
    info["text_ops_count"] = text_ops
    info["has_vector_primitives"] = vec_ops >= 4
    info["min_stream_linewidth_pt"] = round(min(stroke_widths), 4) if stroke_widths else None
    info["detected_color_spaces"] = sorted(color_ops)

    # Optional external raster render check if pdftoppm or gs is installed
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td) / "page"
            res = subprocess.run([pdftoppm, "-png", "-r", "120", str(path), str(prefix)], capture_output=True)
            pngs = list(Path(td).glob("page*.png"))
            if res.returncode == 0 and pngs:
                info["tools_used"].append("pdftoppm_render_verify")
                info["render_verified"] = True
    return info


def inspect_eps_on_disk(path: Path) -> dict[str, Any]:
    raw_txt = path.read_text(encoding="latin1", errors="replace")
    info: dict[str, Any] = {
        "readable": False,
        "format": None,
        "tools_used": ["eps_postscript_parser"],
    }
    first_line = raw_txt.splitlines()[0] if raw_txt else ""
    tail_chunk = raw_txt[-2048:]
    has_clean_end = ("%%EOF" in tail_chunk) or ("showpage" in tail_chunk) or ("%%Trailer" in tail_chunk)
    if not first_line.startswith("%!PS-Adobe") or "EPSF" not in first_line or not has_clean_end:
        info["error"] = "Invalid EPS header (%!PS-Adobe ... EPSF) or missing trailer (%%EOF/showpage)"
        return info

    info["readable"] = True
    info["format"] = "EPS"
    info["header"] = first_line.strip()

    bb_m = re.search(
        r"%%HiResBoundingBox:\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)",
        raw_txt,
    ) or re.search(
        r"%%BoundingBox:\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)",
        raw_txt,
    )
    if bb_m:
        x0, y0, x1, y1 = (float(bb_m.group(i)) for i in range(1, 5))
        info["width_pt"] = round(x1 - x0, 3)
        info["height_pt"] = round(y1 - y0, 3)
        info["width_mm"] = round((x1 - x0) * MM_PER_PT, 2)
        info["height_mm"] = round((y1 - y0) * MM_PER_PT, 2)

    embedded_fonts = sorted(set(re.findall(r"%%Begin(?:Font|Resource:\s*font)\s+([^\s]+)", raw_txt)))
    font_types = sorted({int(x) for x in re.findall(r"/FontType\s+(\d+)\b", raw_txt)})
    info["embedded_fonts"] = embedded_fonts
    info["font_types"] = font_types
    info["fonts_embedded"] = len(embedded_fonts) > 0 or len(font_types) > 0
    info["has_type3_fonts"] = 3 in font_types

    # Count vector ops (Matplotlib EPS defines shorthand macros like m/l/c/s/f/setlinewidth)
    vec_ops = len(re.findall(r"\b(?:moveto|lineto|curveto|stroke|fill|setlinewidth|rlineto|rmoveto|m|l|c)\b", raw_txt))
    sws = [float(x) for x in re.findall(r"(?:^|\s)(\d*\.?\d+)\s+setlinewidth\b", raw_txt) if float(x) > 0]
    info["vector_ops_count"] = vec_ops
    info["has_vector_primitives"] = vec_ops >= 4
    info["min_stream_linewidth_pt"] = round(min(sws), 4) if sws else None

    cspaces: set[str] = set()
    if "setrgbcolor" in raw_txt:
        cspaces.add("RGB")
    if "setcmykcolor" in raw_txt:
        cspaces.add("CMYK")
    if "setgray" in raw_txt:
        cspaces.add("GRAY")
    info["detected_color_spaces"] = sorted(cspaces)
    info["has_transparency"] = False  # PostScript EPS has no alpha channel

    gs_bin = shutil.which("gs") or shutil.which("gswin64c")
    if gs_bin:
        with tempfile.TemporaryDirectory() as td:
            out_test = Path(td) / "eps_test.png"
            res = subprocess.run(
                [gs_bin, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop", "-sDEVICE=png16m", "-r120", f"-sOutputFile={out_test}", str(path)],
                capture_output=True,
            )
            if res.returncode == 0 and out_test.is_file():
                info["tools_used"].append("ghostscript_eps_render_verify")
                info["render_verified"] = True
    return info


def build_preflight_report(
    out_path: Path,
    req: dict[str, Any],
    size_audit: dict[str, Any],
    lw_audit: dict[str, Any] | None,
    embedded_rasters: list[dict[str, Any]],
    export_notes: dict[str, Any],
    flattened_count: int,
) -> dict[str, Any]:
    fmt = req["format"]
    if fmt == "TIFF":
        disk = inspect_tiff_on_disk(out_path)
    elif fmt == "PDF":
        disk = inspect_pdf_on_disk(out_path)
    else:
        disk = inspect_eps_on_disk(out_path)

    file_bytes = out_path.stat().st_size if out_path.is_file() else 0
    file_mb = round(file_bytes / (1024 * 1024), 4)
    file_sha = sha256_file(out_path) if out_path.is_file() else None

    checks: dict[str, dict[str, Any]] = {}

    # 1. File readable & non-blank
    checks["file_readable"] = {
        "required": True,
        "measured": bool(disk.get("readable")) and not bool(disk.get("is_blank", False)),
        "pass": bool(disk.get("readable")) and not bool(disk.get("is_blank", False)),
        "method": disk["tools_used"][0],
        "detail": disk.get("error") or f"Decoded {fmt} cleanly from disk ({file_bytes} bytes).",
    }

    # 2. Format match
    checks["format"] = {
        "required": fmt,
        "measured": disk.get("format"),
        "pass": disk.get("format") == fmt,
        "method": disk["tools_used"][0],
    }

    # 3. Physical size (mm)
    if req["width_mm"] is not None or req["height_mm"] is not None:
        tol = req["size_tolerance_mm"]
        mw = disk.get("width_mm")
        mh = disk.get("height_mm")
        w_ok = (req["width_mm"] is None) or (mw is not None and abs(mw - req["width_mm"]) <= tol)
        h_ok = (req["height_mm"] is None) or (mh is not None and abs(mh - req["height_mm"]) <= tol)
        checks["physical_size_mm"] = {
            "required": {"width_mm": req["width_mm"], "height_mm": req["height_mm"], "tolerance_mm": tol},
            "measured": {"width_mm": mw, "height_mm": mh},
            "pass": bool(w_ok and h_ok),
            "method": disk["tools_used"][0],
        }

    # 4. Edge clipping / canvas completeness
    checks["no_edge_clipping"] = {
        "required": {"max_overflow_frac": 0.005},
        "measured": {
            "edge_clipping_detected": size_audit["edge_clipping_detected"],
            "final_overflow_frac": size_audit["final_overflow_frac"],
            "reflow_actions": size_audit["reflow_actions"],
        },
        "pass": not bool(size_audit["edge_clipping_detected"]),
        "method": "matplotlib_tightbbox_audit",
    }

    # 5. Format-specific technical checks
    if fmt == "TIFF":
        if req["dpi_required"]:
            dx, dy = disk.get("dpi_x"), disk.get("dpi_y")
            dpi_ok = dx is not None and dy is not None and abs(dx - req["dpi"]) <= 1.0 and abs(dy - req["dpi"]) <= 1.0
            checks["dpi"] = {
                "required": req["dpi"],
                "measured": {"x": dx, "y": dy},
                "pass": bool(dpi_ok),
                "method": "pil_tiff_resolution_tags",
            }
        if req["color_mode"]:
            checks["color_mode"] = {
                "required": req["color_mode"],
                "measured": disk.get("color_mode"),
                "pass": disk.get("color_mode") == req["color_mode"],
                "method": "pil_image_mode",
            }
        if req["compression"]:
            checks["compression"] = {
                "required": req["compression"],
                "measured": disk.get("compression"),
                "pass": disk.get("compression") == req["compression"],
                "method": "pil_tiff_compression_tag_259",
            }
        checks["transparency"] = {
            "required": {"allow_transparency": req["allow_transparency"]},
            "measured": {"has_alpha_channel": disk.get("has_alpha_channel")},
            "pass": True if req["allow_transparency"] else (not bool(disk.get("has_alpha_channel"))),
            "method": "pil_band_inspection",
        }
    else:
        # PDF or EPS
        if req["preserve_vector"]:
            checks["vector_preserved"] = {
                "required": True,
                "measured": {
                    "has_vector_primitives": disk.get("has_vector_primitives"),
                    "vector_ops_count": disk.get("vector_ops_count"),
                },
                "pass": bool(disk.get("has_vector_primitives")),
                "method": disk["tools_used"][0],
            }
        if req["embed_fonts"]:
            ft_ok = True
            if req["font_type"] == 42 and disk.get("has_type3_fonts"):
                ft_ok = False
            checks["font_embedding"] = {
                "required": {"embed_fonts": True, "font_type": req["font_type"]},
                "measured": {
                    "fonts_embedded": disk.get("fonts_embedded"),
                    "font_subtypes_or_types": disk.get("font_subtypes") or disk.get("font_types"),
                    "has_type3_fonts": disk.get("has_type3_fonts"),
                },
                "pass": bool(disk.get("fonts_embedded")) and ft_ok,
                "method": disk["tools_used"][0],
            }
        if not req["allow_transparency"]:
            checks["transparency"] = {
                "required": {"allow_transparency": False},
                "measured": {
                    "has_transparency": disk.get("has_transparency"),
                    "flattened_artists_count": flattened_count,
                },
                "pass": not bool(disk.get("has_transparency")),
                "method": disk["tools_used"][0],
            }
        if req["color_mode"]:
            det_cs = disk.get("detected_color_spaces") or []
            if req["color_mode"] == "CMYK":
                cs_ok = "CMYK" in det_cs and "RGB" not in det_cs
            elif req["color_mode"] == "L":
                cs_ok = "GRAY" in det_cs and "RGB" not in det_cs and "CMYK" not in det_cs
            else:
                cs_ok = ("RGB" in det_cs) or ("GRAY" in det_cs)
            checks["color_mode"] = {
                "required": req["color_mode"],
                "measured": det_cs,
                "pass": bool(cs_ok),
                "method": disk["tools_used"][0],
                "detail": export_notes.get("cmyk_warning") or "",
            }

    # 6. Minimum linewidth (pt)
    if req["min_linewidth_pt"] is not None:
        stream_min = disk.get("min_stream_linewidth_pt")
        artist_min = lw_audit.get("min_after_pt") if lw_audit else None
        measured_lw = stream_min if stream_min is not None else artist_min
        lw_ok = measured_lw is None or measured_lw >= (req["min_linewidth_pt"] - 0.02)
        checks["min_linewidth_pt"] = {
            "required": req["min_linewidth_pt"],
            "measured": measured_lw,
            "pass": bool(lw_ok),
            "method": (disk["tools_used"][0] if stream_min is not None else "matplotlib_artist_audit"),
            "detail": f"Artist audit: lifted={lw_audit.get('lifted_artists', 0) if lw_audit else 0}, artist_min_after={artist_min} pt",
        }

    # 7. Max file size (MB)
    if req["max_file_size_mb"] is not None:
        checks["file_size_mb"] = {
            "required": {"max_mb": req["max_file_size_mb"]},
            "measured": file_mb,
            "pass": file_mb <= req["max_file_size_mb"],
            "method": "os_stat_filesize",
        }

    # 8. Embedded raster native PPI disclosure (if present in figure)
    if embedded_rasters:
        min_ppi = float(min(min(r["effective_native_ppi"]) for r in embedded_rasters))
        req_ppi = float(req["dpi"])
        checks["embedded_raster_native_ppi"] = {
            "required": {"min_native_ppi": req_ppi},
            "measured": {"min_effective_native_ppi": round(min_ppi, 1), "images": embedded_rasters},
            "pass": bool(min_ppi >= req_ppi * 0.95),
            "method": "matplotlib_axesimage_native_array_audit",
            "detail": "True native effective PPI computed from source array pixels / display inches (never upscaled or header-faked).",
        }

    passed = sum(1 for c in checks.values() if c["pass"])
    total = len(checks)
    all_pass = passed == total

    tools_executed = sorted(set(disk.get("tools_used", []) + ["matplotlib_tightbbox_audit", "os_stat_filesize"]))
    return {
        "schema_version": "1.0",
        "file_name": out_path.name,
        "file_path": str(out_path.resolve()),
        "format": fmt,
        "file_size_bytes": file_bytes,
        "file_size_mb": file_mb,
        "file_sha256": file_sha,
        "all_pass": all_pass,
        "summary": {"passed": passed, "failed": total - passed, "total": total},
        "checks": checks,
        "disk_inspection_raw": disk,
        "honesty_disclosure": {
            "tools_actually_executed": tools_executed,
            "not_tested_external_software": [
                "Adobe Illustrator",
                "Adobe Acrobat",
                "Adobe Photoshop",
                "CorelDRAW",
            ],
            "native_resolution_statement": (
                "Exported directly from matplotlib vector artists at target DPI; no low-resolution header-DPI spoofing or synthetic upscaling was performed."
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export matplotlib figure from plot script according to requirements JSON and run real on-disk preflight."
    )
    parser.add_argument("requirements_json", help="Path to technical requirements JSON")
    parser.add_argument("plot_script", help="Path to Python script exposing make_figure()")
    parser.add_argument("output_dir", help="Output directory for exported artwork and preflight.json")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if preflight all_pass is False")
    parser.add_argument(
        "--write-preview-dir",
        default=None,
        help="Optional scratch directory (outside output_dir) to also save a PNG preview for visual check",
    )
    args = parser.parse_args()

    req_path = Path(args.requirements_json)
    script_path = Path(args.plot_script)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_req = json.loads(req_path.read_text(encoding="utf-8"))
    req = normalize_requirements(raw_req)

    configure_matplotlib_for_export(req)
    fig = load_figure_from_script(script_path)

    size_audit = ensure_exact_size_without_clipping(fig, req)

    lw_audit = None
    if req["min_linewidth_pt"] is not None:
        lw_audit = enforce_min_linewidth(fig, req["min_linewidth_pt"])

    flattened_count = 0
    if not req["allow_transparency"]:
        flattened_count = flatten_figure_transparency(fig, req["background_color"])

    fig.canvas.draw()
    embedded_rasters = audit_embedded_rasters(fig)

    out_path = out_dir / req["file_name"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_notes = export_figure_file(fig, req, out_path)

    if args.write_preview_dir:
        pdir = Path(args.write_preview_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        fig.savefig(pdir / f"{out_path.stem}_preview.png", dpi=200, facecolor=req["background_color"])

    import matplotlib.pyplot as plt  # type: ignore

    plt.close(fig)

    preflight = build_preflight_report(
        out_path=out_path,
        req=req,
        size_audit=size_audit,
        lw_audit=lw_audit,
        embedded_rasters=embedded_rasters,
        export_notes=export_notes,
        flattened_count=flattened_count,
    )
    def _json_safe(obj: Any) -> Any:
        if hasattr(obj, "item"):
            return obj.item()
        return str(obj)

    preflight_path = out_dir / "preflight.json"
    preflight_path.write_text(
        json.dumps(preflight, indent=2, ensure_ascii=False, default=_json_safe) + "\n",
        encoding="utf-8",
    )

    print(
        f"Exported {out_path.name} ({preflight['format']}, {preflight['file_size_mb']} MB) | "
        f"preflight all_pass={preflight['all_pass']} ({preflight['summary']['passed']}/{preflight['summary']['total']})"
    )
    for name, chk in preflight["checks"].items():
        st = "PASS" if chk["pass"] else "FAIL"
        print(f"  [{st}] {name}: required={chk['required']} | measured={chk['measured']}")

    if args.strict and not preflight["all_pass"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
