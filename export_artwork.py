#!/usr/bin/env python3
"""Standardized scientific artwork exporter and real on-disk preflight engine (S06).

Mandated CLI usage:
    export_artwork.py <requirements.json> <plot_script.py> <output_dir>
    python3 export_artwork.py <requirements.json> <plot_script.py> <output_dir>

Optional flags:
    --strict            Exit with code 1 if preflight.json all_pass is False.
    --write-preview-dir Optional scratch directory (outside output_dir) for PNG inspection copies.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import io
import json
import math
import os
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
    "false": ("raw", "none"),
    "no": ("raw", "none"),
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


def _parse_bool(val: Any, default: bool | None = None) -> bool | None:
    """Safely parse booleans from bool, int, or descriptive strings ('false', 'forbidden', 'flatten', etc.)."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "yes", "y", "1", "allow", "allowed", "enabled", "keep", "preserve", "transparent", "required", "on"):
            return True
        if s in (
            "false", "no", "n", "0", "none", "off", "forbidden", "disallow",
            "disallowed", "not_allowed", "not allowed", "prohibited", "flatten",
            "flattened", "opaque", "no_transparency", "disabled", "remove", "strip",
        ):
            return False
    return default


def _parse_number(val: Any) -> float | None:
    """Parse float from numeric values or unit-suffixed strings like '85mm', '300 dpi', '0.5 pt'."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", val.strip())
        if m:
            return float(m.group(0))
    return None


def _parse_unit_mm(val: Any, default_unit: str = "mm") -> float | None:
    """Parse a physical length value into mm, respecting embedded units ('mm', 'cm', 'in', 'pt')."""
    if val is None or isinstance(val, bool):
        return None
    num = _parse_number(val)
    if num is None:
        return None
    unit = default_unit.strip().lower()
    if isinstance(val, str):
        s = val.strip().lower()
        if "cm" in s:
            unit = "cm"
        elif "inch" in s or re.search(r"\bin\b", s) or '"' in s:
            unit = "in"
        elif "pt" in s:
            unit = "pt"
        elif "mm" in s:
            unit = "mm"
    if unit in ("in", "inch", "inches"):
        return num * MM_PER_INCH
    if unit == "cm":
        return num * 10.0
    if unit in ("pt", "pts", "point", "points"):
        return num * MM_PER_PT
    return num


def _normalize_format(fmt_raw: Any, ext: str) -> str:
    s = str(fmt_raw or "").strip().upper().lstrip(".")
    if "TIFF" in s or s == "TIF":
        return "TIFF"
    if "EPS" in s or "POSTSCRIPT" in s:
        return "EPS"
    if "PDF" in s:
        return "PDF"
    e = ext.lower().lstrip(".")
    if e in ("tif", "tiff"):
        return "TIFF"
    if e in ("eps", "epsf"):
        return "EPS"
    return "PDF"


def _normalize_color_mode(cm_raw: Any, fmt: str) -> str | None:
    if cm_raw is None:
        return "RGB" if fmt == "TIFF" else None
    c = str(cm_raw).strip().upper()
    if not c:
        return "RGB" if fmt == "TIFF" else None
    if any(tok in c for tok in ("CMYK", "DEVICECMYK")):
        return "CMYK"
    if "RGBA" in c:
        return "RGBA"
    if any(tok in c for tok in ("GRAY", "GREY", "MONO", "B&W", "BW")) or c == "L":
        return "L"
    if any(tok in c for tok in ("RGB", "SRGB", "COLOR")):
        return "RGB"
    return c


def normalize_requirements(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize diverse journal/case technical specification JSON schemas into one canonical dict."""
    flat: dict[str, Any] = dict(raw)
    sub_keys = (
        "output", "export", "file", "figure", "spec", "requirements", "constraints",
        "dimensions", "size", "physical_size", "page", "layout", "typography",
        "color", "colour", "font", "fonts", "raster", "vector", "limits", "delivery", "image",
    )
    for subk in sub_keys:
        sub = raw.get(subk)
        if isinstance(sub, dict):
            for k, v in sub.items():
                # Avoid colliding generic nested keys like fonts.type or color.mode with unrelated top-level keys
                if subk in ("font", "fonts") and k in ("embed", "embedded", "embedding"):
                    flat.setdefault("embed_fonts", v)
                elif subk in ("font", "fonts") and k in ("type", "fonttype", "subset"):
                    flat.setdefault("font_type", v)
                elif subk in ("font", "fonts") and k in ("family", "name", "families"):
                    flat.setdefault("font_family", v)
                elif subk in ("color", "colour") and k in ("mode", "space", "model"):
                    flat.setdefault("color_mode", v)
                elif subk in ("limits", "file") and k in ("max_mb", "max_size_mb"):
                    flat.setdefault("max_file_size_mb", v)
                else:
                    flat.setdefault(k, v)

    file_name = str(
        _first_present(
            flat,
            (
                "file_name", "fileName", "filename", "output_file", "outputFile",
                "output_filename", "output_file_name", "target_file", "target_filename",
            ),
            "artwork_export.pdf",
        )
    )
    ext = Path(file_name).suffix.lower().lstrip(".")
    fmt_raw = _first_present(flat, ("format", "file_format", "fileFormat", "target_format", "targetFormat"), ext)
    fmt = _normalize_format(fmt_raw, ext)

    # Physical size in mm (plus optional max_width_mm / max_height_mm)
    w_mm = _parse_unit_mm(_first_present(flat, ("width_mm", "widthMm", "target_width_mm", "physical_width_mm")), "mm")
    h_mm = _parse_unit_mm(_first_present(flat, ("height_mm", "heightMm", "target_height_mm", "physical_height_mm")), "mm")
    max_w_mm = _parse_unit_mm(_first_present(flat, ("max_width_mm", "maxWidthMm")), "mm")
    max_h_mm = _parse_unit_mm(_first_present(flat, ("max_height_mm", "maxHeightMm")), "mm")

    for pair_key, default_u in (
        ("size_mm", "mm"),
        ("dimensions_mm", "mm"),
        ("physical_size_mm", "mm"),
        ("target_size_mm", "mm"),
        ("size_cm", "cm"),
        ("dimensions_cm", "cm"),
        ("size_in", "in"),
        ("figsize_in", "in"),
        ("figsize", "in"),
    ):
        val = flat.get(pair_key)
        if w_mm is None and isinstance(val, (list, tuple)) and len(val) == 2:
            w_mm = _parse_unit_mm(val[0], default_u)
            h_mm = _parse_unit_mm(val[1], default_u)
        elif w_mm is None and isinstance(val, dict):
            w_mm = _parse_unit_mm(_first_present(val, ("width", "width_mm", "width_cm", "width_in", "w")), default_u)
            h_mm = _parse_unit_mm(_first_present(val, ("height", "height_mm", "height_cm", "height_in", "h")), default_u)

    if w_mm is None:
        w_cm = _parse_number(_first_present(flat, ("width_cm", "widthCm", "target_width_cm")))
        h_cm = _parse_number(_first_present(flat, ("height_cm", "heightCm", "target_height_cm")))
        if w_cm is not None:
            w_mm = w_cm * 10.0
        if h_cm is not None:
            h_mm = h_cm * 10.0

    if w_mm is None:
        w_in = _parse_number(_first_present(flat, ("width_in", "widthIn", "width_inches", "target_width_in")))
        h_in = _parse_number(_first_present(flat, ("height_in", "heightIn", "height_inches", "target_height_in")))
        if w_in is not None:
            w_mm = w_in * MM_PER_INCH
        if h_in is not None:
            h_mm = h_in * MM_PER_INCH

    if w_mm is None and "width" in flat and flat["width"] is not None:
        unit = str(flat.get("unit", flat.get("size_unit", "mm"))).lower()
        w_mm = _parse_unit_mm(flat["width"], unit)
        if h_mm is None and flat.get("height") is not None:
            h_mm = _parse_unit_mm(flat["height"], unit)
    elif h_mm is None and "height" in flat and flat["height"] is not None:
        unit = str(flat.get("unit", flat.get("size_unit", "mm"))).lower()
        h_mm = _parse_unit_mm(flat["height"], unit)

    size_tol_mm = _parse_number(
        _first_present(flat, ("size_tolerance_mm", "sizeToleranceMm", "dimension_tolerance_mm", "tolerance_mm"), 0.5)
    )
    if size_tol_mm is None:
        size_tol_mm = 0.5

    min_dpi_val = _parse_number(_first_present(flat, ("min_dpi", "minDpi")))
    exact_dpi_val = _parse_number(_first_present(flat, ("dpi", "resolution_dpi", "resolutionDpi", "target_dpi", "targetDpi", "resolution")))
    dpi_val = exact_dpi_val if exact_dpi_val is not None else min_dpi_val
    dpi_is_minimum = (exact_dpi_val is None and min_dpi_val is not None)
    dpi = int(round(dpi_val)) if dpi_val is not None else 300

    cm_raw = _first_present(flat, ("color_mode", "colorMode", "color_space", "colorSpace", "colorspace", "colour_mode"))
    color_mode = _normalize_color_mode(cm_raw, fmt)

    comp_raw = _first_present(flat, ("compression", "tiff_compression", "tiffCompression"))
    compression_explicit = comp_raw is not None
    comp_canon = None
    pil_comp = "tiff_lzw"
    if comp_raw is not None:
        if isinstance(comp_raw, bool):
            ck = "lzw" if comp_raw else "none"
        else:
            ck = str(comp_raw).strip().lower()
        pil_comp, comp_canon = TIFF_COMPRESSION_MAP.get(ck, ("tiff_lzw", ck))
    elif fmt == "TIFF":
        pil_comp, comp_canon = ("tiff_lzw", "lzw")

    # Transparency: check BOTH allow_* / transparency AND flatten_* / opaque
    flatten_raw = _first_present(flat, ("flatten_transparency", "flattenTransparency", "no_transparency", "opaque"))
    flatten_bool = _parse_bool(flatten_raw, default=None)
    allow_raw = _first_present(
        flat,
        (
            "allow_transparency", "allowTransparency", "transparency_allowed",
            "transparency", "transparent", "transparent_background", "alpha",
        ),
    )
    allow_bool = _parse_bool(allow_raw, default=None)

    if flatten_bool is True:
        allow_transparency = False
    elif allow_bool is not None:
        allow_transparency = allow_bool
    else:
        allow_transparency = False if fmt in ("EPS", "TIFF") else True
    if fmt == "EPS":
        allow_transparency = False

    bg_color = str(_first_present(flat, ("background_color", "backgroundColor", "facecolor", "canvas_bg"), "#FFFFFF"))

    embed_fonts_raw = _first_present(
        flat, ("embed_fonts", "embedFonts", "font_embedding", "fontEmbedding", "require_embedded_fonts")
    )
    embed_fonts = _parse_bool(embed_fonts_raw, default=(fmt in ("PDF", "EPS")))
    if embed_fonts is None:
        embed_fonts = fmt in ("PDF", "EPS")

    ft_raw = _first_present(flat, ("font_type", "fontType", "pdf_fonttype", "pdfFonttype", "ps_fonttype", "fonttype"))
    font_type = 42
    if ft_raw is not None:
        sft = str(ft_raw).strip().lower()
        if ("type3" in sft or "type 3" in sft or sft == "3") and "42" not in sft and "truetype" not in sft:
            font_type = 3
        else:
            font_type = 42

    ff_raw = _first_present(flat, ("font_family", "fontFamily", "preferred_font", "preferredFont"))
    if ff_raw is None and isinstance(flat.get("font"), str):
        ff_raw = flat.get("font")
    if isinstance(ff_raw, (list, tuple)):
        font_family = ", ".join(str(x) for x in ff_raw)
    elif isinstance(ff_raw, str):
        font_family = ff_raw
    else:
        font_family = None

    preserve_vec_raw = _first_present(
        flat, ("preserve_vector", "preserveVector", "vector_required", "require_vector", "keep_vector", "vector")
    )
    preserve_vector = _parse_bool(preserve_vec_raw, default=(fmt in ("PDF", "EPS")))
    if preserve_vector is None:
        preserve_vector = fmt in ("PDF", "EPS")

    min_lw_pt = _parse_number(
        _first_present(flat, ("min_linewidth_pt", "minLinewidthPt", "min_line_width_pt", "min_stroke_pt", "min_linewidth"))
    )

    max_mb = _parse_number(_first_present(flat, ("max_file_size_mb", "maxFileSizeMb", "max_size_mb", "file_size_limit_mb")))
    if max_mb is None:
        max_kb = _parse_number(_first_present(flat, ("max_file_size_kb", "maxSizeKb")))
        if max_kb is not None:
            max_mb = max_kb / 1024.0
    if max_mb is None:
        max_bytes = _parse_number(_first_present(flat, ("max_file_size_bytes", "max_size_bytes")))
        if max_bytes is not None:
            max_mb = max_bytes / (1024.0 * 1024.0)

    min_emb_dpi = _parse_number(_first_present(flat, ("min_embedded_dpi", "min_raster_dpi", "min_native_ppi")))

    return {
        "file_name": file_name,
        "format": fmt,
        "width_mm": w_mm,
        "height_mm": h_mm,
        "max_width_mm": max_w_mm,
        "max_height_mm": max_h_mm,
        "size_tolerance_mm": float(size_tol_mm),
        "dpi": dpi,
        "dpi_required": dpi_val is not None or fmt == "TIFF",
        "dpi_is_minimum": dpi_is_minimum,
        "color_mode": color_mode,
        "compression": comp_canon,
        "compression_explicit": compression_explicit,
        "pil_compression": pil_comp,
        "allow_transparency": bool(allow_transparency),
        "background_color": bg_color,
        "embed_fonts": bool(embed_fonts),
        "font_type": font_type,
        "font_family": font_family,
        "preserve_vector": bool(preserve_vector),
        "min_linewidth_pt": min_lw_pt,
        "max_file_size_mb": max_mb,
        "min_embedded_dpi": min_emb_dpi,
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
    if not req["allow_transparency"]:
        matplotlib.rcParams["legend.framealpha"] = 1.0

    min_lw = req.get("min_linewidth_pt")
    if min_lw is not None:
        for rc_key in (
            "axes.linewidth",
            "lines.linewidth",
            "lines.markeredgewidth",
            "patch.linewidth",
            "grid.linewidth",
            "xtick.major.width",
            "xtick.minor.width",
            "ytick.major.width",
            "ytick.minor.width",
            "hatch.linewidth",
        ):
            if rc_key in matplotlib.rcParams:
                try:
                    if float(matplotlib.rcParams[rc_key]) < float(min_lw):
                        matplotlib.rcParams[rc_key] = float(min_lw)
                except Exception:
                    pass

    installed = {f.name for f in font_manager.fontManager.ttflist}
    preferred: list[str] = []
    if req.get("font_family"):
        for part in str(req["font_family"]).split(","):
            p = part.strip().strip("'\"")
            if p and p in installed and p not in preferred:
                preferred.append(p)
    for fb in (
        "Arial",
        "Helvetica",
        "Liberation Sans",
        "DejaVu Sans",
        "Noto Sans CJK SC",
        "WenQuanYi Micro Hei",
        "Microsoft YaHei",
        "SimHei",
    ):
        if fb in installed and fb not in preferred:
            preferred.append(fb)
    if "DejaVu Sans" not in preferred:
        preferred.append("DejaVu Sans")
    matplotlib.rcParams["font.sans-serif"] = preferred


def reapply_export_rcparams(req: dict[str, Any]) -> None:
    """Re-apply export-critical rcParams AFTER make_figure() so plt.style.use() cannot revert pdf.fonttype to Type 3."""
    import matplotlib  # type: ignore

    matplotlib.rcParams["pdf.fonttype"] = int(req["font_type"])
    matplotlib.rcParams["ps.fonttype"] = int(req["font_type"])
    matplotlib.rcParams["svg.fonttype"] = "none"
    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["mathtext.fontset"] = "dejavusans"
    if not req["allow_transparency"]:
        matplotlib.rcParams["legend.framealpha"] = 1.0
    min_lw = req.get("min_linewidth_pt")
    if min_lw is not None:
        for rc_key in (
            "axes.linewidth",
            "grid.linewidth",
            "xtick.major.width",
            "xtick.minor.width",
            "ytick.major.width",
            "ytick.minor.width",
        ):
            if rc_key in matplotlib.rcParams:
                try:
                    if float(matplotlib.rcParams[rc_key]) < float(min_lw):
                        matplotlib.rcParams[rc_key] = float(min_lw)
                except Exception:
                    pass


def ensure_agg_canvas(fig: Any) -> None:
    """Attach FigureCanvasAgg when a script creates matplotlib.figure.Figure() directly without pyplot."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg  # type: ignore

    if fig.canvas is None or not hasattr(fig.canvas, "get_renderer"):
        FigureCanvasAgg(fig)


def load_figure_from_script(script_path: Path, req: dict[str, Any]) -> Any:
    import matplotlib.pyplot as plt  # type: ignore
    from matplotlib.figure import Figure  # type: ignore

    script_abs = script_path.resolve()
    parent_str = str(script_abs.parent)
    prev_cwd = os.getcwd()
    added_path = False
    if parent_str not in sys.path:
        sys.path.insert(0, parent_str)
        added_path = True
    try:
        os.chdir(parent_str)
        spec = importlib.util.spec_from_file_location("user_plot_script_mod", str(script_abs))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to import plot script: {script_abs}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not hasattr(mod, "make_figure") or not callable(mod.make_figure):
            raise AttributeError(f"Plot script {script_abs.name} does not expose a callable make_figure()")

        sig = inspect.signature(mod.make_figure)
        req_params = [
            p
            for p in sig.parameters.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(req_params) == 0:
            result = mod.make_figure()
        elif len(req_params) == 1:
            result = mod.make_figure(req.get("raw", {}))
        else:
            raise TypeError(f"make_figure() requires {len(req_params)} positional arguments; expected 0 or 1")

        fig = None
        if isinstance(result, Figure):
            fig = result
        elif isinstance(result, (tuple, list)):
            for item in result:
                if isinstance(item, Figure):
                    fig = item
                    break
        elif result is None and plt.get_fignums():
            fig = plt.gcf()

        if fig is None:
            raise TypeError(f"make_figure() returned {type(result).__name__}, expected matplotlib.figure.Figure")

        ensure_agg_canvas(fig)
        return fig
    finally:
        os.chdir(prev_cwd)
        if added_path and parent_str in sys.path:
            sys.path.remove(parent_str)


# ---------------------------------------------------------------------------
# REAL TRUETYPE GLYPH COVERAGE AUDIT & AUTOMATIC SYMBOL/CJK FONT FIX
# ---------------------------------------------------------------------------

def _font_charmap(font_path: str, cache: dict[str, set[int]]) -> set[int]:
    if font_path in cache:
        return cache[font_path]
    from matplotlib.ft2font import FT2Font  # type: ignore

    try:
        cmap = set(FT2Font(font_path).get_charmap().keys())
    except Exception:
        cmap = set()
    cache[font_path] = cmap
    return cmap


def _strip_mathtext_segments(text: str) -> str:
    """Remove $...$ mathtext segments (rendered by Matplotlib's bundled mathtext fontset)."""
    if text.count("$") < 2:
        return text
    return re.sub(r"\$[^$]+\$", "", text)


def ensure_glyph_coverage(fig: Any, req: dict[str, Any]) -> dict[str, Any]:
    """Audit EVERY visible Text artist against real FT2Font cmaps; reassign a safe .ttf fallback if any glyph is missing."""
    from matplotlib import font_manager  # type: ignore
    from matplotlib.font_manager import FontProperties  # type: ignore
    from matplotlib.text import Text  # type: ignore

    cmap_cache: dict[str, set[int]] = {}
    fmt = req["format"]
    prefer_ttf_only = fmt in ("PDF", "EPS") and int(req["font_type"]) == 42

    # Build ordered list of candidate installed fonts (avoid .ttc for PDF/EPS Type 42!)
    candidates: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    preferred_names: list[str] = []
    if req.get("font_family"):
        for part in str(req["font_family"]).split(","):
            p = part.strip().strip("'\"")
            if p:
                preferred_names.append(p.lower())
    priority_order = preferred_names + [
        "dejavu sans",
        "arial",
        "liberation sans",
        "noto sans",
        "noto sans cjk sc",
        "wenquanyi micro hei",
        "wenquanyi zen hei",
        "simhei",
        "microsoft yahei",
        "simsun",
    ]

    all_entries = list(font_manager.fontManager.ttflist)

    def _entry_rank(entry: Any) -> tuple[int, int, str]:
        fp = str(entry.fname)
        ext = Path(fp).suffix.lower()
        is_ttc = 1 if ext == ".ttc" else (0 if ext == ".ttf" else 2)
        name_l = entry.name.lower()
        try:
            p_idx = priority_order.index(name_l)
        except ValueError:
            p_idx = len(priority_order) + (0 if "sans" in name_l or "cjk" in name_l or "hei" in name_l else 1)
        weight_pen = 0 if str(entry.weight) in ("400", "normal", "regular") else 1
        style_pen = 0 if str(entry.style) == "normal" else 1
        return (is_ttc if prefer_ttf_only else 0, p_idx, f"{weight_pen}{style_pen}{name_l}")

    for entry in sorted(all_entries, key=_entry_rank):
        fp = str(entry.fname)
        if fp in seen_paths or not Path(fp).is_file():
            continue
        if prefer_ttf_only and Path(fp).suffix.lower() == ".ttc":
            continue
        seen_paths.add(fp)
        candidates.append((entry.name, fp))

    checked_texts = 0
    reassigned = 0
    unresolved: list[dict[str, Any]] = []

    for artist in fig.findobj(Text):
        if not artist.get_visible():
            continue
        raw_txt = artist.get_text()
        if not raw_txt or not raw_txt.strip():
            continue
        plain_txt = _strip_mathtext_segments(raw_txt)
        codepoints = {ord(ch) for ch in plain_txt if not ch.isspace()}
        if not codepoints:
            continue
        checked_texts += 1

        try:
            cur_fp = font_manager.findfont(artist.get_fontproperties(), fallback_to_default=True)
        except Exception:
            cur_fp = None

        cur_missing = set(codepoints)
        if cur_fp and Path(cur_fp).is_file():
            cur_is_bad_ttc = prefer_ttf_only and Path(cur_fp).suffix.lower() == ".ttc"
            cur_cmap = _font_charmap(cur_fp, cmap_cache)
            cur_missing = codepoints - cur_cmap
            if not cur_missing and not cur_is_bad_ttc:
                continue

        # Search for a single candidate font that covers 100% of required codepoints
        best_fp: str | None = None
        best_missing = cur_missing
        for _fname, fp in candidates:
            cm = _font_charmap(fp, cmap_cache)
            miss = codepoints - cm
            if not miss:
                best_fp = fp
                best_missing = set()
                break
            if len(miss) < len(best_missing):
                best_fp = fp
                best_missing = miss

        if best_fp and (len(best_missing) < len(cur_missing) or (prefer_ttf_only and cur_fp and cur_fp.lower().endswith(".ttc"))):
            orig_fp = artist.get_fontproperties()
            new_fp = FontProperties(
                fname=best_fp,
                size=orig_fp.get_size(),
                weight=orig_fp.get_weight(),
                style=orig_fp.get_style(),
            )
            artist.set_fontproperties(new_fp)
            reassigned += 1

        if best_missing:
            unresolved.append(
                {
                    "text_excerpt": raw_txt[:40],
                    "missing_chars": [f"{chr(cp)} (U+{cp:04X})" for cp in sorted(best_missing)],
                }
            )

    return {
        "checked_text_artists": checked_texts,
        "reassigned_for_glyph_coverage": reassigned,
        "missing_glyphs": unresolved,
        "all_glyphs_covered": len(unresolved) == 0,
    }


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

    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            for which_mode, kw_attr in (("major", "_major_tick_kw"), ("minor", "_minor_tick_kw")):
                kw = getattr(axis, kw_attr, None)
                cur_w = kw.get("width") if isinstance(kw, dict) else None
                if cur_w is not None:
                    nv = lift_scalar(cur_w)
                    if nv is not None and nv != float(cur_w):
                        axis.set_tick_params(which=which_mode, width=nv)
                elif min_lw_pt > 0.6:
                    axis.set_tick_params(which=which_mode, width=min_lw_pt)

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
    """Algebraically composite alpha < 1 across EVERY artist (including array-alpha Collections,
    ScalarMappables, RGBA images, legends, patches, lines, text boxes) onto opaque bg_hex."""
    from matplotlib.collections import Collection  # type: ignore
    from matplotlib.image import _ImageBase  # type: ignore
    from matplotlib.lines import Line2D  # type: ignore
    from matplotlib.patches import Patch  # type: ignore
    from matplotlib.text import Text  # type: ignore
    import matplotlib.colors as mcolors  # type: ignore
    import numpy as np  # type: ignore

    bg_rgb = np.array(mcolors.to_rgb(bg_hex), dtype=float)
    flattened = 0

    def _set_opaque_alpha(artist_obj: Any) -> None:
        # Reset array-backed _alpha before setting scalar 1.0 to avoid Matplotlib's `if alpha != self._alpha` ValueError
        if isinstance(getattr(artist_obj, "_alpha", None), (np.ndarray, list, tuple)):
            artist_obj._alpha = None
        artist_obj.set_alpha(1.0)

    def _is_low_alpha(val: Any) -> bool:
        if val is None:
            return False
        if isinstance(val, (int, float)):
            return float(val) < 0.999
        arr = np.asarray(val, dtype=float)
        return bool(arr.size > 0 and np.any(arr < 0.999))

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

    fig.canvas.draw()
    fig.patch.set_alpha(1.0)
    fig.patch.set_facecolor(bg_hex)

    for artist in fig.findobj():
        a = artist.get_alpha()
        a_is_array = isinstance(a, np.ndarray) or isinstance(a, (list, tuple))
        a_scalar = None if a_is_array else (float(a) if a is not None else None)
        low_a = _is_low_alpha(a)

        if isinstance(artist, Patch):
            fc = artist.get_facecolor()
            ec = artist.get_edgecolor()
            need_fc = low_a or (isinstance(fc, (tuple, list, np.ndarray)) and len(fc) == 4 and 0.001 < float(fc[3]) < 0.999)
            need_ec = low_a or (isinstance(ec, (tuple, list, np.ndarray)) and len(ec) == 4 and 0.001 < float(ec[3]) < 0.999)
            if low_a:
                _set_opaque_alpha(artist)
            if need_fc:
                nf = blend_rgba(fc, a_scalar)
                artist.set_facecolor(nf if nf[3] > 0 else "none")
            if need_ec:
                ne = blend_rgba(ec, a_scalar)
                artist.set_edgecolor(ne if ne[3] > 0 else "none")
        elif isinstance(artist, Line2D):
            c_val = artist.get_color()
            try:
                c_rgba = mcolors.to_rgba(c_val)
            except Exception:
                c_rgba = (0.0, 0.0, 0.0, 1.0)
            if low_a or (0.001 < c_rgba[3] < 0.999):
                nc = blend_rgba(c_rgba, a_scalar)
                _set_opaque_alpha(artist)
                artist.set_color(nc[:3])
        elif isinstance(artist, Collection):
            fcs = artist.get_facecolors()
            ecs = artist.get_edgecolors()
            # Resolve ScalarMappable array colors into explicit RGBA before disabling array-based color mapping
            if (fcs is None or len(fcs) == 0) and artist.get_array() is not None:
                try:
                    fcs = artist.to_rgba(artist.get_array(), alpha=a)
                except Exception:
                    fcs = None
            alpha_arr = np.asarray(a, dtype=float).ravel() if a_is_array else None
            if low_a:
                _set_opaque_alpha(artist)
            if fcs is not None and len(fcs) > 0:
                new_fcs = []
                for idx, c in enumerate(fcs):
                    ai = float(alpha_arr[idx % len(alpha_arr)]) if (alpha_arr is not None and len(alpha_arr) > 0) else a_scalar
                    new_fcs.append(blend_rgba(c, ai))
                if artist.get_array() is not None and (low_a or any(float(c[3]) < 0.999 for c in fcs)):
                    artist.set_array(None)
                artist.set_facecolors(new_fcs)
            if ecs is not None and len(ecs) > 0:
                new_ecs = []
                for idx, c in enumerate(ecs):
                    ai = float(alpha_arr[idx % len(alpha_arr)]) if (alpha_arr is not None and len(alpha_arr) > 0) else a_scalar
                    new_ecs.append(blend_rgba(c, ai))
                artist.set_edgecolors(new_ecs)
        elif isinstance(artist, _ImageBase):
            arr = artist.get_array()
            if arr is not None and hasattr(arr, "ndim") and arr.ndim == 3 and arr.shape[2] == 4:
                arr_f = np.asarray(arr, dtype=float)
                scale = 255.0 if arr_f.max() > 1.0 else 1.0
                rgb = arr_f[..., :3] / scale
                al = (arr_f[..., 3:4] / scale) * (a_scalar if a_scalar is not None else 1.0)
                comp = al * rgb + (1.0 - al) * bg_rgb.reshape(1, 1, 3)
                artist.set_data(np.clip(comp, 0.0, 1.0))
                _set_opaque_alpha(artist)
                flattened += 1
            elif low_a:
                _set_opaque_alpha(artist)
                flattened += 1
        elif isinstance(artist, Text):
            if low_a:
                nc = blend_rgba(artist.get_color(), a_scalar)
                _set_opaque_alpha(artist)
                artist.set_color(nc[:3])
            bp = artist.get_bbox_patch()
            if bp is not None:
                ba = bp.get_alpha()
                bfc = bp.get_facecolor()
                if _is_low_alpha(ba) or (isinstance(bfc, (tuple, list, np.ndarray)) and len(bfc) == 4 and 0.001 < float(bfc[3]) < 0.999):
                    nf = blend_rgba(bfc, float(ba) if isinstance(ba, (int, float)) else None)
                    bp.set_alpha(1.0)
                    bp.set_facecolor(nf[:3])

    return flattened


def convert_figure_to_grayscale(fig: Any) -> int:
    """Convert all Matplotlib artists to true Rec.709 grayscale so PDF/EPS output contains zero RGB ops."""
    from matplotlib.collections import Collection  # type: ignore
    from matplotlib.image import _ImageBase  # type: ignore
    from matplotlib.lines import Line2D  # type: ignore
    from matplotlib.patches import Patch  # type: ignore
    from matplotlib.text import Text  # type: ignore
    import matplotlib.colors as mcolors  # type: ignore
    import numpy as np  # type: ignore

    converted = 0

    def to_gray_rgba(c: Any) -> tuple[float, float, float, float]:
        nonlocal converted
        r, g, b, a = mcolors.to_rgba(c)
        if abs(r - g) > 1e-4 or abs(g - b) > 1e-4:
            converted += 1
        y = float(np.clip(0.2126 * r + 0.7152 * g + 0.0722 * b, 0.0, 1.0))
        return (y, y, y, a)

    fig.canvas.draw()
    fig.patch.set_facecolor(to_gray_rgba(fig.patch.get_facecolor()))
    for artist in fig.findobj():
        if isinstance(artist, Patch):
            fc = artist.get_facecolor()
            ec = artist.get_edgecolor()
            if isinstance(fc, (tuple, list, np.ndarray)) and len(fc) == 4 and float(fc[3]) > 0:
                artist.set_facecolor(to_gray_rgba(fc))
            if isinstance(ec, (tuple, list, np.ndarray)) and len(ec) == 4 and float(ec[3]) > 0:
                artist.set_edgecolor(to_gray_rgba(ec))
        elif isinstance(artist, Line2D):
            try:
                g = to_gray_rgba(artist.get_color())
                artist.set_color(g[:3])
            except Exception:
                pass
        elif isinstance(artist, Collection):
            if artist.get_array() is not None:
                artist.set_cmap("gray")
                converted += 1
            fcs = artist.get_facecolors()
            if fcs is not None and len(fcs) > 0:
                artist.set_facecolors([to_gray_rgba(c) for c in fcs])
            ecs = artist.get_edgecolors()
            if ecs is not None and len(ecs) > 0:
                artist.set_edgecolors([to_gray_rgba(c) for c in ecs])
        elif isinstance(artist, _ImageBase):
            arr = artist.get_array()
            if arr is not None and hasattr(arr, "ndim") and arr.ndim == 3 and arr.shape[2] >= 3:
                arr_f = np.asarray(arr, dtype=float)
                scale = 255.0 if arr_f.max() > 1.0 else 1.0
                rgb = arr_f[..., :3] / scale
                lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
                artist.set_data(np.clip(lum, 0.0, 1.0))
                artist.set_cmap("gray")
                converted += 1
            else:
                artist.set_cmap("gray")
                converted += 1
        elif isinstance(artist, Text):
            try:
                g = to_gray_rgba(artist.get_color())
                artist.set_color(g[:3])
            except Exception:
                pass
    return converted


def ensure_exact_size_without_clipping(fig: Any, req: dict[str, Any]) -> dict[str, Any]:
    """Lock exact target physical size (with proportional fallback & max bounds) and reflow margins if overflowing."""
    cur_w_in, cur_h_in = [float(x) for x in fig.get_size_inches()]
    aspect = cur_h_in / max(cur_w_in, 1e-6)

    w_mm = req["width_mm"]
    h_mm = req["height_mm"]
    max_w_mm = req.get("max_width_mm")
    max_h_mm = req.get("max_height_mm")

    if w_mm is not None and h_mm is not None:
        target_w_in = w_mm / MM_PER_INCH
        target_h_in = h_mm / MM_PER_INCH
    elif w_mm is not None:
        target_w_in = w_mm / MM_PER_INCH
        target_h_in = target_w_in * aspect
        if max_h_mm is not None and target_h_in > (max_h_mm / MM_PER_INCH):
            target_h_in = max_h_mm / MM_PER_INCH
    elif h_mm is not None:
        target_h_in = h_mm / MM_PER_INCH
        target_w_in = target_h_in / max(aspect, 1e-6)
        if max_w_mm is not None and target_w_in > (max_w_mm / MM_PER_INCH):
            target_w_in = max_w_mm / MM_PER_INCH
    else:
        target_w_in, target_h_in = cur_w_in, cur_h_in
        if max_w_mm is not None and target_w_in > (max_w_mm / MM_PER_INCH):
            s = (max_w_mm / MM_PER_INCH) / target_w_in
            target_w_in *= s
            target_h_in *= s
        if max_h_mm is not None and target_h_in > (max_h_mm / MM_PER_INCH):
            s = (max_h_mm / MM_PER_INCH) / target_h_in
            target_w_in *= s
            target_h_in *= s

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

    # Detach active layout engine ONLY if current layout actually overflows
    if max(ov0) > 0.004:
        le = fig.get_layout_engine() if hasattr(fig, "get_layout_engine") else None
        if le is not None:
            try:
                le.execute(fig)
            except Exception:
                pass
            ov_le = measure_overflow()
            if max(ov_le) > 0.004:
                fig.set_layout_engine(None)
                reflow_actions.append("detached_layout_engine_for_reflow")
                ov1 = ov_le
            else:
                ov1 = ov_le
        else:
            try:
                fig.tight_layout(pad=0.5)
                reflow_actions.append("tight_layout(pad=0.5)")
            except Exception:
                pass
            ov1 = measure_overflow()
    else:
        ov1 = ov0

    cur_ov = ov1
    for step in range(4):
        if max(cur_ov) <= 0.004 or not fig.axes:
            break
        if hasattr(fig, "get_layout_engine") and fig.get_layout_engine() is not None:
            fig.set_layout_engine(None)
            reflow_actions.append("detached_layout_engine")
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
        if to > 0 and getattr(fig, "_suptitle", None) is not None:
            st = fig._suptitle
            st_x, st_y = st.get_position()
            st.set_position((st_x, min(st_y, 0.965)))
        for txt in getattr(fig, "texts", []):
            tx, ty = txt.get_position()
            nx = min(max(tx, 0.025), 0.975)
            ny = min(max(ty, 0.025), 0.975)
            if (nx, ny) != (tx, ty):
                txt.set_position((nx, ny))
        reflow_actions.append(f"affine_axes_inset_pass_{step + 1}")
        cur_ov = measure_overflow()

    fig.set_size_inches(target_w_in, target_h_in, forward=True)
    final_ov = measure_overflow()

    return {
        "target_size_in": [round(target_w_in, 4), round(target_h_in, 4)],
        "target_size_mm": [round(target_w_in * MM_PER_INCH, 2), round(target_h_in * MM_PER_INCH, 2)],
        "initial_overflow_frac": [round(v, 4) for v in ov0],
        "final_overflow_frac": [round(v, 4) for v in final_ov],
        "edge_clipping_detected": max(final_ov) > 0.018,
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
                ndim = int(len(arr.shape))
                interp = str(im.get_interpolation() or "nearest").lower()
                # Small discrete 2D numeric matrices (e.g. 10x10 correlation heatmaps) are data cells, not micrographs
                is_discrete_heatmap = (ndim == 2 and max(arr_h, arr_w) <= 32 and interp in ("nearest", "none", "antialiased"))
                out.append(
                    {
                        "axes_index": idx,
                        "image_index": im_i,
                        "native_array_px": [arr_w, arr_h],
                        "ndim": ndim,
                        "is_discrete_data_heatmap": is_discrete_heatmap,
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

    reapply_export_rcparams(req)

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
        # If file exceeds max_file_size_mb and compression wasn't explicitly locked, try lossless deflate
        max_mb = req.get("max_file_size_mb")
        if (
            max_mb is not None
            and not req.get("compression_explicit")
            and req["pil_compression"] != "tiff_adobe_deflate"
            and (out_path.stat().st_size / (1024 * 1024)) > max_mb
        ):
            tmp_def = out_path.with_suffix(".deflate_tmp.tif")
            im.save(tmp_def, format="TIFF", compression="tiff_adobe_deflate", dpi=(float(dpi), float(dpi)))
            if tmp_def.stat().st_size < out_path.stat().st_size:
                tmp_def.replace(out_path)
                req["compression"] = "deflate"
                export_notes["compression_auto_optimized"] = "tiff_adobe_deflate"
            else:
                tmp_def.unlink(missing_ok=True)
        return export_notes

    if fmt == "PDF":
        fig.savefig(
            out_path,
            format="pdf",
            dpi=dpi,
            facecolor="none" if use_alpha else bg,
            transparent=use_alpha,
        )
        if req.get("color_mode") in ("CMYK", "L"):
            gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")
            if req["color_mode"] == "CMYK":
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
                        tmp_cmyk.unlink(missing_ok=True)
                        export_notes["cmyk_warning"] = f"Ghostscript CMYK conversion failed: {res.stderr[:200]}"
                else:
                    export_notes["cmyk_warning"] = "Ghostscript unavailable in container; PDF exported in Matplotlib native RGB."
            elif req["color_mode"] == "L" and gs_bin:
                tmp_gray = out_path.with_suffix(".gray_tmp.pdf")
                res = subprocess.run(
                    [
                        gs_bin,
                        "-dSAFER",
                        "-dBATCH",
                        "-dNOPAUSE",
                        "-sDEVICE=pdfwrite",
                        "-sProcessColorModel=DeviceGray",
                        "-sColorConversionStrategy=Gray",
                        "-dAutoRotatePages=/None",
                        f"-sOutputFile={tmp_gray}",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0 and tmp_gray.is_file() and tmp_gray.stat().st_size > 100:
                    tmp_gray.replace(out_path)
                    export_notes["ghostscript_used"] = True
                    export_notes["gray_method"] = "ghostscript_DeviceGray"
                else:
                    tmp_gray.unlink(missing_ok=True)
        return export_notes

    if fmt == "EPS":
        fig.savefig(
            out_path,
            format="eps",
            dpi=dpi,
            facecolor=bg,
        )
        if req.get("color_mode") == "CMYK":
            gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")
            if gs_bin:
                tmp_eps = out_path.with_suffix(".cmyk_tmp.eps")
                res = subprocess.run(
                    [
                        gs_bin,
                        "-dSAFER",
                        "-dBATCH",
                        "-dNOPAUSE",
                        "-dEPSCrop",
                        "-sDEVICE=eps2write",
                        "-sProcessColorModel=DeviceCMYK",
                        "-sColorConversionStrategy=CMYK",
                        f"-sOutputFile={tmp_eps}",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0 and tmp_eps.is_file() and tmp_eps.stat().st_size > 100:
                    tmp_eps.replace(out_path)
                    export_notes["ghostscript_used"] = True
                    export_notes["cmyk_method"] = "ghostscript_eps2write_DeviceCMYK"
                else:
                    tmp_eps.unlink(missing_ok=True)
                    export_notes["cmyk_warning"] = f"Ghostscript EPS CMYK conversion failed: {res.stderr[:200]}"
            else:
                export_notes["cmyk_warning"] = "Ghostscript unavailable in container; EPS exported in Matplotlib native RGB."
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
            res_unit = int(tags.get(296, 2))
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
            info["compression"] = (
                TIFF_TAG_259_NAME.get(int(comp_code), str(comp_code))
                if comp_code is not None
                else im.info.get("compression")
            )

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
    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-4096:]:
        info["error"] = "Invalid PDF header or missing %%EOF"
        return info

    info["readable"] = True
    info["format"] = "PDF"
    ver_m = re.match(rb"%PDF-(\d+\.\d+)", raw[:20])
    info["pdf_version"] = ver_m.group(1).decode("ascii") if ver_m else None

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

    base_fonts = sorted({m.decode("latin1") for m in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", raw)})
    font_subtypes = sorted(
        {m.decode("latin1") for m in re.findall(rb"/Subtype\s*/(TrueType|Type0|Type1|Type3|CIDFontType2|CIDFontType0)\b", raw)}
    )
    embedded_font_streams = len(re.findall(rb"/FontFile[23]?\s+\d+\s+\d+\s+R", raw))

    # Cross-check fonts with pdffonts if available (handles PDF 1.5+ compressed /ObjStm)
    pdffonts_bin = shutil.which("pdffonts")
    if pdffonts_bin:
        res = subprocess.run([pdffonts_bin, str(path)], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout:
            info["tools_used"].append("pdffonts")
            lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
            if len(lines) > 2:
                pf_names: list[str] = []
                pf_types: list[str] = []
                pf_emb_all = True
                for ln in lines[2:]:
                    parts = ln.split()
                    if len(parts) >= 5:
                        pf_names.append(parts[0])
                        pf_types.append(parts[1])
                        if "no" in parts[2:6] and "yes" not in parts[2:6]:
                            pf_emb_all = False
                if pf_names:
                    base_fonts = sorted(set(base_fonts) | set(pf_names))
                if pf_types:
                    font_subtypes = sorted(set(font_subtypes) | set(pf_types))
                if pf_names and pf_emb_all:
                    embedded_font_streams = max(embedded_font_streams, len(pf_names))

    # Also cross-check MediaBox & page count via pypdf or PyMuPDF if available
    if importlib.util.find_spec("pypdf") is not None:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            if reader.pages:
                mb = reader.pages[0].mediabox
                w_pt = float(mb.width)
                h_pt = float(mb.height)
                info["width_pt"] = round(w_pt, 3)
                info["height_pt"] = round(h_pt, 3)
                info["width_mm"] = round(w_pt * MM_PER_PT, 2)
                info["height_mm"] = round(h_pt * MM_PER_PT, 2)
                info["page_count"] = len(reader.pages)
                info["tools_used"].append("pypdf_reader")
        except Exception:
            pass

    info["base_fonts"] = base_fonts
    info["font_subtypes"] = font_subtypes
    info["embedded_font_streams"] = embedded_font_streams
    info["has_type3_fonts"] = any(t.lower().replace(" ", "") == "type3" for t in font_subtypes)
    info["fonts_embedded"] = (embedded_font_streams > 0) or (len(base_fonts) == 0 and info["has_type3_fonts"])

    ca_vals = [float(x) for x in re.findall(rb"/(?:ca|CA)\s+(0?\.\d+)", raw)]
    has_smask = bool(re.search(rb"/SMask\s+\d+", raw))
    has_trans_group = bool(re.search(rb"/S\s*/Transparency\b", raw))
    info["has_transparency"] = any(v < 0.999 for v in ca_vals) or has_smask or has_trans_group
    info["alpha_values_below_1"] = sorted({round(v, 3) for v in ca_vals if v < 0.999})
    info["embedded_image_xobjects"] = len(re.findall(rb"/Subtype\s*/Image\b", raw))

    vec_ops = 0
    text_ops = 0
    stroke_widths: list[float] = []
    color_ops: set[str] = set()

    if b"/DeviceCMYK" in raw:
        color_ops.add("CMYK")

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
        # Detect RGB ops, but classify (r == g == b) grayscale triplets cleanly
        for rgb_m in re.finditer(r"(\d*\.?\d+)\s+(\d*\.?\d+)\s+(\d*\.?\d+)\s+(?:RG|rg)\b", txt):
            r, g, b = float(rgb_m.group(1)), float(rgb_m.group(2)), float(rgb_m.group(3))
            if abs(r - g) < 1e-4 and abs(g - b) < 1e-4:
                color_ops.add("GRAY")
            else:
                color_ops.add("RGB")
        if re.search(r"(?:\d*\.?\d+\s+){4}(?:K|k|SCN|scn|SC|sc)\b", txt):
            color_ops.add("CMYK")
        if re.search(r"(?:^|\s)\d*\.?\d+\s+(?:G|g)\b", txt):
            color_ops.add("GRAY")

    info["vector_ops_count"] = vec_ops
    info["text_ops_count"] = text_ops
    info["has_vector_primitives"] = vec_ops >= 4
    info["min_stream_linewidth_pt"] = round(min(stroke_widths), 4) if stroke_widths else None
    info["detected_color_spaces"] = sorted(color_ops)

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
    tail_chunk = raw_txt[-4096:]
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

    vec_ops = len(re.findall(r"\b(?:moveto|lineto|curveto|stroke|fill|setlinewidth|rlineto|rmoveto|m|l|c)\b", raw_txt))
    sws = [float(x) for x in re.findall(r"(?:^|\s)(\d*\.?\d+)\s+setlinewidth\b", raw_txt) if float(x) > 0]
    info["vector_ops_count"] = vec_ops
    info["has_vector_primitives"] = vec_ops >= 4
    info["min_stream_linewidth_pt"] = round(min(sws), 4) if sws else None

    cspaces: set[str] = set()
    for rgb_m in re.finditer(r"(\d*\.?\d+)\s+(\d*\.?\d+)\s+(\d*\.?\d+)\s+setrgbcolor\b", raw_txt):
        r, g, b = float(rgb_m.group(1)), float(rgb_m.group(2)), float(rgb_m.group(3))
        if abs(r - g) < 1e-4 and abs(g - b) < 1e-4:
            cspaces.add("GRAY")
        else:
            cspaces.add("RGB")
    if "setcmykcolor" in raw_txt or "/DeviceCMYK" in raw_txt:
        cspaces.add("CMYK")
    if "setgray" in raw_txt:
        cspaces.add("GRAY")
    info["detected_color_spaces"] = sorted(cspaces)
    info["has_transparency"] = False

    gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")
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
    glyph_audit: dict[str, Any],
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
    is_readable = bool(disk.get("readable")) and not bool(disk.get("is_blank", False))
    checks["file_readable"] = {
        "required": True,
        "measured": is_readable,
        "pass": is_readable,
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
    if req["width_mm"] is not None or req["height_mm"] is not None or req["max_width_mm"] is not None or req["max_height_mm"] is not None:
        tol = req["size_tolerance_mm"]
        mw = disk.get("width_mm")
        mh = disk.get("height_mm")
        w_ok = True
        h_ok = True
        if req["width_mm"] is not None:
            w_ok = mw is not None and abs(mw - req["width_mm"]) <= tol
        elif req["max_width_mm"] is not None:
            w_ok = mw is not None and mw <= (req["max_width_mm"] + tol)
        if req["height_mm"] is not None:
            h_ok = mh is not None and abs(mh - req["height_mm"]) <= tol
        elif req["max_height_mm"] is not None:
            h_ok = mh is not None and mh <= (req["max_height_mm"] + tol)

        req_size_obj: dict[str, Any] = {"tolerance_mm": tol}
        if req["width_mm"] is not None:
            req_size_obj["width_mm"] = round(req["width_mm"], 2)
        if req["height_mm"] is not None:
            req_size_obj["height_mm"] = round(req["height_mm"], 2)
        if req["max_width_mm"] is not None:
            req_size_obj["max_width_mm"] = round(req["max_width_mm"], 2)
        if req["max_height_mm"] is not None:
            req_size_obj["max_height_mm"] = round(req["max_height_mm"], 2)

        checks["physical_size_mm"] = {
            "required": req_size_obj,
            "measured": {"width_mm": mw, "height_mm": mh},
            "pass": bool(w_ok and h_ok),
            "method": disk["tools_used"][0],
        }

    # 4. Edge clipping / canvas completeness
    no_clip = not bool(size_audit["edge_clipping_detected"])
    checks["no_edge_clipping"] = {
        "required": True,
        "measured": no_clip,
        "pass": no_clip,
        "method": "matplotlib_tightbbox_audit",
        "final_overflow_frac": size_audit["final_overflow_frac"],
        "reflow_actions": size_audit["reflow_actions"],
    }

    # 5. Glyph & special symbol coverage
    checks["glyph_coverage"] = {
        "required": True,
        "measured": bool(glyph_audit["all_glyphs_covered"]),
        "pass": bool(glyph_audit["all_glyphs_covered"]),
        "method": "ft2font_cmap_audit",
        "checked_text_artists": glyph_audit["checked_text_artists"],
        "reassigned_for_glyph_coverage": glyph_audit["reassigned_for_glyph_coverage"],
        "missing_glyphs": glyph_audit["missing_glyphs"],
    }

    # 6. Format-specific technical checks
    if fmt == "TIFF":
        if req["dpi_required"]:
            dx, dy = disk.get("dpi_x"), disk.get("dpi_y")
            if dx is not None and dy is not None:
                if req.get("dpi_is_minimum"):
                    dpi_ok = dx >= (req["dpi"] - 1.0) and dy >= (req["dpi"] - 1.0)
                else:
                    dpi_ok = abs(dx - req["dpi"]) <= 1.0 and abs(dy - req["dpi"]) <= 1.0
                measured_dpi = round(min(dx, dy), 2)
            else:
                dpi_ok = False
                measured_dpi = None
            checks["dpi"] = {
                "required": req["dpi"],
                "measured": measured_dpi,
                "measured_xy": {"x": dx, "y": dy},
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
        has_alpha = bool(disk.get("has_alpha_channel"))
        checks["transparency"] = {
            "required": req["allow_transparency"],
            "measured": has_alpha,
            "pass": True if req["allow_transparency"] else (not has_alpha),
            "method": "pil_band_inspection",
            "detail": f"allow_transparency={req['allow_transparency']}, has_alpha_channel={has_alpha}",
        }
    else:
        if req["preserve_vector"]:
            has_vec = bool(disk.get("has_vector_primitives"))
            checks["vector_preserved"] = {
                "required": True,
                "measured": has_vec,
                "vector_ops_count": disk.get("vector_ops_count"),
                "pass": has_vec,
                "method": disk["tools_used"][0],
            }
        if req["embed_fonts"]:
            ft_ok = not (req["font_type"] == 42 and bool(disk.get("has_type3_fonts")))
            emb_ok = bool(disk.get("fonts_embedded")) and ft_ok
            checks["font_embedding"] = {
                "required": True,
                "required_font_type": req["font_type"],
                "measured": emb_ok,
                "fonts_embedded": disk.get("fonts_embedded"),
                "font_subtypes_or_types": disk.get("font_subtypes") or disk.get("font_types"),
                "has_type3_fonts": disk.get("has_type3_fonts"),
                "pass": emb_ok,
                "method": disk["tools_used"][0],
            }
        if not req["allow_transparency"]:
            has_tr = bool(disk.get("has_transparency"))
            checks["transparency"] = {
                "required": False,
                "measured": has_tr,
                "flattened_artists_count": flattened_count,
                "pass": not has_tr,
                "method": disk["tools_used"][0],
            }
        if req["color_mode"]:
            det_cs = disk.get("detected_color_spaces") or []
            if req["color_mode"] == "CMYK":
                cs_ok = ("CMYK" in det_cs) and ("RGB" not in det_cs)
            elif req["color_mode"] == "L":
                cs_ok = ("GRAY" in det_cs) and ("RGB" not in det_cs) and ("CMYK" not in det_cs)
            else:
                cs_ok = ("RGB" in det_cs) or ("GRAY" in det_cs)
            checks["color_mode"] = {
                "required": req["color_mode"],
                "measured": det_cs,
                "pass": bool(cs_ok),
                "method": disk["tools_used"][0],
                "detail": export_notes.get("cmyk_warning") or "",
            }

    # 7. Minimum linewidth (pt)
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

    # 8. Max file size (MB)
    if req["max_file_size_mb"] is not None:
        checks["file_size_mb"] = {
            "required": req["max_file_size_mb"],
            "measured": file_mb,
            "pass": file_mb <= req["max_file_size_mb"],
            "method": "os_stat_filesize",
        }

    # 9. Embedded raster native PPI audit (flags real low-res photos/micrographs, never small 2D numeric heatmaps)
    photo_rasters = [
        r for r in embedded_rasters
        if (not r.get("is_discrete_data_heatmap")) or (req.get("min_embedded_dpi") is not None)
    ]
    if photo_rasters:
        min_ppi = float(min(min(r["effective_native_ppi"]) for r in photo_rasters))
        req_ppi = float(req["min_embedded_dpi"] if req.get("min_embedded_dpi") is not None else req["dpi"])
        checks["embedded_raster_native_ppi"] = {
            "required": req_ppi,
            "measured": round(min_ppi, 1),
            "images": photo_rasters,
            "pass": bool(min_ppi >= req_ppi * 0.95),
            "method": "matplotlib_axesimage_native_array_audit",
            "detail": "True native effective PPI computed from source array pixels / display inches (never upscaled or header-faked).",
        }

    passed = sum(1 for c in checks.values() if c["pass"])
    total = len(checks)
    all_pass = passed == total

    tools_executed = sorted(
        set(disk.get("tools_used", []) + ["matplotlib_tightbbox_audit", "ft2font_cmap_audit", "os_stat_filesize"])
    )
    return {
        "schema_version": "1.1",
        "file_name": out_path.name,
        "file_path": str(out_path.resolve()),
        "format": fmt,
        "file_size_bytes": file_bytes,
        "file_size_mb": file_mb,
        "file_sha256": file_sha,
        "all_pass": all_pass,
        "summary": {"passed": passed, "failed": total - passed, "total": total},
        "checks": checks,
        "embedded_rasters_audit": embedded_rasters,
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
                "Exported directly from matplotlib artists at target DPI; no low-resolution header-DPI spoofing or synthetic upscaling was performed."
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
    fig = load_figure_from_script(script_path, req)
    reapply_export_rcparams(req)

    glyph_audit = ensure_glyph_coverage(fig, req)
    size_audit = ensure_exact_size_without_clipping(fig, req)

    lw_audit = None
    if req["min_linewidth_pt"] is not None:
        lw_audit = enforce_min_linewidth(fig, req["min_linewidth_pt"])

    flattened_count = 0
    if not req["allow_transparency"]:
        flattened_count = flatten_figure_transparency(fig, req["background_color"])

    if req["format"] in ("PDF", "EPS") and req.get("color_mode") == "L":
        convert_figure_to_grayscale(fig)

    fig.canvas.draw()
    if req["min_linewidth_pt"] is not None:
        lw_audit = enforce_min_linewidth(fig, req["min_linewidth_pt"])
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
        glyph_audit=glyph_audit,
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
