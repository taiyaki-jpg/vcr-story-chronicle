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

## Claimed Day 1 final, not present in the supplied kit

The briefing claims Day 1 was completed and fully verified as 19 streams, 73 topics, and 10 events, including Kamito 16 scenes, Tsurugi 21, and Lauren Iroas 11. It also claims Tsurugi was expanded by comparing Lauren's transcript with a +195 second offset verified at three anchors.

The kit and repository data checked on 2026-12-14 instead contain 15 streams, 38 topics, and 6 events: Kamito 16, Tsurugi 1, Lauren 1. The HTML's embedded sample is not the claimed final either. Therefore:

- Do not call the current repository Day 1 data final or fully verified.
- Do not invent the missing final from the briefing's counts.
- Import the actual final files and evidence when supplied, then validate counts, IDs, timestamps, URLs, and evidence before replacing Day 1.
- The +195 second offset, if substantiated, applies only to that Day 1 pair of archives. Never reuse it for another Day or archive without new anchors.

## Deliberate differences from the briefing

- The briefing mentions a friend copy with Tsurugi initially `is_oshi: true`. The shared GitHub dataset instead keeps everyone `false`; each viewer sets a personal star in browser storage.
- The briefing allowed a verified clip URL as a topic `jump_url` when the original timestamp was unknown. The daily task does not: the viewer derives real time from the original stream's `start_iso + seconds`, so an unknown original timestamp would corrupt the timeline. Put such clips in the report's uncollected section.
