# Scientific Artwork Standard Export & Preflight Skill (`scientific-artwork-exporter`)

A reusable Agentic Science Skill (S06) for **exporting publication-grade scientific artwork (TIFF, PDF, or EPS) from existing Matplotlib plotting scripts (`make_figure()`)** strictly following technical JSON requirements and **independently inspecting the actual exported file on disk** to produce an honest `preflight.json` and `/app/output/result.json`.

## Key Capabilities

- **Exact Mandated CLI Contract (at Skill Root & `scripts/` mirror)**:
  ```bash
  python3 export_artwork.py <requirements.json> <plot_script.py> <output_dir>
  ```
- **Resilient Requirements & Script Compatibility**:
  - Parses snake_case, camelCase, nested (`fonts`, `color`, `dimensions_mm`, `limits`, etc.), string-boolean (`"false"`, `"forbidden"`, `"flatten"`), and unit-suffixed (`"89mm"`, `"0.5pt"`, `"5 MB"`) specifications.
  - Handles pyplot scripts, OOP `matplotlib.figure.Figure()` (auto-attaching `FigureCanvasAgg`), `plt.style.use()`/`rcdefaults()` inside `make_figure()` (re-enforcing `pdf.fonttype=42`/`ps.fonttype=42` right before export), relative data-file loads, and `constrained_layout=True`.
- **Exact Physical Dimensions + Zero Edge Clipping**: Locks exact physical dimensions (`mm`, `cm`, `in`, or proportional height from `width_mm` + `max_height_mm`) without letting `bbox_inches="tight"` corrupt canvas size, while safely detaching layout engines if needed and reflowing axes/legends/suptitles inward.
- **Zero Missing Special Symbols & TrueType Embedding**: Audits every visible `Text` artist against real `FT2Font.get_charmap()` glyph tables and automatically assigns a covering `.ttf` font (avoiding `.ttc` for PDF/EPS Type 42) so Greek/math symbols (`α`, `β`, `μ`, `Δ`, `±`, `°C`, `CO₂`, `≤`, `→`) and CJK labels render intact.
- **Format-Specific Publication Compliance**:
  - **TIFF**: Native rasterization at target `dpi`/`min_dpi`, accurate color mode (`RGB`, `CMYK`, `L`, `RGBA`), exact lossless compression (`lzw`, `deflate`, `packbits`, `none` with lossless deflate fallback when unspecified compression exceeds `max_file_size_mb`), alpha flattening, and real Pillow TIFF tag readback.
  - **PDF**: Vector preservation, Type 42 TrueType embedded fonts, vector-preserving algebraic transparency flattening (supporting scalar & array-alpha Collections and RGBA images), vector grayscale conversion (`L`), optional Ghostscript `DeviceCMYK` conversion, and real binary + `FlateDecode` + `pypdf`/`pdffonts`/`pdftoppm` inspection.
  - **EPS**: PostScript Level 3 EPSF export with automatic algebraic alpha flattening, Type 42 font embedding, vector grayscale conversion, optional Ghostscript `eps2write` CMYK conversion, and real PostScript DSC & operator inspection.
- **Honest Real-File Preflight & Independent Truthfulness Auditor (`scripts/preflight_check.py`)**: Cross-checks `preflight.json` (`required` / `measured` / `pass` / `all_pass` + `honesty_disclosure`) directly against on-disk bytes, flags low-resolution embedded micrographs honestly (without falsely failing small 2D numeric heatmaps), and never claims untested external software compatibility.

## Directory Structure

```text
.
├── SKILL.md                               # Main Skill specification & 5-phase playbook
├── SUBMISSION.md                          # Submission overview (好任务 / 好作品 / 好效果)
├── README.md                              # Project documentation
├── GITHUB_URL.txt                         # Public GitHub repository URL
├── export_artwork.py                      # Primary standalone CLI exporter & real-file preflight engine
├── scripts/
│   ├── export_artwork.py                  # Compatibility forwarder to Skill-root export_artwork.py
│   ├── inspect_export_case.py             # Phase 0 input snapshotter & capability inspector
│   ├── preflight_check.py                 # Independent 10-invariant (E1-E10) truthfulness auditor
│   └── run_self_test.py                   # Offline synthetic 10-case self-test runner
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
