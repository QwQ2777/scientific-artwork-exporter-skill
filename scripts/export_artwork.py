#!/usr/bin/env python3
"""Compatibility entry-point forwarding to the Skill-root standalone export_artwork.py.

Both invocations work identically:
    python3 "${SKILL_DIR}/export_artwork.py" <requirements.json> <plot_script.py> <output_dir>
    python3 "${SKILL_DIR}/scripts/export_artwork.py" <requirements.json> <plot_script.py> <output_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from export_artwork import *  # noqa: F401, F403, E402
from export_artwork import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
