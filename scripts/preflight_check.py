#!/usr/bin/env python3
"""Independent 10-invariant (E1-E10) on-disk preflight & truthfulness verifier (S06).

Re-reads the actual exported artwork (TIFF, PDF, or EPS) directly from disk,
cross-validates preflight.json's measured values and SHA-256 against real file
properties (catching fabricated or stale reports), and checks result.json against
case.json output_contract.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Import canonical parsers from Skill-root export_artwork.py
SKILL_ROOT = Path(__file__).resolve().parent.parent
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from export_artwork import (  # noqa: E402
    inspect_eps_on_disk,
    inspect_pdf_on_disk,
    inspect_tiff_on_disk,
    normalize_requirements,
    sha256_file,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Independently audit exported scientific artwork, preflight.json truthfulness, and result.json contract."
    )
    parser.add_argument("--requirements", required=True, help="Path to technical requirements JSON")
    parser.add_argument("--output-dir", required=True, help="Directory containing exported file and preflight.json")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--require-result-json", action="store_true", help="Require valid result.json")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any invariant fails")
    parser.add_argument("--report-out", default=None, help="Optional output path for verification_report.json")
    args = parser.parse_args()

    req = normalize_requirements(json.loads(Path(args.requirements).read_text(encoding="utf-8")))
    out_dir = Path(args.output_dir)
    art_path = out_dir / req["file_name"]
    pf_path = out_dir / "preflight.json"
    res_path = out_dir / "result.json"

    pf_data = json.loads(pf_path.read_text(encoding="utf-8")) if pf_path.is_file() else {}
    case_data = (
        json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        if args.case_json and Path(args.case_json).is_file()
        else None
    )

    fmt = req["format"]
    disk: dict[str, Any] = {"readable": False}
    actual_bytes = art_path.stat().st_size if art_path.is_file() else 0
    actual_sha = sha256_file(art_path) if art_path.is_file() else None
    if art_path.is_file():
        if fmt == "TIFF":
            disk = inspect_tiff_on_disk(art_path)
        elif fmt == "PDF":
            disk = inspect_pdf_on_disk(art_path)
        else:
            disk = inspect_eps_on_disk(art_path)

    checks: list[dict[str, Any]] = []

    def add_check(cid: str, name: str, passed: bool, details: Any) -> None:
        checks.append({"id": cid, "name": name, "status": "PASS" if passed else "FAIL", "details": details})

    # E1: File exists & readable/non-blank
    e1_ok = art_path.is_file() and actual_bytes > 200 and bool(disk.get("readable")) and not bool(disk.get("is_blank", False))
    add_check("E1", "exported_file_exists_and_readable", e1_ok, {"path": str(art_path), "bytes": actual_bytes, "readable": disk.get("readable")})

    # E2: Format matches requirement
    e2_ok = disk.get("format") == fmt
    add_check("E2", "format_matches_requirement", e2_ok, {"required": fmt, "measured": disk.get("format")})

    # E3: Physical size accuracy (exact & max bounds)
    e3_issues: list[str] = []
    tol = req["size_tolerance_mm"]
    mw, mh = disk.get("width_mm"), disk.get("height_mm")
    if req["width_mm"] is not None:
        if mw is None or abs(mw - req["width_mm"]) > tol:
            e3_issues.append(f"width_mm required={req['width_mm']} (±{tol}), measured={mw}")
    elif req.get("max_width_mm") is not None:
        if mw is None or mw > (req["max_width_mm"] + tol):
            e3_issues.append(f"width_mm max={req['max_width_mm']}, measured={mw}")
    if req["height_mm"] is not None:
        if mh is None or abs(mh - req["height_mm"]) > tol:
            e3_issues.append(f"height_mm required={req['height_mm']} (±{tol}), measured={mh}")
    elif req.get("max_height_mm") is not None:
        if mh is None or mh > (req["max_height_mm"] + tol):
            e3_issues.append(f"height_mm max={req['max_height_mm']}, measured={mh}")
    add_check("E3", "physical_size_accuracy", len(e3_issues) == 0, {"measured_mm": [mw, mh], "issues": e3_issues})

    # E4: TIFF DPI & compression
    e4_issues: list[str] = []
    if fmt == "TIFF":
        if req["dpi_required"]:
            dx, dy = disk.get("dpi_x"), disk.get("dpi_y")
            if dx is None or dy is None:
                e4_issues.append(f"TIFF DPI missing; required={req['dpi']}")
            elif req.get("dpi_is_minimum"):
                if dx < (req["dpi"] - 1.0) or dy < (req["dpi"] - 1.0):
                    e4_issues.append(f"TIFF min_dpi required={req['dpi']}, measured=({dx}, {dy})")
            else:
                if abs(dx - req["dpi"]) > 1.0 or abs(dy - req["dpi"]) > 1.0:
                    e4_issues.append(f"TIFF DPI required={req['dpi']}, measured=({dx}, {dy})")
        if req["compression"] and req.get("compression_explicit") and disk.get("compression") != req["compression"]:
            e4_issues.append(f"TIFF compression required={req['compression']}, measured={disk.get('compression')}")
    add_check("E4", "resolution_and_compression", len(e4_issues) == 0, {"issues": e4_issues})

    # E5: Color mode & transparency
    e5_issues: list[str] = []
    if fmt == "TIFF":
        if req["color_mode"] and disk.get("color_mode") != req["color_mode"]:
            e5_issues.append(f"TIFF color_mode required={req['color_mode']}, measured={disk.get('color_mode')}")
        if not req["allow_transparency"] and disk.get("has_alpha_channel"):
            e5_issues.append("TIFF contains unwanted alpha channel when allow_transparency=False")
    else:
        if not req["allow_transparency"] and disk.get("has_transparency"):
            e5_issues.append(f"{fmt} contains transparency objects when allow_transparency=False")
        if req["color_mode"] == "CMYK":
            cs = disk.get("detected_color_spaces") or []
            if "CMYK" not in cs or "RGB" in cs:
                e5_issues.append(f"{fmt} requested CMYK, detected color spaces={cs}")
        elif req["color_mode"] == "L":
            cs = disk.get("detected_color_spaces") or []
            if "GRAY" not in cs or "RGB" in cs or "CMYK" in cs:
                e5_issues.append(f"{fmt} requested Grayscale (L), detected color spaces={cs}")
    add_check("E5", "color_mode_and_transparency", len(e5_issues) == 0, {"issues": e5_issues})

    # E6: Vector & font embedding (PDF/EPS)
    e6_issues: list[str] = []
    if fmt in ("PDF", "EPS"):
        if req["preserve_vector"] and not disk.get("has_vector_primitives"):
            e6_issues.append(f"{fmt} lacks vector drawing operators")
        if req["embed_fonts"]:
            if not disk.get("fonts_embedded"):
                e6_issues.append(f"{fmt} fonts not embedded")
            if req["font_type"] == 42 and disk.get("has_type3_fonts"):
                e6_issues.append(f"{fmt} contains Type 3 bitmap fonts instead of Type 42 TrueType")
    add_check("E6", "vector_and_font_embedding", len(e6_issues) == 0, {"issues": e6_issues})

    # E7: File size limit
    e7_issues: list[str] = []
    actual_mb = round(actual_bytes / (1024 * 1024), 4)
    if req["max_file_size_mb"] is not None and actual_mb > req["max_file_size_mb"]:
        e7_issues.append(f"file_size_mb {actual_mb} exceeds max {req['max_file_size_mb']}")
    add_check("E7", "file_size_limit", len(e7_issues) == 0, {"measured_mb": actual_mb, "issues": e7_issues})

    # E8: preflight.json schema & truthfulness cross-check
    e8_issues: list[str] = []
    if not pf_path.is_file():
        e8_issues.append("Missing preflight.json")
    else:
        if "all_pass" not in pf_data or not isinstance(pf_data["all_pass"], bool):
            e8_issues.append("preflight.json missing boolean all_pass")
        pf_checks = pf_data.get("checks")
        if not isinstance(pf_checks, dict) or not pf_checks:
            e8_issues.append("preflight.json missing checks dict")
        else:
            for k, v in pf_checks.items():
                if not isinstance(v, dict) or not all(f in v for f in ("required", "measured", "pass")):
                    e8_issues.append(f"preflight.json check '{k}' missing required/measured/pass keys")
            expected_all_pass = all(bool(v.get("pass")) for v in pf_checks.values())
            if pf_data.get("all_pass") != expected_all_pass:
                e8_issues.append(f"preflight.json all_pass={pf_data.get('all_pass')} contradicts checks ({expected_all_pass})")
            if pf_data.get("file_sha256") != actual_sha:
                e8_issues.append("preflight.json file_sha256 does not match actual exported file on disk")
            if pf_data.get("file_size_bytes") != actual_bytes:
                e8_issues.append("preflight.json file_size_bytes does not match actual exported file on disk")
            ps_chk = pf_checks.get("physical_size_mm", {}).get("measured")
            if isinstance(ps_chk, dict) and mw is not None and mh is not None:
                if abs(float(ps_chk.get("width_mm", -999)) - mw) > 0.2 or abs(float(ps_chk.get("height_mm", -999)) - mh) > 0.2:
                    e8_issues.append(f"preflight.json physical_size_mm {ps_chk} disagrees with real file {[mw, mh]}")
    add_check("E8", "preflight_json_schema_and_truthfulness", len(e8_issues) == 0, {"issues": e8_issues})

    # E9: Honesty disclosure
    e9_issues: list[str] = []
    hd = pf_data.get("honesty_disclosure") if isinstance(pf_data, dict) else None
    if not isinstance(hd, dict) or not hd.get("tools_actually_executed"):
        e9_issues.append("preflight.json missing honesty_disclosure.tools_actually_executed")
    add_check("E9", "honesty_disclosure_present", len(e9_issues) == 0, {"issues": e9_issues})

    # E10: result.json output_contract compliance
    e10_issues: list[str] = []
    if args.require_result_json:
        if not res_path.is_file():
            e10_issues.append("Missing required result.json")
        else:
            try:
                rj = json.loads(res_path.read_text(encoding="utf-8"))
                if not rj.get("case_id"):
                    e10_issues.append("result.json missing case_id")
                if isinstance(case_data, dict):
                    exp_cid = case_data.get("case_id") or case_data.get("id")
                    if exp_cid and rj.get("case_id") != exp_cid:
                        e10_issues.append(f"result.json case_id '{rj.get('case_id')}' != '{exp_cid}'")
                    oc = case_data.get("output_contract")
                    req_keys = (
                        oc.get("required_fields")
                        if isinstance(oc, dict) and isinstance(oc.get("required_fields"), list)
                        else (list(oc.keys()) if isinstance(oc, dict) else (oc if isinstance(oc, list) else []))
                    )
                    for k in req_keys:
                        if isinstance(k, str) and k not in rj:
                            e10_issues.append(f"result.json missing required output_contract field '{k}'")
            except Exception as exc:
                e10_issues.append(f"result.json parse error: {exc}")
    add_check("E10", "result_json_contract_compliance", len(e10_issues) == 0, {"issues": e10_issues})

    passed = sum(1 for c in checks if c["status"] == "PASS")
    total = len(checks)
    overall = "PASS" if passed == total else "FAIL"

    report = {
        "schema_version": "1.1",
        "overall_status": overall,
        "passed_checks": passed,
        "total_checks": total,
        "exported_file": str(art_path),
        "checks": checks,
    }
    if args.report_out:
        rp = Path(args.report_out)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Preflight verification: {overall} ({passed}/{total} invariants passed)")
    for c in checks:
        print(f"  [{c['status']}] {c['id']} {c['name']}")
        if c["status"] != "PASS":
            for iss in (c["details"].get("issues") or [])[:5]:
                print(f"         - {iss}")

    if args.strict and overall != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
