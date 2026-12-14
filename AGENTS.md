# Repository rules

- This is a public GitHub Pages site. Never commit secrets, cookies, tokens, private account data, or long transcript dumps.
- `data/summary.json` is the cumulative canonical v3 dataset. `data/summary_data.js` is generated from it with `python3 tools/sync_summary_js.py`; never edit the JS copy by hand.
- Read `automation/HANDOFF.md` for project intent and the known Day 1 file discrepancy. Daily research runs must follow `automation/DAILY_TASK.md` exactly. Accuracy and direct timestamp verification outrank scene counts.
- Before committing data, run `tools/validate_summary.py` with the target Day and its evidence ledger. Do not commit failing data to the default branch.
- `summarize_streams.py` is a legacy metadata/chapter/heatmap collector. Its output is unverified candidate data and must not overwrite the canonical dataset.
- Shared data keeps every `is_oshi` value `false`; personal pins, watched state, memos, and mutes belong in each viewer's browser storage.
- Preserve previous Days and unrelated changes. A partial rerun must not delete streams it did not research.
