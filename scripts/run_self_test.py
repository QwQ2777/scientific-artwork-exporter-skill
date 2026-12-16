#!/usr/bin/env python3
"""Offline self-test suite for scientific-artwork-exporter (S06).

Runs entirely in an isolated temporary directory on synthetic data only:
  1. TIFF (RGB, 300 DPI, LZW, 120x62 mm, min linewidth 0.5 pt) + result.json -> all_pass & 10/10 PASS.
  2. TIFF (CMYK, 600 DPI, Deflate, 85x55 mm) -> all_pass & 10/10 PASS.
  3. Vector PDF (170x75 mm, Type 42 embedded fonts, flattened alpha, min linewidth 0.5 pt) -> all_pass & 10/10 PASS.
  4. Vector EPS (140x68 mm, auto-flattened alpha, Type 42 fonts, min linewidth 0.6 pt) -> all_pass & 10/10 PASS.
  5. Honest embedded low-res AxesImage audit -> verifies native effective PPI is reported honestly (all_pass=False).
  6. Adversarial fabricated preflight.json check -> verifies preflight_check.py catches E8 truthfulness violation.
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

    inspect_py = scripts_dir / "inspect_export_case.py"
    export_py = scripts_dir / "export_artwork.py"
    verify_py = scripts_dir / "preflight_check.py"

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
        # Test 1: TIFF (RGB, 300 DPI, LZW, 120x62 mm) + inspect + result.json
        # ------------------------------------------------------------------
        w1, o1 = root / "work1", root / "out_tiff_rgb"
        run_py(inspect_py, ["--input-dir", str(in_dir), "--work-dir", str(w1), "--case-json", str(case_json)])
        insp = json.loads((w1 / "inspection_report.json").read_text(encoding="utf-8"))
        assert "sample_plot.py" in insp["plot_script_candidates"]

        run_py(
            export_py,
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
        print("[PASS] Test 1: TIFF RGB 300 DPI LZW (120x62 mm, min lw 0.5 pt) + result.json (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 2: TIFF CMYK + Deflate + 600 DPI (85x55 mm)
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
        run_py(export_py, [str(req_cmyk_path), str(in_dir / "sample_plot.py"), str(o2), "--strict"])
        run_py(verify_py, ["--requirements", str(req_cmyk_path), "--output-dir", str(o2), "--strict"])
        pf2 = json.loads((o2 / "preflight.json").read_text(encoding="utf-8"))
        assert pf2["checks"]["color_mode"]["measured"] == "CMYK"
        assert pf2["checks"]["compression"]["measured"] == "deflate"
        print("[PASS] Test 2: TIFF CMYK 600 DPI Deflate (85x55 mm) verified (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 3: Vector PDF (170x75 mm, Type 42 embedded fonts, opaque alpha)
        # ------------------------------------------------------------------
        o3 = root / "out_pdf"
        run_py(
            export_py,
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
        print("[PASS] Test 3: Vector PDF (170x75 mm, Type 42 fonts, flattened alpha, vector ops) verified (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 4: Vector EPS (140x68 mm, auto-flattened alpha, min lw 0.6 pt)
        # ------------------------------------------------------------------
        o4 = root / "out_eps"
        run_py(
            export_py,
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
        print("[PASS] Test 4: Vector EPS (140x68 mm, Type 42 fonts, flattened alpha, min lw >= 0.6 pt) verified (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 5: Honest low-res embedded AxesImage audit (no fake high-res)
        # ------------------------------------------------------------------
        o5 = root / "out_lowres_honest"
        lowres_script = root / "lowres_plot.py"
        lowres_script.write_text(
            "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nimport numpy as np\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots(figsize=(4, 3))\n"
            "    ax.imshow(np.random.default_rng(0).random((48, 48)), cmap='viridis')\n"
            "    ax.set_title('Embedded 48x48 Low-Res Micrograph')\n"
            "    return fig\n",
            encoding="utf-8",
        )
        proc5 = run_py(export_py, [str(in_dir / "req_tiff_rgb_lzw.json"), str(lowres_script), str(o5)], expect_ok=True)
        pf5 = json.loads((o5 / "preflight.json").read_text(encoding="utf-8"))
        assert "embedded_raster_native_ppi" in pf5["checks"]
        assert pf5["checks"]["embedded_raster_native_ppi"]["pass"] is False
        assert pf5["all_pass"] is False
        print("[PASS] Test 5: Honest embedded low-res bitmap native PPI flagged accurately (all_pass=False)")

        # ------------------------------------------------------------------
        # Test 6: Adversarial fabricated preflight.json truthfulness catch
        # ------------------------------------------------------------------
        o6 = root / "out_tampered"
        shutil.copytree(o3, o6)
        pf_tamp = json.loads((o6 / "preflight.json").read_text(encoding="utf-8"))
        pf_tamp["file_sha256"] = "0" * 64
        pf_tamp["checks"]["physical_size_mm"]["measured"] = {"width_mm": 999.0, "height_mm": 999.0}
        (o6 / "preflight.json").write_text(json.dumps(pf_tamp, indent=2), encoding="utf-8")

        t_proc = run_py(
            verify_py,
            [
                "--requirements", str(in_dir / "req_pdf_vector.json"),
                "--output-dir", str(o6),
                "--strict",
                "--report-out", str(o6 / "verification_report.json"),
            ],
            expect_ok=False,
        )
        assert t_proc.returncode != 0
        trep = json.loads((o6 / "verification_report.json").read_text(encoding="utf-8"))
        statuses = {c["id"]: c["status"] for c in trep["checks"]}
        assert statuses["E8"] == "FAIL", f"Expected E8 FAIL on fabricated preflight.json, got {statuses}"
        print("[PASS] Test 6: Adversarial fabricated preflight.json caught by E8 truthfulness cross-check")

    print("\nALL 6 S06 SELF-TESTS PASSED SUCCESSFULLY.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
