# Repository rules

- This is a public GitHub Pages site. Never commit secrets, cookies, tokens, private account data, or long transcript dumps.
- `data/summary.json` is the cumulative canonical v3 dataset. `data/summary_data.js` is generated from it with `python3 tools/sync_summary_js.py`; never edit the JS copy by hand.
- Read `automation/HANDOFF.md` for project intent and the known Day 1 file discrepancy. Daily research runs must follow `automation/DAILY_TASK.md` exactly. Accuracy and direct timestamp verification outrank scene counts.
- Auto-captions and Whisper ASR are **not speaker-diarized**: nearby VC/proximity voices mix into the POV streamer's text. Never assume a prominent quote belongs to the POV streamer; verify who spoke each line (pronouns, turn-taking, solo monologues) and confirm the actual outcome across wide pre/post context (±2–3 min) before accepting a topic. If speaker attribution is ambiguous, drop the claim or topic instead of guessing.
- Never extrapolate unconfirmed machine names, vehicle models, numbers, or outcomes beyond verified source evidence, and never determine whether a stream is still LIVE from cached browse/search pages instead of live source metadata (`tools/source_probe.py meta` / `chatstart`).
- Before committing data, run `tools/validate_summary.py` with the target Day and its evidence ledger. Do not commit failing data to the default branch.
- `summarize_streams.py` is a legacy metadata/chapter/heatmap collector. Its output is unverified candidate data and must not overwrite the canonical dataset.
- Shared data keeps every `is_oshi` value `false`; personal pins, watched state, memos, and mutes belong in each viewer's browser storage.
- Preserve previous Days and unrelated changes. A partial rerun must not delete streams it did not research.
- Daily runs must never modify `tools/validate_summary.py`, CI workflows, or the audit rules in `automation/DAILY_TASK.md` to make data pass. Fix or drop the data instead, and report validator bugs separately.
- Every agent run in this repository follows `automation/AGENT_RULES.md`: honest failure outranks filled-in success, claims carry reproducible evidence, tests and validators are never edited to pass, and every report ends with its unverified/low-confidence/dropped items.
