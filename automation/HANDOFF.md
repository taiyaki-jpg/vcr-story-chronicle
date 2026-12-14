# Handoff context and known discrepancy

This file records the original Gemini briefing supplied on 2026-12-14, separated into project intent and claims that have not yet been verified against files in this repository.

## Intent

- VCR STORY Chronicle tracks multiple VCR STORY streamers by time, faction, and multi-POV event.
- Kamito is the top research priority. Hiiragi Tsurugi is also a priority for the other regular viewer.
- Shared descriptions stay neutral and readable from each streamer's own point of view. Personal pins, mutes, watched state, bookmarks, and memos belong in browser storage.
- Do not use 「特化」 in titles, headings, or README text. Keep ordinary filenames such as `summary.json` and `index.html`.
- Discover candidates through X and clips, then verify every JSON topic against the original stream transcript/captions, or a co-present YouTube view with an offset proven by at least three anchors.
- One topic is one scene. Do not mix time periods or confuse direct encounters with hearsay.
- Target density is Kamito and Tsurugi at 15-20 scenes each, close partners around 10, and 20-25 streams / 70-100 scenes / 8-12 major events overall. Accuracy still outranks counts.

## Day 1 final file

The first kit contained an older 15-stream / 38-topic / 6-event dataset. The actual final JSON was supplied separately later on 2026-12-14 and imported after structural validation: 19 streams, 73 topics, 10 events, including Kamito 16 scenes, Tsurugi 21, and Lauren Iroas 11. The supplied copy had Tsurugi `is_oshi: true`; the shared dataset normalizes everyone to `false`. One stream's topics were sorted chronologically. `tools/validate_summary.py --day 1` passes with no errors or warnings.

That structural pass does not independently prove every scene description. No evidence ledger or offset-anchor record was supplied with the JSON. The briefing claims Tsurugi was expanded by comparing Lauren's transcript with a +195 second offset verified at three anchors, and their recorded start times do differ by exactly 195 seconds, but the three anchors themselves are not in this repository.

- Treat the imported file as the supplied Day 1 final, not as independently re-verified by this repository.
- Several start times and durations are round values; correct them only from source metadata, not by guessing.
- The 2026-12-14 setup pilot (`reports/setup-pilot.md`) measured the Day 1 Tsurugi/Lauren offset at +138 seconds from five anchors, not +195, and found their recorded start times about 27 minutes later than source metadata (Tsurugi `2026-12-13T18:03:16+09:00`, `08:02:01`; Lauren chat-derived `2026-12-13T18:05:30+09:00`). Day 1 data has not yet been corrected for this; do it as a separate verified correction, not silently inside a daily run. Never reuse either offset for another Day or archive.
- `config.json` now has 19 streamers after Vodka, Ibrahim, Sendo Yuuhi, and Shibuya Hal were added from archive metadata during setup.

## Deliberate differences from the briefing

- The briefing mentions a friend copy with Tsurugi initially `is_oshi: true`. The shared GitHub dataset instead keeps everyone `false`; each viewer sets a personal star in browser storage.
- The briefing allowed a verified clip URL as a topic `jump_url` when the original timestamp was unknown. The daily task does not: the viewer derives real time from the original stream's `start_iso + seconds`, so an unknown original timestamp would corrupt the timeline. Put such clips in the report's uncollected section.
