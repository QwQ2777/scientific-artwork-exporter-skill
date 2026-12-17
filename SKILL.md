---
name: scientific-artwork-exporter
description: >-
  Use this skill to export publication-grade scientific artwork (TIFF, PDF, or
  EPS) from existing Python plotting scripts providing make_figure() according
  to strict technical JSON specifications (exact physical dimensions, DPI,
  color space, compression, TrueType font embedding, glyph/symbol preservation,
  vector preservation, transparency flattening, minimum linewidth, and file size)
  and to run genuine on-disk preflight verification generating preflight.json
  (required/measured/pass/all_pass) and /app/output/result.json without altering
  scientific content.
---

# Scientific Artwork Standard Export & Preflight Verification Skill (S06)

Reliably export scientific figures from an existing Python plotting script
(`make_figure() -> matplotlib.figure.Figure`) into **TIFF, PDF, or EPS**
matching every technical delivery specification, then **independently inspect
the actual on-disk exported file** to produce an honest, verifiable
`preflight.json` and `/app/output/result.json`.

> **Core design principle**: Never rely on Matplotlib's screen preview, never
> blindly pass `bbox_inches="tight"` (which breaks exact physical dimensions),
> and never fake DPI headers or upscale low-resolution bitmaps. Use the bundled
> standalone **`export_artwork.py`** (located at the Skill root AND mirrored at
> `scripts/export_artwork.py`) to lock exact physical size without edge
> clipping, enforce TrueType (`fonttype=42`) & 100% symbol/CJK glyph coverage,
> enforce minimum stroke width and vector/raster color & transparency rules, and
> compute every `measured` value in `preflight.json` strictly by **reading back
> the real exported file from disk**.

---

## 1. Scope & Non-Negotiable Guardrails

### In Scope
1. **Mandated CLI execution** (root `export_artwork.py`):
   ```bash
   python3 "${SKILL_DIR}/export_artwork.py" <requirements.json> <plot_script.py> <output_dir>
   ```
   - Accepts diverse snake_case, camelCase, and nested requirements schemas
     (`file_name`, `format`, `width_mm`/`height_mm`/`max_height_mm`, `dpi`/
     `min_dpi`, `color_mode`, `compression`, `transparency`/`allow_transparency`/
     `flatten_transparency`, `embed_fonts`/`font_type`/`font_family`,
     `preserve_vector`, `min_linewidth_pt`, `max_file_size_mb`).
   - Supports OOP `matplotlib.figure.Figure()` (auto-attaching
     `FigureCanvasAgg`), pyplot `plt.subplots()`, scripts calling
     `plt.style.use()`/`rcdefaults()` (re-enforcing `pdf.fonttype=42` and
     `ps.fonttype=42` immediately before save), and relative data-file loads in
     `<plot_script.py>`'s directory.
2. **Exact physical dimensions + zero edge clipping**:
   - Locks exact figure dimensions (`mm`, `cm`, `in`, or proportional height
     when only `width_mm` + `max_height_mm` are given).
   - Handles active `constrained_layout` / `tight_layout` engines safely; when
     `fig.get_tightbbox(renderer)` shows edge overflow, detaches the layout
     engine and reflows axes, legends, suptitles, and figure texts inward while
     keeping the exact canvas size.
3. **Zero missing special symbols & TrueType font embedding**:
   - Audits every visible `Text` artist against real `FT2Font.get_charmap()`
     tables and automatically assigns a `.ttf` font (strictly avoiding `.ttc`
     collections for PDF/EPS Type 42) covering 100% of Greek/math symbols
     (`α`, `β`, `μ`, `Δ`, `±`, `°C`, `CO₂`, `≤`, `≥`, `→`) and CJK characters.
4. **Format-specific publication compliance**:
   - **TIFF**: True native rasterization at required `dpi`, accurate color mode
     (`RGB`, `CMYK`, `L`, `RGBA`), exact lossless compression (`tiff_lzw`,
     `tiff_adobe_deflate`, `packbits`, `raw`) with automatic lossless deflate
     fallback when unspecified compression exceeds `max_file_size_mb`, alpha
     flattening when disallowed, and real TIFF tag readback (`259`, `282`,
     `283`, `296`, `mode`).
   - **PDF**: Vector preservation, Type 42 TrueType font embedding (re-applied
     after `make_figure()`), algebraic vector-preserving transparency flattening
     (including scalar and array-alpha Collections & RGBA images), vector
     grayscale conversion (`L`), Ghostscript CMYK (`pdfwrite`) when available,
     and real on-disk PDF inspection (`FlateDecode` streams, `pypdf`, `pdffonts`,
     `pdftoppm`).
   - **EPS**: PostScript Level 3 EPSF export with automatic algebraic alpha
     flattening, Type 42 font embedding, vector grayscale conversion, Ghostscript
     CMYK (`eps2write`) when available, and real EPS `%%BoundingBox` /
     `setlinewidth` / font inspection.
