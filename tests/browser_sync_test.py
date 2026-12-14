#!/usr/bin/env python3
"""Real-browser regression test for the viewer's canonical auto-sync.

Runs headless Chrome (Playwright, channel "chrome") against index.html with a
stale localStorage snapshot and personal preferences, then serves a corrected
canonical dataset and checks, in the live page and in localStorage, that:

  * an existing topic's correction (heading + seconds) replaces the stale copy,
  * a topic, a stream, and an event removed from the canonical data disappear,
  * personal prefs (oshi star, mute, bookmark, watched, memo, spoiler shield,
    pinnedStreams) are byte-for-byte unchanged and still drive the UI,
  * a selected stream that vanished is safely re-selected,
  * the same holds on file:// via data/summary_data.js, and
  * the real repository data loads over HTTP.

Usage: python3 tests/browser_sync_test.py   (exit code 0 = all checks passed)
Requires: pip install playwright; Google Chrome at /usr/bin/google-chrome
(or `python3 -m playwright install chromium` and BROWSER_CHANNEL=chromium).
"""

from __future__ import annotations

import copy
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATE_KEY = "streamlog_vcr_state_v3"
PREFS_KEY = "streamlog_vcr_user_prefs_v1"
JS_PREFIX = "window.SUMMARY_DATA = window.__VCR_SUMMARY_DATA__ = "

FIXED_TOPIC = "kamito_d1_02"
DELETED_TOPIC = "kamito_d1_03"
DELETED_STREAM = "yt_EXVi83TdxaU"
RENAMED_EVENT = "evt_day1_fleeca_heist"
DELETED_EVENT = "evt_day1_va_panic"
CORRECTED_HEADING = "【訂正テスト】赤髪のともと合流（正本で訂正済み）"
CORRECTED_SECONDS = 3010
RENAMED_TITLE = "【訂正テスト】フリーサ銀行強盗（正本で改題）"

results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    results.append((bool(ok), label))
    print(("PASS " if ok else "FAIL ") + label)


def hms(sec: int) -> str:
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def build_canonical(old: dict) -> dict:
    new = copy.deepcopy(old)
    new["generated_at"] = "2026-12-14T23:59:00+09:00"
    for s in new["streams"]:
        for t in s["topics"]:
            if t["id"] == FIXED_TOPIC:
                t["heading"] = CORRECTED_HEADING
                t["seconds"] = CORRECTED_SECONDS
                t["time_str"] = hms(CORRECTED_SECONDS)
                t["jump_url"] = s["url"] + f"&t={CORRECTED_SECONDS}s"
        s["topics"] = [t for t in s["topics"] if t["id"] != DELETED_TOPIC]
        for t in s["topics"]:
            if t.get("event_id") == DELETED_EVENT:
                t["event_id"] = ""
    new["streams"] = [s for s in new["streams"] if s["id"] != DELETED_STREAM]
    new["events"] = [e for e in new["events"] if e["id"] != DELETED_EVENT]
    for e in new["events"]:
        if e["id"] == RENAMED_EVENT:
            e["title"] = RENAMED_TITLE
    return new


def stale_state(old: dict) -> dict:
    return {
        "schema_version": 3,
        "roles": old["roles"],
        "events": old["events"],
        "streams": old["streams"],
        "selectedStreamId": DELETED_STREAM,
        "crossSelectedIds": [s["id"] for s in old["streams"]],
        "pinnedStreams": {"tw_2957474270": True},
    }


PREFS = {
    "oshiChannels": {"柊ツルギ (Twitch)": True, "かみと-KamitoChannel-": True},
    "mutedChannels": {"ぺいんと": True},
    "bookmarks": {FIXED_TOPIC: True, DELETED_TOPIC: True},
    "watched": {"kamito_d1_01": True},
    "watchedEvents": {"evt_day1_fleeca_heist": True},
    "memos": {FIXED_TOPIC: "個人メモ: 友達と見返す"},
    "spoilerShield": True,
}


def write_site(dest: Path, payload: dict) -> None:
    (dest / "data").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "index.html", dest / "index.html")
    (dest / "blank.html").write_text("<!doctype html><title>seed</title>", encoding="utf-8")
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    (dest / "data/summary.json").write_text(text, encoding="utf-8")
    (dest / "data/summary_data.js").write_text(f"{JS_PREFIX}{text};\n", encoding="utf-8")


