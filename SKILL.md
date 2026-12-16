---
name: scientific-artwork-exporter
description: >-
  Use this skill to export publication-grade scientific artwork (TIFF, PDF, or
  EPS) from existing Python plotting scripts providing make_figure() according
  to strict technical JSON specifications (exact physical dimensions, DPI,
  color space, compression, font embedding, vector preservation, transparency
  flattening, minimum linewidth, and file size) and to run genuine on-disk
  preflight verification generating preflight.json (required/measured/pass/all_pass)
  and /app/output/result.json without altering scientific content.
---

# Scientific Artwork Standard Export & Preflight Verification Skill (S06)

Reliably export scientific figures from an existing Python plotting script
(`make_figure() -> matplotlib.figure.Figure`) into **TIFF, PDF, or EPS**
matching every technical delivery specification, then **independently inspect
the actual on-disk exported file** to produce an honest, verifiable
`preflight.json` and `/app/output/result.json`.

> **Core design principle**: Never trust Matplotlib's preview or blindly pass
> `bbox_inches="tight"` (which breaks exact physical dimensions) or fake DPI
> headers / upscale rasters. Enforce exact physical figure size while
> automatically fixing edge clipping before export, apply format-specific
> font/vector/color/compression/transparency/linewidth policies, and compute
> every `measured` value in `preflight.json` strictly by **reading back the
> real exported file from disk**.

---

## 1. Scope & Non-Negotiable Guardrails

### In Scope
1. **Standardized CLI execution**:
   ```bash
   python3 "${SKILL_DIR}/scripts/export_artwork.py" <requirements.json> <plot_script.py> <output_dir>
   ```
   Invokes `<plot_script.py>`'s `make_figure()` (preserving its scientific data
   and visual intent), applies `<requirements.json>`, exports `<file_name>`
   (TIFF, PDF, or EPS), and writes `<output_dir>/preflight.json`.
2. **Exact physical dimensions + zero edge clipping**:
   - Locks exact figure size (`mm`, `cm`, or `in`) without letting
     `bbox_inches="tight"` distort page dimensions.
   - Measures `fig.get_tightbbox(renderer)` prior to export; if any axis label,
     suptitle, tick, colorbar, or legend overflows `[0, 1]`, reflows margins
     (`constrained_layout` / `tight_layout` / affine axes inset) while keeping
     the exact target canvas size.
3. **Format-specific publication compliance**:
   - **TIFF**: True native rasterization at required `dpi`, accurate color mode
     (`RGB`, `CMYK`, `L`/grayscale, `RGBA`), exact compression (`tiff_lzw`,
     `tiff_adobe_deflate`, `packbits`, `raw`/none), alpha flattening onto
     configured background when transparency is disallowed, and real TIFF tag
     readback (`ImageWidth`, `ImageLength`, `XResolution`, `YResolution`,
     `ResolutionUnit`, `Compression`, `mode`).
   - **PDF**: Vector geometry preservation, TrueType font embedding
     (`pdf.fonttype = 42`) or requested font type, vector-preserving algebraic
     transparency flattening when transparency is forbidden, CMYK conversion via
     Ghostscript when installed and requested, and real PDF binary/FlateDecode
     stream inspection (`/MediaBox`, embedded `/FontFile*`, `/Subtype`, vector
     ops, stroke widths, `/ca`/`/CA`/`/SMask`).
   - **EPS**: PostScript Level 3 EPSF export with automatic algebraic alpha
     flattening (since EPS lacks native transparency), TrueType/Type-42 font
     control (`ps.fonttype = 42`), and real PostScript file inspection
     (`%!PS-Adobe`, `%%BoundingBox` / `%%HiResBoundingBox`, embedded font
     resources, vector path operators, `setlinewidth`).
4. **Honest real-file preflight (`preflight.json`)**:
   - Records `required`, `measured`, `pass`, and `method` for every technical
     criterion plus top-level `all_pass`.
   - Audits embedded raster native effective PPI without claiming header-only
     DPI edits or interpolation restore native detail.
   - Never claims external commercial software compatibility (e.g., Adobe
     Illustrator / Acrobat) unless actually executed in the container.

### Out of Scope
- Performing new scientific data analysis or redesigning the plot's scientific
  content/story.
- Fabricating high-resolution image details via upscaling or rewriting DPI tags
  on low-resolution source rasters.

---

## 2. Runtime Paths & Bundled Toolkit

Locate `SKILL_DIR` at runtime (typically `/skills/weekly-skill`):