5. **Honest real-file preflight (`preflight.json`)**:
   - Computes every check's `required`, `measured`, `pass`, and `method` from
     the actual file on disk plus top-level `all_pass`, `file_sha256`,
     `file_size_bytes`, and `honesty_disclosure`.
   - Audits true native effective PPI for embedded photographic/micrograph
     `AxesImage`s without falsely failing small discrete 2D numeric heatmaps,
     and never claims untested external commercial software compatibility.

### Out of Scope
- Performing new scientific data analysis or changing scientific content/data.
- Faking high-resolution image details via upscaling or DPI-header edits.

---

## 2. Runtime Paths & Bundled Toolkit

Always resolve `SKILL_DIR` explicitly in Bash before invoking scripts (never
leave `${SKILL_DIR}` unset!):

```bash
SKILL_DIR="/skills/weekly-skill"
if [ ! -f "${SKILL_DIR}/export_artwork.py" ]; then
  SKILL_DIR="$(dirname "$(find /skills /app -maxdepth 4 -name 'export_artwork.py' 2>/dev/null | head -n1)")"
fi
echo "Resolved SKILL_DIR=${SKILL_DIR}"
```

| Script / Resource | Purpose |
|---|---|
| `export_artwork.py` | **Primary standalone exporter & real-file preflight engine** at Skill root implementing `export_artwork.py <requirements.json> <plot_script.py> <output_dir>`. |
| `scripts/export_artwork.py` | Compatibility wrapper forwarding identically to root `export_artwork.py`. |
| `scripts/inspect_export_case.py` | Phase 0: Snapshots `/input/` + SHA-256, detects requirements JSONs (including nested/camelCase or inline in `case.json`), locates `make_figure()` scripts, and probes container tools (`matplotlib`, `PIL`, `pypdf`, `gs`, `pdffonts`, `pdftoppm`). |
| `scripts/preflight_check.py` | Independent 10-invariant (`E1`–`E10`) on-disk verifier cross-checking the actual exported file, `preflight.json` truthfulness/SHA-256, and `result.json` contract. |
| `templates/requirements_template.json` | Reference technical specification JSON schema. |
| `templates/preflight_template.json` | Reference `preflight.json` schema (`required` / `measured` / `pass` / `all_pass`). |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` contract template. |
| `references/export_preflight_spec.md` | Exact technical rules for TIFF tags, PDF/EPS streams, glyph coverage, linewidth lifting, alpha flattening, and honesty guardrails. |
| `examples/synthetic_export_case/` | Minimal **synthetic** `make_figure()` + TIFF/PDF/EPS requirements walkthrough (illustrative only; never treat as formal benchmark data). |

---

## 3. Budget-Aware 5-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Input, Contract & Environment Discovery (Requests 1–4)
1. Read `/input/case.json`, `/input/task.md` (or local `task.md`), and
   `environment/resources.yaml` FIRST. Check:
   - Exact path(s) of `<requirements.json>` and `<plot_script.py>` (including
     whether multiple requirement specs or subdirectories exist, or whether
     requirements live inside `case.json`).
   - Exact output directory (usually `/app/output`) and every key/file path
     mandated by `case.json -> output_contract`.
   - Whether `output_contract` or `task.md` asks for `export_artwork.py` itself
     to be delivered in `/app/output/export_artwork.py` or `/app/work/export_artwork.py`
     (if so, copy `${SKILL_DIR}/export_artwork.py` there and `chmod +x` it!).
   - Whether `case.json` / `task.md` mandates specific custom check key names
     inside `preflight.json`.
2. Run the forensic inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_export_case.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```

### Phase 1 — Export Execution & Real-File Preflight (Requests 5–16)
1. Invoke the standalone root `export_artwork.py` with the exact mandated CLI:
   ```bash
   python3 "${SKILL_DIR}/export_artwork.py" \
     /input/<requirements.json> \
     /input/<plot_script.py> \
     /app/output \
     --write-preview-dir /app/work/previews
   ```
   *(If `requirements` are embedded inside `case.json`, extract the requirements
   object to `/app/work/requirements.json` first and pass that path. If the case
   has multiple export targets, run `export_artwork.py` for each target.)*
2. Read `/app/output/preflight.json` immediately:
   - Inspect every check's `required`, `measured`, `pass`, and `method`.
   - If any check reports `pass: false` (e.g., complex multi-panel clipping,
     file size limit, missing container tool such as Ghostscript for PDF CMYK,
     or a genuinely low-resolution embedded bitmap), diagnose the real root
     cause:
     - **Fixable export issue** (e.g., margin clipping on an unusual custom
       layout, or font substitution): fix cleanly without altering scientific
       content and re-export.
     - **Genuinely unfixable constraint** (e.g., input script embeds a 48×48
       low-res bitmap when 300 DPI is requested, or Ghostscript is absent for
       CMYK PDF): **NEVER falsify `preflight.json`**! Keep the honest `pass:
       false` and explain clearly in `preflight.json` and `result.json ->
       uncertainty`.