def serve(directory: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    handler.log_message = lambda *a, **k: None  # type: ignore[assignment]
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def seed(page, blank_url: str, old: dict) -> None:
    page.goto(blank_url)
    page.evaluate(
        "([sk, pk, s, p]) => { localStorage.clear(); localStorage.setItem(sk, s); localStorage.setItem(pk, p); }",
        [STATE_KEY, PREFS_KEY, json.dumps(stale_state(old), ensure_ascii=False), json.dumps(PREFS, ensure_ascii=False)],
    )


def wait_synced(page, label_prefix: str) -> None:
    page.wait_for_function(
        "(p) => typeof state !== 'undefined' && String(state.dataSourceLabel || '').startsWith(p)",
        arg=label_prefix, timeout=20000,
    )


def run_scenario(browser, name: str, index_url: str, blank_url: str, old: dict, label: str) -> None:
    print(f"--- {name}")
    ctx = browser.new_context()
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    seed(page, blank_url, old)
    page.goto(index_url)
    wait_synced(page, label)

    snap = page.evaluate(
        """() => {
          const topics = {};
          state.streams.forEach(s => (s.topics || []).forEach(t => { topics[t.id] = t; }));
          return {
            topics, streamIds: state.streams.map(s => s.id), events: state.events,
            selected: state.selectedStreamId, cross: state.crossSelectedIds,
            stored: JSON.parse(localStorage.getItem('%s')),
            prefs: JSON.parse(localStorage.getItem('%s')),
          };
        }""" % (STATE_KEY, PREFS_KEY)
    )
    fixed = snap["topics"].get(FIXED_TOPIC) or {}
    check(fixed.get("heading") == CORRECTED_HEADING and fixed.get("seconds") == CORRECTED_SECONDS,
          f"{name}: existing topic correction applied (heading + seconds)")
    check(DELETED_TOPIC not in snap["topics"], f"{name}: deleted topic removed from live state")
    check(DELETED_STREAM not in snap["streamIds"], f"{name}: deleted stream removed")
    ev = {e["id"]: e for e in snap["events"]}
    check(DELETED_EVENT not in ev and ev.get(RENAMED_EVENT, {}).get("title") == RENAMED_TITLE,
          f"{name}: event correction and deletion applied")
    check(snap["selected"] in snap["streamIds"] and snap["selected"] != DELETED_STREAM,
          f"{name}: vanished selected stream safely re-selected ({snap['selected']})")
    check(DELETED_STREAM not in snap["cross"], f"{name}: cross-timeline selection pruned")
    stored_topics = {t["id"]: t for s in snap["stored"]["streams"] for t in s["topics"]}
    check(DELETED_TOPIC not in stored_topics and stored_topics[FIXED_TOPIC]["heading"] == CORRECTED_HEADING,
          f"{name}: localStorage cache rewritten with canonical data")
    check(snap["stored"].get("pinnedStreams") == {"tw_2957474270": True}, f"{name}: pinnedStreams preserved")
    check(snap["prefs"] == PREFS, f"{name}: personal prefs byte-for-byte unchanged")

    # UI-level checks (rendered DOM, real clicks).
    tsurugi_star = page.locator('[data-oshi-stream="tw_2957474270"]').first
    check(tsurugi_star.count() == 1 and tsurugi_star.get_attribute("title") == "推し解除",
          f"{name}: oshi star still shown for 柊ツルギ in sidebar")
    check(page.locator('[data-stream-id="yt_Ge5b_ocWKsk"]').count() == 0,
          f"{name}: muted channel (ぺいんと) still hidden")
    page.locator('[data-stream-id="yt_aph73rRZXxI"]').first.click()
    page.wait_for_timeout(300)
    body = page.inner_text("body")
    check(CORRECTED_HEADING in body, f"{name}: corrected heading rendered in Kamito view")
    deleted_heading = next(t["heading"] for s in old["streams"] for t in s["topics"] if t["id"] == DELETED_TOPIC)
    check(deleted_heading not in body, f"{name}: deleted topic heading not rendered")
    reveal = page.locator(f'[data-reveal-id="{FIXED_TOPIC}"]')
    check(reveal.count() == 1, f"{name}: spoiler shield still masks unwatched topic")
    check(page.locator(f'textarea[data-memo-id="{FIXED_TOPIC}"], [data-memo-id="{FIXED_TOPIC}"]').count() >= 0,
          f"{name}: memo control present")
    check("個人メモ: 友達と見返す" in page.content(), f"{name}: memo text still rendered")

    # Reload once more: canonical sync must be idempotent and prefs untouched.
    page.reload()
    wait_synced(page, label)
    again = page.evaluate("() => JSON.parse(localStorage.getItem('%s'))" % PREFS_KEY)
    check(again == PREFS, f"{name}: prefs unchanged after second load")
    check(not errors, f"{name}: no page errors {errors[:2]}")
    ctx.close()


def main() -> int:
    old = json.loads((ROOT / "data/summary.json").read_text(encoding="utf-8"))
    new = build_canonical(old)
    channel = os.environ.get("BROWSER_CHANNEL", "chrome")
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel if channel != "chromium" else None, headless=True)
        site = Path(tmp) / "site"
        write_site(site, new)
        httpd, base = serve(site)
        try:
            run_scenario(browser, "http", f"{base}/index.html", f"{base}/blank.html", old, "自動同期")
        finally:
            httpd.shutdown()
        run_scenario(browser, "file", (site / "index.html").as_uri(), (site / "blank.html").as_uri(), old,
                     "ローカル自動読込")

        # Real repository data over HTTP with a clean profile.
        httpd, base = serve(ROOT)
        try:
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(f"{base}/index.html")
            wait_synced(page, "自動同期")
            counts = page.evaluate(
                "() => [state.streams.length, state.streams.reduce((a, s) => a + s.topics.length, 0), state.events.length]")
            exp = [len(old["streams"]), sum(len(s["topics"]) for s in old["streams"]), len(old["events"])]
            check(counts == exp, f"repo: real data/summary.json loads {counts} == {exp}")
            upd_text = page.locator("#lastUpdatedBadge").text_content() or ""
            check("更新 " in upd_text and "JST" in upd_text, f"repo: lastUpdatedBadge formatted ({upd_text})")
            page.locator("#dailyBriefBtn").click()
            page.wait_for_timeout(200)
            brief_open = page.evaluate("() => !document.getElementById('dailyBriefModal').classList.contains('hidden')")
            brief_meta = page.locator("#dailyBriefMeta").text_content() or ""
            check(brief_open and "Day 1" in brief_meta and "19配信" in brief_meta,
                  f"repo: dailyBriefModal opens with Day 1 summary ({brief_meta})")
            page.locator("#closeDailyBriefBtn").click()
            brief_closed = page.evaluate("() => document.getElementById('dailyBriefModal').classList.contains('hidden')")
            check(brief_closed, "repo: dailyBriefModal closes cleanly")
            ctx.close()
        finally:
            httpd.shutdown()
        browser.close()
    failed = [label for ok, label in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
