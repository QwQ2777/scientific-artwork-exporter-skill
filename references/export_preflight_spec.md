# Publication-Grade Artwork Export & Real-File Preflight Reference (S06)

This document details exact format specifications, measurement formulas, and
integrity guardrails implemented by `scripts/export_artwork.py` and verified by
`scripts/preflight_check.py`.

---

## 1. Flexible Requirements Parsing (`<requirements.json>`)

Real journal and test-case JSON configs may name identical requirements slightly
differently. `export_artwork.py` normalizes all standard schemas:

- **Target filename & format**: `file_name` / `filename` / `output_file`;
  `format` inferred from extension if omitted (`tif`/`tiff` → `TIFF`, `pdf` → `PDF`, `eps` → `EPS`).
- **Physical dimensions**:
  - Millimeters: `width_mm` & `height_mm`, `size_mm: [w, h]`, `physical_size_mm: {width, height}`, `dimensions.width_mm`.
  - Centimeters: `width_cm` & `height_cm` (`× 10` → mm).
  - Inches: `width_in` & `height_in`, `figsize_in: [w, h]` (`× 25.4` → mm).
  - Tolerance: default `±0.5 mm` (or config `size_tolerance_mm`).
- **Resolution (DPI)**: `dpi`, `resolution_dpi`, `min_dpi`, `target_dpi`.
- **Color space**: `color_mode`, `color_space`, `colorspace` (`RGB`, `CMYK`, `L`/`GRAY`/`GRAYSCALE`, `RGBA`).
- **Compression (TIFF)**: `compression` (`lzw` → `tiff_lzw`, `deflate`/`zip` → `tiff_adobe_deflate`, `packbits`, `none`/`raw`/`uncompressed` → `raw`).
- **Fonts & Vectors (PDF/EPS)**: `embed_fonts` (bool), `font_type` / `pdf_fonttype` / `ps_fonttype` (`42` TrueType vs `3`), `font_family`, `preserve_vector` / `vector_required` (bool).
- **Transparency**: `allow_transparency` (bool), `flatten_transparency` (bool), `transparent_background` (bool), `background_color` (default `#FFFFFF`).
- **Linewidth & File Size**: `min_linewidth_pt` / `min_line_width_pt`, `max_file_size_mb` / `max_size_mb` / `max_file_size_bytes`.

---

## 2. Exact Physical Size Without Edge Clipping

1. Set `fig.set_size_inches(req_w_in, req_h_in, forward=True)`.
2. Draw onto the Agg canvas and measure `tight = fig.get_tightbbox(renderer)` in inches.
3. Edge clipping exists if `tight.x0 < 0`, `tight.y0 < 0`, `tight.x1 > req_w_in`, or `tight.y1 > req_h_in`.
4. Remediation order (preserving exact canvas dimensions and all scientific data):
   - Step A: Attempt `fig.tight_layout(pad=0.5)` (when compatible with existing axes/layout engine) and re-measure.
   - Step B: If overflow remains (e.g., external legends or long tick labels), compute exact fractional overflow `(left_over, right_over, bot_over, top_over)` and apply a clean affine shrink/shift to every `Axes` position `[x, y, w, h]` inside `[pad, 1 - pad]` while keeping `fig.set_size_inches(req_w_in, req_h_in)` unchanged.
5. Never pass `bbox_inches="tight"` when exact physical dimensions are specified.

---

## 3. Real On-Disk Readback Specifications

### TIFF Readback (Pillow + TIFF IFD Tags)
- Open saved file from disk and force full pixel decode (`img.load()`).
- Read TIFF tags: `256` (`ImageWidth`), `257` (`ImageLength`), `282` (`XResolution`), `283` (`YResolution`), `296` (`ResolutionUnit`: `2`=inch, `3`=cm), `259` (`Compression`: `1`=none, `5`=lzw, `8`/`32946`=deflate, `32773`=packbits).
- Compute true DPI (`dpi = res` if unit=2; `dpi = res * 2.54` if unit=3) and true physical size `mm = (px / dpi) * 25.4`.
- Confirm `img.mode` (`RGB`, `CMYK`, `L`, `RGBA`) and zero unwanted alpha channel.

### PDF Readback (Binary + FlateDecode Stream Inspector)
- Verify `%PDF-` header and `%%EOF` trailer.
- Parse `/MediaBox [x0 y0 x1 y1]` in points → `w_mm = (x1 - x0) * 25.4 / 72`, `h_mm = (y1 - y0) * 25.4 / 72`.
- Inspect `/Font` objects: extract `/BaseFont`, `/Subtype` (`/TrueType`, `/Type0`, `/Type1`, `/Type3`), and `/FontFile` / `/FontFile2` / `/FontFile3` (embedded font stream presence).
- Decompress FlateDecode content streams to measure vector path operator counts, text blocks (`BT`/`ET`), minimum stroke width (`<num> w`), embedded `/Subtype /Image` XObjects, and transparency states (`/ca < 1`, `/CA < 1`, `/SMask`).

### EPS Readback (PostScript DSC & Operator Inspector)
- Verify `%!PS-Adobe-` + `EPSF` header and clean PostScript trailer (`%%EOF` / `showpage` / `%%Trailer`).
- Parse `%%HiResBoundingBox:` (fallback `%%BoundingBox:`) in PostScript points → `mm = pt * 25.4 / 72`.
- Inspect `%%BeginFont` / `%%BeginResource: font` / `/FontType` (`42` TrueType vs `3`).
- Measure vector drawing operators (`moveto`, `lineto`, `curveto`, `stroke`, `fill`), minimum `setlinewidth`, and color operators (`setrgbcolor`, `setcmykcolor`, `setgray`).

---

## 4. Honesty & Anti-Fabrication Rules

1. **No fake high-res detail**: Rasterize natively from Matplotlib vector artists at target `dpi`. For any embedded bitmap (`AxesImage`), report actual native effective PPI honestly; never rewrite DPI tags or upscale low-res rasters and claim native detail was restored.
2. **No unverified external software claims**: Explicitly separate actually executed validators (`PIL`, PDF stream parser, PostScript parser, optional `gs`/`pdftoppm`) from untested third-party desktop applications (`Adobe Illustrator`, `Adobe Acrobat`, `Photoshop`).
