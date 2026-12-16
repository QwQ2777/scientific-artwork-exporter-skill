# Synthetic Export & Preflight Walkthrough (Illustrative Example Only)

> **Disclaimer**: `sample_plot.py` and the requirement JSON files in this folder are **minimal synthetic examples** for offline testing and usage illustration only—not official evaluation data.

## 1. Export TIFF (300 DPI, RGB, LZW, Exact 120 × 62 mm, Min Linewidth 0.5 pt)

```bash
python3 ../../scripts/export_artwork.py \
  req_tiff_rgb_lzw.json \
  sample_plot.py \
  /tmp/s06_out_tiff \
  --strict
```

## 2. Export Vector PDF (Type 42 Embedded Fonts, Opaque Vector Flattening, Exact 170 × 75 mm)

```bash
python3 ../../scripts/export_artwork.py \
  req_pdf_vector.json \
  sample_plot.py \
  /tmp/s06_out_pdf \
  --strict
```

## 3. Export Vector EPS (Auto Alpha Flattening, Type 42 Fonts, Exact 140 × 68 mm)

```bash
python3 ../../scripts/export_artwork.py \
  req_eps_vector.json \
  sample_plot.py \
  /tmp/s06_out_eps \
  --strict
```

## 4. Independent Truthfulness & Contract Verification (`E1`–`E10`)

```bash
python3 ../../scripts/preflight_check.py \
  --requirements req_pdf_vector.json \
  --output-dir /tmp/s06_out_pdf \
  --strict
```
