# Scientific Artwork Standard Export & Preflight Skill (`scientific-artwork-exporter`)

A reusable Agentic Science Skill (S06) for **exporting publication-grade scientific artwork (TIFF, PDF, or EPS) from existing Matplotlib plotting scripts (`make_figure()`)** strictly following technical JSON requirements and **independently inspecting the actual exported file on disk** to produce an honest `preflight.json` and `/app/output/result.json`.

## Key Capabilities

- **Exact Mandated CLI Contract**:
  ```bash
  python3 scripts/export_artwork.py <requirements.json> <plot_script.py> <output_dir>
  ```
- **Exact Physical Dimensions + Zero Edge Clipping**: Locks `fig.set_size_inches(w_in, h_in)` without letting `bbox_inches="tight"` corrupt physical dimensions, while pre-measuring `fig.get_tightbbox(renderer)` and cleanly reflowing margins/axes inward if any title, tick, legend, or colorbar overflows canvas bounds.
- **Format-Specific Publication Compliance**:
  - **TIFF**: Native rasterization at target `dpi` (300/600+ DPI — never header-faked or upscaled), exact color mode (`RGB`, `CMYK`, `L`, `RGBA`), exact compression (`lzw`, `deflate`, `packbits`, `none`), alpha compositing onto opaque background when disallowed, and real Pillow TIFF tag readback (`ImageWidth`, `ImageLength`, `XResolution`, `YResolution`, `ResolutionUnit`, `Compression`, `mode`).
  - **PDF**: Vector preservation, Type 42 TrueType embedded fonts (`pdf.fonttype = 42`), vector-preserving algebraic transparency flattening, optional Ghostscript `DeviceCMYK` conversion, and real binary + FlateDecode stream readback (`/MediaBox`, `/BaseFont`, `/Subtype`, `/FontFile*`, vector ops, stroke widths `w`, `/ca`/`/CA`/`/SMask`).
  - **EPS**: PostScript Level 3 EPSF export with automatic algebraic alpha flattening, Type 42 font embedding (`ps.fonttype = 42`), and real PostScript DSC & operator readback (`%!PS-Adobe ... EPSF`, `%%HiResBoundingBox`, embedded fonts, vector operators, `setlinewidth`).
- **Honest Real-File Preflight & Independent Truthfulness Auditor (`scripts/preflight_check.py`)**: Cross-checks `preflight.json` (`required` / `measured` / `pass` / `all_pass` + `honesty_disclosure`) directly against on-disk bytes and flags low-resolution embedded bitmaps honestly without claiming unverified external software compatibility.

## Directory Structure

```text
.
├── SKILL.md                               # Main Skill specification & 6-phase playbook
├── SUBMISSION.md                          # Submission overview (好任务 / 好作品 / 好效果)
├── README.md                              # Project documentation
├── GITHUB_URL.txt                         # Public GitHub repository URL
├── scripts/
│   ├── inspect_export_case.py             # Phase 0 input snapshotter & capability inspector
│   ├── export_artwork.py                  # Core CLI exporter & real-file preflight engine
│   ├── preflight_check.py                 # Independent 10-invariant (E1-E10) truthfulness auditor
│   └── run_self_test.py                   # Offline synthetic 6-suite self-test runner
├── templates/
│   ├── requirements_template.json         # Reference technical requirements JSON
│   ├── preflight_template.json            # Reference preflight.json report schema
│   └── result_contract_template.json      # Reference /app/output/result.json template
├── references/
│   └── export_preflight_spec.md           # Technical format & preflight specification
└── examples/
    └── synthetic_export_case/             # Minimal synthetic make_figure() + TIFF/PDF/EPS configs
```

## Quick Offline Self-Test

```bash
python3 -B scripts/run_self_test.py
```

Requires Python 3.10+ with `matplotlib`, `numpy`, and `pillow`.