| Script / Resource | Purpose |
|---|---|
| `scripts/inspect_export_case.py` | Phase 0: Snapshots `/input/` + SHA-256, parses `case.json`/`output_contract`/`requirements.json`, locates `<plot_script.py>`, and detects container tools (`PIL`, `matplotlib`, `pypdf`, `fitz`, `gs`, `pdftoppm`, `pdffonts`, installed fonts). |
| `scripts/export_artwork.py` | Primary exporter & real-file preflight engine implementing the exact contract `export_artwork.py <requirements.json> <plot_script.py> <output_dir>`, producing `<file_name>` (TIFF/PDF/EPS) and `preflight.json`. |
| `scripts/preflight_check.py` | Standalone independent real-file inspector (`preflight_check.py <exported_file> <requirements.json>`) that re-reads TIFF/PDF/EPS binary/text structures from disk to verify `preflight.json` and `result.json` across 10 invariants (`E1`–`E10`). |
| `templates/requirements_template.json` | Reference technical specification JSON schema. |
| `templates/preflight_template.json` | Reference `preflight.json` schema (`required` / `measured` / `pass` / `all_pass`). |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` contract template. |
| `references/export_preflight_spec.md` | Exact technical rules for TIFF tags, PDF `/MediaBox` & `/FontFile2`, EPS `%%BoundingBox`, linewidth lifting, alpha flattening, and honesty guardrails. |
| `examples/synthetic_export_case/` | Minimal **synthetic** `make_figure()` + TIFF/PDF/EPS requirements walkthrough (illustrative only; never treat as formal benchmark data). |

---

## 3. Budget-Aware 6-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Input, Requirement & Environment Discovery (Requests 1–4)
1. Read `/input/case.json`, `task.md`, and `environment/resources.yaml`.
2. Run the forensic inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_export_case.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```
3. Identify the exact `<requirements.json>`, `<plot_script.py>`, target
   `file_name`, required format (`TIFF`/`PDF`/`EPS`), and every `output_contract`
   field required in `/app/output/result.json`.

### Phase 1 — Dry-Run & Export Execution (Requests 5–18)
1. Run `export_artwork.py` directly using the mandated CLI signature:
   ```bash
   python3 "${SKILL_DIR}/scripts/export_artwork.py" \
     /input/<requirements.json> \
     /input/<plot_script.py> \
     /app/output
   ```
2. Inspect `/app/output/preflight.json`:
   - Confirm `all_pass == true` and review every individual check's `required`,
     `measured`, `pass`, and `method`.
   - If any check fails (e.g., file size slightly exceeds `max_file_size_mb`,
     edge clipping persists on a complex multi-panel plot, or a required font is
     missing), diagnose the exact root cause cleanly without falsifying
     `preflight.json` or modifying scientific data, apply a clean targeted fix
     (e.g., switch to lossless LZW/Deflate compression if allowed, adjust margin
     padding, or install/select compliant system font), and re-run.

### Phase 2 — Independent On-Disk Preflight Verification (Requests 19–30)
1. Run the independent file verifier (`preflight_check.py`) to double-check all
   10 invariants (`E1`–`E10`) directly against the exported file on disk:
   ```bash
   python3 "${SKILL_DIR}/scripts/preflight_check.py" \
     --requirements /input/<requirements.json> \
     --output-dir /app/output \
     --case-json /input/case.json \
     --strict
   ```
2. Visually inspect the exported artwork (or a temporary verification raster
   rendered in `/app/work/` via `PIL` / `pdftoppm` / `gs` — never leaving
   unrequested extra preview images inside `/app/output/`!) to confirm zero
   edge clipping, intact symbols/labels, clean legend/colorbar spacing, and
   faithful reproduction of `make_figure()`.

### Phase 3 — Deliverable Checkpoint (`/app/output/result.json`) (Requests 31–40)
Write `/app/output/result.json` containing `case_id`, **every** key mandated by
`case.json -> output_contract`, paths to `<output_dir>/<file_name>` and
`<output_dir>/preflight.json`, `all_pass` summary, `sources` (with SHA-256),
and honest `uncertainty` / `not_tested_external_software`.

### Phase 4 — Final Strict Contract Check & Cleanup (Requests 41–50)
Re-run `preflight_check.py --require-result-json --strict` and verify:
- `/input/` is completely unmodified.
- `/app/output/` contains cleanly `<file_name>`, `preflight.json`,
  `result.json` (plus any extra files explicitly listed in `output_contract`,
  with no stray temp previews left behind).

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Axis labels / legend / suptitle overflow canvas edges** | Do NOT pass `bbox_inches="tight"` (which ruins exact physical dimensions). Measure `fig.get_tightbbox(renderer)` pre-export and reflow axes/margins inward while keeping `fig.set_size_inches(w, h)` exact. |
| **EPS or Print-PDF forbids transparency (`alpha < 1`)** | Algebraically composite RGBA fill/edge colors onto the opaque figure background (`c' = α·c + (1-α)·bg`, `α' = 1.0`), preserving pure vector paths and exact visual tint with zero transparency groups. |
| **Hairline strokes below `min_linewidth_pt`** | Lift every visible `Line2D`, `Spine`, `Patch`, `Collection`, and tick stroke with `0 < lw < min_lw` up to `min_lw` and verify actual stroke width in the exported PDF/EPS stream. |
| **Low-res embedded `AxesImage` inside a 600 DPI figure** | Never lie or fake high-res detail via interpolation. Measure true native effective PPI (`array_px / display_in`) and report honestly in `preflight.json`. |
| **CMYK requested for PDF/EPS when Ghostscript (`gs`) is absent** | Do NOT falsely claim CMYK conversion succeeded. Check `gs` availability; if unavailable, record `pass: false` with honest explanation in `preflight.json` and `uncertainty`. |
| **Missing CJK or Unicode subscript glyph in default font** | Auto-configure installed sans-serif/serif + CJK fallback and render Unicode sub/superscripts safely via Matplotlib mathtext when needed; never silently drop text. |

---

## 5. Additional Resources in This Skill

- Technical export & preflight reference: [references/export_preflight_spec.md](./references/export_preflight_spec.md)
- Requirements config template: [templates/requirements_template.json](./templates/requirements_template.json)
- Preflight report template: [templates/preflight_template.json](./templates/preflight_template.json)
- Result contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic walkthrough (example only): [examples/synthetic_export_case/example_command.md](./examples/synthetic_export_case/example_command.md)