### Phase 2 — Independent 10-Invariant Audit & Visual Inspection (Requests 17–28)
1. Run the independent on-disk verifier:
   ```bash
   python3 "${SKILL_DIR}/scripts/preflight_check.py" \
     --requirements /input/<requirements.json> \
     --output-dir /app/output \
     --case-json /input/case.json \
     --strict
   ```
   *(Note: if `all_pass` is legitimately `false` due to a real input limitation
   like a low-res embedded raster, omit `--strict` and verify `E1`, `E2`, `E8`,
   `E9` all PASS to confirm the report truthfully matches disk!)*
2. Visually inspect the verification preview in `/app/work/previews/` (or render
   from the actual exported TIFF/PDF/EPS via `PIL` / `pdftoppm` / `gs` into
   `/app/work/previews/` — NEVER leave unrequested preview PNGs inside
   `/app/output/`!) to verify zero edge clipping, intact special symbols/CJK
   glyphs, clean layout, and faithful reproduction of `make_figure()`.

### Phase 3 — Deliverable Checkpoint (`/app/output/result.json`) (Requests 29–38)
Write `/app/output/result.json` containing:
- `case_id` matching `/input/case.json`,
- **EVERY** field required by `case.json -> output_contract` (exact key names!),
- Exact paths to `<output_dir>/<file_name>` and `<output_dir>/preflight.json`
  (plus `export_artwork.py` if requested by `output_contract`),
- Honest `all_pass`, `status`, `sources` (with SHA-256), and `uncertainty` /
  `not_tested_external_software`.

### Phase 4 — Final Strict Contract Check & Cleanup (Requests 39–48)
Re-run:
```bash
python3 "${SKILL_DIR}/scripts/preflight_check.py" \
  --requirements /input/<requirements.json> \
  --output-dir /app/output \
  --case-json /input/case.json \
  --require-result-json \
  --strict
```
Verify:
- `/input/` is completely unmodified.
- `/app/output/` contains cleanly `<file_name>`, `preflight.json`, `result.json`
  (and `export_artwork.py` ONLY if requested by `case.json` / `task.md`), with
  zero stray scratch files.

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Script uses OOP `Figure()` without `pyplot`** | `load_figure_from_script()` automatically attaches `FigureCanvasAgg(fig)` so `get_renderer()` and tightbbox reflow never crash. |
| **Script calls `plt.style.use()` or `rcdefaults()` inside `make_figure()`** | `reapply_export_rcparams()` re-applies `pdf.fonttype=42`, `ps.fonttype=42`, `axes.unicode_minus=False`, and linewidth floors AFTER `make_figure()` and right before `savefig()`. |
| **Missing special symbols (`μ`, `°C`, `CO₂`, `≤`, `→`) or CJK glyphs** | `ensure_glyph_coverage()` checks every `Text` artist against real `FT2Font.get_charmap()` tables and binds a covering `.ttf` font (avoiding `.ttc` for PDF/EPS Type 42). |
| **Axis labels / legend / suptitle overflow canvas edges** | Do NOT use `bbox_inches="tight"`. Detach `constrained_layout` only if overflowing, then reflow axes, legends, suptitle, and figure texts inward while locking exact physical dimensions. |
| **Only `width_mm` + `max_height_mm` specified** | Preserve figure aspect ratio proportionally from `width_mm` and clamp height cleanly to `max_height_mm`. |
| **EPS or opaque PDF/TIFF forbids transparency (`"false"`, `"forbidden"`, `"flatten"`)** | Parse string booleans safely; algebraically composite scalar and array-alpha RGBA artists, legends, and RGBA images onto `background_color` while keeping pure vectors. |
| **Hairline strokes below `min_linewidth_pt`** | Clamp rcParam stroke defaults AND lift all visible lines, spines, ticks, patches, and collections BOTH before and after `fig.canvas.draw()`. |
| **Low-res embedded photo vs small 2D numeric heatmap** | Measure true native effective PPI for embedded micrographs/photos (honestly reporting `pass: false` if below target DPI without fake upscaling), while avoiding false failures on small discrete 2D numeric correlation heatmaps. |
| **CMYK requested for PDF/EPS without Ghostscript** | Never claim CMYK succeeded when `gs` is absent; record `pass: false` with honest `cmyk_warning` in `preflight.json` and `uncertainty`. |

---

## 5. Additional Resources in This Skill

- Technical export & preflight reference: [references/export_preflight_spec.md](./references/export_preflight_spec.md)
- Requirements config template: [templates/requirements_template.json](./templates/requirements_template.json)
- Preflight report template: [templates/preflight_template.json](./templates/preflight_template.json)
- Result contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic walkthrough (example only): [examples/synthetic_export_case/example_command.md](./examples/synthetic_export_case/example_command.md)
