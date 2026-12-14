#!/usr/bin/env python3
"""Regenerate data/summary_data.js from the canonical data/summary.json."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
payload = json.loads((ROOT / "data/summary.json").read_text(encoding="utf-8"))
text = json.dumps(payload, ensure_ascii=False, indent=2)
(ROOT / "data/summary_data.js").write_text(
    "// Auto-generated from data/summary.json — do not edit by hand.\n"
    f"window.SUMMARY_DATA = window.__VCR_SUMMARY_DATA__ = {text};\n",
    encoding="utf-8",
)
print("synced data/summary_data.js")
