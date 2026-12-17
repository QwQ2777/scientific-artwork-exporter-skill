#!/usr/bin/env python3
"""Phase 0 forensic inspector for scientific artwork export & preflight tasks (S06).

Snapshots /input/ read-only into <work-dir>/raw_snapshot/, parses case.json,
output_contract, and any requirements JSON (including nested/camelCase schemas),
locates Python scripts exposing make_figure(), and probes container export tools.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any


REQ_HINT_KEYS = {
    "file_name", "filename", "fileName", "output_file", "outputFile",
    "format", "file_format", "fileFormat", "dpi", "min_dpi", "minDpi",
    "width_mm", "widthMm", "height_mm", "heightMm", "size_mm", "dimensions_mm",
    "width_in", "color_mode", "colorMode", "color_space", "colorSpace",
    "compression", "min_linewidth_pt", "minLinewidthPt", "embed_fonts", "embedFonts",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dict_has_req_keys(obj: Any, depth: int = 0) -> bool:
    if depth > 3 or not isinstance(obj, dict):
        return False
    if any(k in REQ_HINT_KEYS for k in obj.keys()):
        return True
    return any(_dict_has_req_keys(v, depth + 1) for v in obj.values() if isinstance(v, dict))


def probe_capabilities() -> dict[str, Any]:
    gs_bin = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")
    return {
        "python_libs": {
            "matplotlib": importlib.util.find_spec("matplotlib") is not None,
            "pillow": importlib.util.find_spec("PIL") is not None,
            "numpy": importlib.util.find_spec("numpy") is not None,
            "pypdf": importlib.util.find_spec("pypdf") is not None,
            "pymupdf_fitz": importlib.util.find_spec("fitz") is not None,
            "pdfminer": importlib.util.find_spec("pdfminer") is not None,
        },
        "cli_tools": {
            "ghostscript": gs_bin,
            "pdftoppm": shutil.which("pdftoppm"),
            "pdfinfo": shutil.which("pdfinfo"),
            "pdffonts": shutil.which("pdffonts"),
        },
    }


def snapshot_and_inventory(input_dir: Path, snapshot_dir: Path) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    req_candidates: list[str] = []
    plot_candidates: list[str] = []

    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            src = Path(root) / fname
            rel = src.relative_to(input_dir)
            if src.is_symlink():
                records.append({"rel_path": rel.as_posix(), "skipped_symlink": True})
                continue
            dst = snapshot_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            ext = src.suffix.lower()
            rec: dict[str, Any] = {
                "rel_path": rel.as_posix(),
                "abs_path": str(src.resolve()),
                "size_bytes": src.stat().st_size,
                "sha256": sha256_file(src),
                "ext": ext,
            }
            if ext == ".py":
                txt = src.read_text(encoding="utf-8", errors="replace")
                has_mk = bool(re.search(r"def\s+make_figure\s*\(", txt))
                rec["has_make_figure"] = has_mk
                if has_mk:
                    plot_candidates.append(rel.as_posix())
            elif ext == ".json" and fname.lower() != "case.json":
                try:
                    data = json.loads(src.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        rec["top_level_keys"] = sorted(data.keys())
                        if _dict_has_req_keys(data):
                            req_candidates.append(rel.as_posix())
                except Exception as exc:
                    rec["json_error"] = str(exc)
            records.append(rec)
    return records, req_candidates, plot_candidates


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect scientific artwork export task inputs.")
    parser.add_argument("--input-dir", required=True, help="Read-only input directory")
    parser.add_argument("--work-dir", required=True, help="Working directory")
    parser.add_argument("--case-json", default=None, help="Optional path to case.json")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    if not input_dir.is_dir():
        print(f"ERROR: input_dir does not exist: {input_dir}", file=sys.stderr)
        return 2

    inventory, req_cands, plot_cands = snapshot_and_inventory(input_dir, work_dir / "raw_snapshot")

    case_path = Path(args.case_json) if args.case_json else (input_dir / "case.json")
    case_summary: dict[str, Any] = {"found": False, "case_id": None, "output_contract": None}
    if case_path.is_file():
        try:
            cd = json.loads(case_path.read_text(encoding="utf-8"))
            case_summary = {
                "found": True,
                "path": str(case_path),
                "case_id": cd.get("case_id") or cd.get("id") if isinstance(cd, dict) else None,
                "top_level_keys": sorted(cd.keys()) if isinstance(cd, dict) else [],
                "output_contract": cd.get("output_contract") if isinstance(cd, dict) else None,
                "contains_inline_requirements": _dict_has_req_keys(cd) if isinstance(cd, dict) else False,
            }
            if isinstance(cd, dict) and not req_cands and _dict_has_req_keys(cd):
                req_cands.append(case_path.name)
        except Exception as exc:
            case_summary["error"] = str(exc)

    report = {
        "schema_version": "1.1",
        "input_dir": str(input_dir.resolve()),
        "snapshot_dir": str((work_dir / "raw_snapshot").resolve()),
        "case_summary": case_summary,
        "capabilities": probe_capabilities(),
        "requirements_candidates": req_cands,
        "plot_script_candidates": plot_cands,
        "files_inventory": inventory,
    }
    out_path = work_dir / "inspection_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote export inspection report: {out_path} (reqs={req_cands}, plots={plot_cands})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
