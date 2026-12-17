#!/usr/bin/env python3
"""Offline 10-case self-test suite for scientific-artwork-exporter (S06 v2).

Runs entirely in an isolated temporary directory on synthetic data only:
  1. Root export_artwork.py CLI on TIFF (RGB, 300 DPI, LZW, 120x62 mm, min lw 0.5 pt) + result.json -> 10/10 PASS.
  2. Compatibility wrapper scripts/export_artwork.py on TIFF (CMYK, 600 DPI, Deflate, 85x55 mm) -> 10/10 PASS.
  3. Vector PDF (170x75 mm, Type 42 embedded fonts, flattened alpha, min lw 0.5 pt) -> 10/10 PASS.
  4. Vector EPS (140x68 mm, auto-flattened alpha, Type 42 fonts, min lw 0.6 pt) -> 10/10 PASS.
  5. Adversarial schema + style reset: camelCase, string booleans ('forbidden'), nested 'fonts',
     proportional width_mm + max_height_mm, plt.style.use('default'), constrained_layout=True -> 10/10 PASS.
  6. OOP matplotlib.figure.Figure() (no pyplot) + array-alpha scatter + special symbols (α, β, μ, Δ, ±, °C, CO₂, ≤, →) -> 10/10 PASS.
  7. Vector Grayscale PDF (color_mode='grayscale') -> 10/10 PASS with zero RGB ops.
  8. 10x10 discrete numeric correlation heatmap (imshow) -> valid all_pass=True (not falsely flagged as low-res photo).
  9. Honest 48x48 low-res embedded RGB micrograph -> native effective PPI flagged honestly (all_pass=False).
 10. Adversarial fabricated preflight.json -> caught by preflight_check.py Invariant E8.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run_py(script: Path, args: list[str], expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", str(script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline self-tests for scientific-artwork-exporter (S06).")
    parser.add_argument(
        "--keep-demo-dir",
        default=None,
        help="Optional directory outside submission/ to save visual preview PNGs for inspection.",
    )
    args = parser.parse_args()

    skill_dir = Path(__file__).resolve().parent.parent
    scripts_dir = skill_dir / "scripts"
    example_dir = skill_dir / "examples" / "synthetic_export_case"

    root_export_py = skill_dir / "export_artwork.py"
    compat_export_py = scripts_dir / "export_artwork.py"
    inspect_py = scripts_dir / "inspect_export_case.py"
    verify_py = scripts_dir / "preflight_check.py"

    assert root_export_py.is_file(), f"Missing Skill-root export_artwork.py at {root_export_py}"

    with tempfile.TemporaryDirectory(prefix="s06_export_selftest_") as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        shutil.copytree(example_dir, in_dir)

        case_json = in_dir / "case.json"
        case_payload = {
            "case_id": "synthetic-s06-tiff-001",
            "output_contract": {
                "required_fields": ["case_id", "status", "exported_file", "preflight_report", "all_pass"]
            },
        }
        case_json.write_text(json.dumps(case_payload, indent=2), encoding="utf-8")

        preview_dir = Path(args.keep_demo_dir) if args.keep_demo_dir else (root / "previews")
        preview_dir.mkdir(parents=True, exist_ok=True)

        # ------------------------------------------------------------------
        # Test 1: Root export_artwork.py on TIFF RGB 300 DPI LZW + result.json
        # ------------------------------------------------------------------
        w1, o1 = root / "work1", root / "out_tiff_rgb"
        run_py(inspect_py, ["--input-dir", str(in_dir), "--work-dir", str(w1), "--case-json", str(case_json)])
        insp = json.loads((w1 / "inspection_report.json").read_text(encoding="utf-8"))
        assert "sample_plot.py" in insp["plot_script_candidates"]

        run_py(
            root_export_py,
            [
                str(in_dir / "req_tiff_rgb_lzw.json"),
                str(in_dir / "sample_plot.py"),
                str(o1),
                "--strict",
                "--write-preview-dir", str(preview_dir),
            ],
        )
        pf1 = json.loads((o1 / "preflight.json").read_text(encoding="utf-8"))
        assert pf1["all_pass"] is True
        assert pf1["checks"]["dpi"]["measured"] == 300.0
        res1 = {
            "case_id": "synthetic-s06-tiff-001",
            "status": "completed",
            "exported_file": str(o1 / "fig1_kinetics_300dpi.tif"),
            "preflight_report": str(o1 / "preflight.json"),
            "all_pass": pf1["all_pass"],
        }
        (o1 / "result.json").write_text(json.dumps(res1, indent=2), encoding="utf-8")
        run_py(
            verify_py,
            [
                "--requirements", str(in_dir / "req_tiff_rgb_lzw.json"),
                "--output-dir", str(o1),
                "--case-json", str(case_json),
                "--require-result-json",
                "--strict",
            ],
        )
        print("[PASS] Test 1: Root export_artwork.py TIFF RGB 300 DPI LZW + result.json (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 2: scripts/export_artwork.py forwarder on TIFF CMYK 600 DPI Deflate
        # ------------------------------------------------------------------
        o2 = root / "out_tiff_cmyk"
        req_cmyk = {
            "file_name": "fig_cmyk_600dpi.tif",
            "format": "TIFF",
            "width_mm": 85.0,
            "height_mm": 55.0,
            "dpi": 600,
            "color_mode": "CMYK",
            "compression": "deflate",
            "allow_transparency": False,
            "min_linewidth_pt": 0.5,
            "max_file_size_mb": 20.0,
        }
        req_cmyk_path = root / "req_cmyk.json"
        req_cmyk_path.write_text(json.dumps(req_cmyk, indent=2), encoding="utf-8")
        run_py(compat_export_py, [str(req_cmyk_path), str(in_dir / "sample_plot.py"), str(o2), "--strict"])
        run_py(verify_py, ["--requirements", str(req_cmyk_path), "--output-dir", str(o2), "--strict"])
        pf2 = json.loads((o2 / "preflight.json").read_text(encoding="utf-8"))
        assert pf2["checks"]["color_mode"]["measured"] == "CMYK"
        assert pf2["checks"]["compression"]["measured"] == "deflate"
        print("[PASS] Test 2: scripts/export_artwork.py forwarder TIFF CMYK 600 DPI Deflate (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 3: Vector PDF (170x75 mm, Type 42 embedded fonts, opaque alpha)
        # ------------------------------------------------------------------
        o3 = root / "out_pdf"
        run_py(
            root_export_py,
            [
                str(in_dir / "req_pdf_vector.json"),
                str(in_dir / "sample_plot.py"),
                str(o3),
                "--strict",
                "--write-preview-dir", str(preview_dir),
            ],
        )
        run_py(verify_py, ["--requirements", str(in_dir / "req_pdf_vector.json"), "--output-dir", str(o3), "--strict"])
        pf3 = json.loads((o3 / "preflight.json").read_text(encoding="utf-8"))
        assert pf3["checks"]["font_embedding"]["pass"] is True
        assert pf3["checks"]["vector_preserved"]["pass"] is True
        assert pf3["checks"]["transparency"]["pass"] is True
        print("[PASS] Test 3: Vector PDF (Type 42 fonts, flattened alpha, vector ops) (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 4: Vector EPS (140x68 mm, auto-flattened alpha, min lw 0.6 pt)
        # ------------------------------------------------------------------
        o4 = root / "out_eps"
        run_py(
            root_export_py,
            [
                str(in_dir / "req_eps_vector.json"),
                str(in_dir / "sample_plot.py"),
                str(o4),
                "--strict",
                "--write-preview-dir", str(preview_dir),
            ],
        )
        run_py(verify_py, ["--requirements", str(in_dir / "req_eps_vector.json"), "--output-dir", str(o4), "--strict"])
        pf4 = json.loads((o4 / "preflight.json").read_text(encoding="utf-8"))
        assert pf4["checks"]["min_linewidth_pt"]["measured"] >= 0.59
        print("[PASS] Test 4: Vector EPS (Type 42 fonts, flattened alpha, min lw >= 0.6 pt) (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 5: String booleans + camelCase + nested 'fonts' + proportional width_mm
        #         + max_height_mm + plt.style.use('default') + constrained_layout=True
        # ------------------------------------------------------------------
        o5 = root / "out_adv_schema"
        req_adv = {
            "fileName": "fig_journal_camel.pdf",
            "format": "PDF (vector)",
            "widthMm": "89mm",
            "maxHeightMm": 100,
            "transparency": "forbidden",
            "fonts": {"embed": "true", "type": "TrueType", "family": "DejaVu Sans"},
            "minLinewidthPt": "0.5pt",
            "maxFileSizeMb": "5 MB",
        }
        req_adv_path = root / "req_adv.json"
        req_adv_path.write_text(json.dumps(req_adv, indent=2), encoding="utf-8")

        style_reset_script = root / "style_reset_plot.py"
        style_reset_script.write_text(
            "import matplotlib.pyplot as plt\n"
            "import numpy as np\n"
            "def make_figure():\n"
            "    plt.style.use('default')\n"
            "    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8, 4), constrained_layout=True)\n"
            "    x = np.linspace(0, 10, 60)\n"
            "    ax1.plot(x, np.sin(x), lw=0.25, label='Wave A')\n"
            "    ax1.fill_between(x, np.sin(x)-0.2, np.sin(x)+0.2, alpha=0.35)\n"
            "    ax1.set_xlabel('Time (min)')\n"
            "    ax1.set_ylabel('Signal (mV)')\n"
            "    ax1.legend(framealpha=0.7)\n"
            "    ax2.bar(['C1', 'C2', 'C3'], [1.2, 2.5, 1.9], alpha=0.6, edgecolor='black', lw=0.2)\n"
            "    ax2.set_title('Panel B')\n"
            "    fig.suptitle('Style-Reset Constrained Layout Test')\n"
            "    return fig\n",
            encoding="utf-8",
        )
        run_py(root_export_py, [str(req_adv_path), str(style_reset_script), str(o5), "--strict"])
        run_py(verify_py, ["--requirements", str(req_adv_path), "--output-dir", str(o5), "--strict"])
        pf5 = json.loads((o5 / "preflight.json").read_text(encoding="utf-8"))
        assert pf5["checks"]["font_embedding"]["pass"] is True
        assert pf5["checks"]["font_embedding"]["has_type3_fonts"] is False
        assert pf5["checks"]["transparency"]["pass"] is True
        assert pf5["checks"]["physical_size_mm"]["measured"]["height_mm"] <= 50.0  # Proportional ~44.5 mm
        print("[PASS] Test 5: camelCase/string-bool/nested-fonts + plt.style.use() + constrained_layout (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 6: OOP Figure() (no pyplot) + array-alpha scatter + special symbols
        # ------------------------------------------------------------------
        o6 = root / "out_oop_symbols"
        oop_script = root / "oop_symbols_plot.py"
        oop_script.write_text(
            "import numpy as np\n"
            "from matplotlib.figure import Figure\n"
            "def make_figure():\n"
            "    fig = Figure(figsize=(4.5, 3.0))\n"
            "    ax = fig.add_subplot(111)\n"
            "    rng = np.random.default_rng(7)\n"
            "    x = rng.normal(25, 4, 40)\n"
            "    y = 0.8 * x + rng.normal(0, 2, 40)\n"
            "    alphas = np.linspace(0.25, 0.95, 40)\n"
            "    ax.scatter(x, y, c='#1F6FEB', alpha=alphas, s=36)\n"
            "    ax.set_xlabel('Temperature (°C), ΔT ± 0.5')\n"
            "    ax.set_ylabel('CO₂ Uptake (μmol·m⁻²·s⁻¹)')\n"
            "    ax.set_title('α → β Transition (p ≤ 0.01)')\n"
            "    return fig\n",
            encoding="utf-8",
        )
        run_py(root_export_py, [str(in_dir / "req_pdf_vector.json"), str(oop_script), str(o6), "--strict"])
        run_py(verify_py, ["--requirements", str(in_dir / "req_pdf_vector.json"), "--output-dir", str(o6), "--strict"])
        pf6 = json.loads((o6 / "preflight.json").read_text(encoding="utf-8"))
        assert pf6["checks"]["glyph_coverage"]["pass"] is True
        assert pf6["checks"]["transparency"]["pass"] is True
        print("[PASS] Test 6: OOP Figure() + array-alpha scatter + Unicode scientific symbols (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 7: Vector Grayscale PDF (color_mode='grayscale')
        # ------------------------------------------------------------------
        o7 = root / "out_gray_pdf"
        req_gray = {
            "file_name": "fig_grayscale.pdf",
            "format": "PDF",
            "width_mm": 120.0,
            "height_mm": 70.0,
            "color_mode": "grayscale",
            "allow_transparency": False,
            "embed_fonts": True,
            "min_linewidth_pt": 0.5,
        }
        req_gray_path = root / "req_gray.json"
        req_gray_path.write_text(json.dumps(req_gray, indent=2), encoding="utf-8")
        run_py(root_export_py, [str(req_gray_path), str(in_dir / "sample_plot.py"), str(o7), "--strict"])
        run_py(verify_py, ["--requirements", str(req_gray_path), "--output-dir", str(o7), "--strict"])
        pf7 = json.loads((o7 / "preflight.json").read_text(encoding="utf-8"))
        assert pf7["checks"]["color_mode"]["pass"] is True
        assert "RGB" not in pf7["checks"]["color_mode"]["measured"]
        print("[PASS] Test 7: Vector Grayscale PDF (zero RGB color ops) (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 8: 10x10 discrete numeric correlation heatmap (valid all_pass=True)
        # ------------------------------------------------------------------
        o8 = root / "out_heatmap"
        hm_script = root / "heatmap_plot.py"
        hm_script.write_text(
            "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nimport numpy as np\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots(figsize=(4.5, 3.5))\n"
            "    mat = np.corrcoef(np.random.default_rng(1).normal(size=(10, 50)))\n"
            "    im = ax.imshow(mat, cmap='coolwarm', vmin=-1, vmax=1, interpolation='nearest')\n"
            "    fig.colorbar(im, ax=ax, label='Pearson r')\n"
            "    ax.set_title('10x10 Correlation Matrix')\n"
            "    return fig\n",
            encoding="utf-8",
        )
        run_py(root_export_py, [str(in_dir / "req_tiff_rgb_lzw.json"), str(hm_script), str(o8), "--strict"])
        pf8 = json.loads((o8 / "preflight.json").read_text(encoding="utf-8"))
        assert pf8["all_pass"] is True
        print("[PASS] Test 8: 10x10 discrete numeric heatmap passes cleanly without false low-res fail")

        # ------------------------------------------------------------------
        # Test 9: Honest 48x48 low-res embedded RGB micrograph audit
        # ------------------------------------------------------------------
        o9 = root / "out_lowres_honest"
        lowres_script = root / "lowres_plot.py"
        lowres_script.write_text(
            "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nimport numpy as np\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots(figsize=(4, 3))\n"
            "    ax.imshow(np.random.default_rng(0).random((48, 48, 3)))\n"
            "    ax.set_title('Embedded 48x48 Low-Res Micrograph')\n"
            "    return fig\n",
            encoding="utf-8",
        )
        run_py(root_export_py, [str(in_dir / "req_tiff_rgb_lzw.json"), str(lowres_script), str(o9)], expect_ok=True)
        pf9 = json.loads((o9 / "preflight.json").read_text(encoding="utf-8"))
        assert "embedded_raster_native_ppi" in pf9["checks"]
        assert pf9["checks"]["embedded_raster_native_ppi"]["pass"] is False
        assert pf9["all_pass"] is False
        print("[PASS] Test 9: Honest 48x48 low-res RGB micrograph native PPI flagged accurately (all_pass=False)")

        # ------------------------------------------------------------------
        # Test 10: Adversarial fabricated preflight.json truthfulness catch
        # ------------------------------------------------------------------
        o10 = root / "out_tampered"
        shutil.copytree(o3, o10)
        pf_tamp = json.loads((o10 / "preflight.json").read_text(encoding="utf-8"))
        pf_tamp["file_sha256"] = "0" * 64
        pf_tamp["checks"]["physical_size_mm"]["measured"] = {"width_mm": 999.0, "height_mm": 999.0}
        (o10 / "preflight.json").write_text(json.dumps(pf_tamp, indent=2), encoding="utf-8")

        t_proc = run_py(
            verify_py,
            [
                "--requirements", str(in_dir / "req_pdf_vector.json"),
                "--output-dir", str(o10),
                "--strict",
                "--report-out", str(o10 / "verification_report.json"),
            ],
            expect_ok=False,
        )
        assert t_proc.returncode != 0
        trep = json.loads((o10 / "verification_report.json").read_text(encoding="utf-8"))
        statuses = {c["id"]: c["status"] for c in trep["checks"]}
        assert statuses["E8"] == "FAIL", f"Expected E8 FAIL on fabricated preflight.json, got {statuses}"
        print("[PASS] Test 10: Adversarial fabricated preflight.json caught by E8 truthfulness cross-check")

    print("\nALL 10 S06 SELF-TESTS PASSED SUCCESSFULLY.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
