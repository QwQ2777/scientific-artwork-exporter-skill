# Expected Output Preview (Synthetic S06 Walkthrough)

Each export command produces:

| Output File | Description |
|---|---|
| `<file_name>` (`fig1_kinetics_300dpi.tif` / `fig2_kinetics_vector.pdf` / `fig3_kinetics_vector.eps`) | Publication-ready figure at exact physical dimensions (`±0.5 mm`) with zero edge clipping, hairline strokes lifted to `min_linewidth_pt`, and alpha flattened cleanly into opaque vector or RGB/CMYK raster. |
| `preflight.json` | Real on-disk inspection report containing per-metric `required`, `measured`, `pass`, and `method`, top-level `all_pass: true`, SHA-256 digest, and explicit `honesty_disclosure` listing only actually executed tools. |
