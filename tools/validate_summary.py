#!/usr/bin/env python3
"""Validate VCR STORY Chronicle v3 data before it is committed.

This checks structure and internal consistency only.  It cannot prove that a
scene description is true; automation/DAILY_TASK.md requires a separate
evidence ledger for every newly researched topic.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
JS_PREFIX = "window.SUMMARY_DATA = window.__VCR_SUMMARY_DATA__ = "


def hms(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def parse_hms(value: str) -> int | None:
    m = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)", value or "")
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def parse_t(value: str) -> int | None:
    if re.fullmatch(r"\d+s?", value or ""):
        return int(value.rstrip("s"))
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", value or "")
    if not m or not any(m.groups()):
        return None
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def video_key(url: str, platform: str) -> str | None:
    p = urlparse(url or "")
    if platform == "youtube":
        values = parse_qs(p.query).get("v")
        if values:
            return values[0]
        m = re.search(r"(?:youtu\.be/|/live/|/shorts/)([\w-]+)", url or "")
        return m.group(1) if m else None
    if platform == "twitch":
        m = re.search(r"/videos/(\d+)", p.path)
        return m.group(1) if m else None
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=str(ROOT / "data/summary.json"))
    ap.add_argument("--js", default=str(ROOT / "data/summary_data.js"))
    ap.add_argument("--day", type=int, help="also report counts for this Day")
    ap.add_argument("--evidence", help="evidence JSON that must cover --day topics")
    args = ap.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    def err(msg: str) -> None:
        errors.append(msg)

    json_path, js_path = Path(args.json), Path(args.js)
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"FAIL: cannot read {json_path}: {exc}")
        return 1

    # The local-file copy must be exactly the same payload, not merely similar.
    try:
        js = js_path.read_text(encoding="utf-8").strip()
        # Allow leading // comment lines, then require the dual assignment.
        lines = [x for x in js.splitlines() if not x.lstrip().startswith("//")]
        body = "\n".join(lines).strip()
        if not body.startswith(JS_PREFIX) or not body.endswith(";"):
            err(f"{js_path}: expected `{JS_PREFIX}...;`")
        else:
            js_data = json.loads(body[len(JS_PREFIX) : -1])
            if js_data != data:
                err("summary.json and summary_data.js payloads differ")
    except Exception as exc:
        err(f"cannot validate {js_path}: {exc}")

    if data.get("schema_version") != 3:
        err("schema_version must be 3")
    for key in ("generated_at", "server_start_date", "roles", "events", "streams"):
        if key not in data:
            err(f"missing top-level key: {key}")
    try:
        generated = datetime.fromisoformat(str(data.get("generated_at", "")))
        if generated.tzinfo is None:
            err("generated_at must include a timezone")
    except ValueError:
        err("generated_at is not ISO 8601")

    roles = data.get("roles") or []
    events = data.get("events") or []
    streams = data.get("streams") or []
    role_ids = [r.get("id") for r in roles]
    if len(role_ids) != len(set(role_ids)) or not all(role_ids):
        err("role ids must be present and unique")
    role_set = set(role_ids)

    event_by_id = {}
    for event in events:
        eid = event.get("id")
        if not eid or eid in event_by_id:
            err(f"event id missing or duplicated: {eid!r}")
            continue
        event_by_id[eid] = event
        if not isinstance(event.get("day"), int) or event["day"] < 1:
            err(f"{eid}: day must be a positive integer")
        if not str(event.get("title") or "").strip() or not str(event.get("summary") or "").strip():
            err(f"{eid}: title and summary are required")
        bad = set(event.get("role_ids") or []) - role_set
        if bad:
            err(f"{eid}: unknown role_ids {sorted(bad)}")
        heat = event.get("heat")
        if not isinstance(heat, (int, float)) or not 0 <= heat <= 100:
            err(f"{eid}: heat must be 0..100")

    stream_ids: set[str] = set()
    topic_ids: set[str] = set()
    day_topic_ids: set[str] = set()
    for stream in streams:
        sid = stream.get("id")
        if not sid or sid in stream_ids:
            err(f"stream id missing or duplicated: {sid!r}")
            continue
        stream_ids.add(sid)
        platform = stream.get("platform")
        if platform not in {"youtube", "twitch"}:
            err(f"{sid}: platform must be youtube or twitch")
        if stream.get("role_id") not in role_set:
            err(f"{sid}: unknown role_id {stream.get('role_id')!r}")
        if stream.get("is_oshi") is not False:
            err(f"{sid}: shared data must keep is_oshi=false (personal pins live in localStorage)")
        if not isinstance(stream.get("day"), int) or stream["day"] < 1:
            err(f"{sid}: day must be a positive integer")
        for key in ("channel", "title", "start_iso", "url"):
            if not str(stream.get(key) or "").strip():
                err(f"{sid}: {key} is required")
        start = None
        try:
            start = datetime.fromisoformat(str(stream.get("start_iso", "")))
            if start.tzinfo is None:
                err(f"{sid}: start_iso must include a timezone")
                start = None
        except ValueError:
            err(f"{sid}: start_iso is not ISO 8601")

        # Day is assigned from the stream start, with a 06:00 JST boundary.
        if start and data.get("server_start_date"):
            try:
                y, m, d = map(int, str(data["server_start_date"]).split("-"))
                anchor = datetime(y, m, d, 6, tzinfo=JST)
                expected = max(1, (start.astimezone(JST) - anchor).days + 1)
                if stream.get("day") != expected:
                    err(f"{sid}: day={stream.get('day')} but start_iso implies Day {expected}")
            except Exception:
                err("server_start_date must be YYYY-MM-DD")

        duration = parse_hms(str(stream.get("duration") or ""))
        if stream.get("duration") and duration is None:
            err(f"{sid}: duration must be HH:MM:SS")
        source_key = video_key(str(stream.get("url") or ""), str(platform))
        if not source_key:
            err(f"{sid}: cannot identify the source video from url")

        previous = -1
        for topic in stream.get("topics") or []:
            tid = topic.get("id")
            if not tid or tid in topic_ids:
                err(f"{sid}: topic id missing or duplicated: {tid!r}")
                continue
            topic_ids.add(tid)
            if args.day is not None and stream.get("day") == args.day:
                day_topic_ids.add(tid)
            seconds = topic.get("seconds")
            if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < 0:
                err(f"{tid}: seconds must be a non-negative integer")
                continue
            if topic.get("time_str") != hms(seconds):
                err(f"{tid}: time_str {topic.get('time_str')!r} != {hms(seconds)}")
            if seconds < previous:
                warnings.append(f"{sid}: topics are not in chronological order at {tid}")
            previous = seconds
            if duration is not None and seconds > duration:
                err(f"{tid}: seconds {seconds} exceeds stream duration {duration}")
            jump = str(topic.get("jump_url") or "")
            t_values = parse_qs(urlparse(jump).query).get("t") or []
            if len(t_values) != 1 or parse_t(t_values[0]) != seconds:
                err(f"{tid}: jump_url t= does not equal {seconds}s: {jump}")
            if video_key(jump, str(platform)) != source_key:
                err(f"{tid}: jump_url is not the original stream; unverified clips belong in the report, not JSON topics")
            if topic.get("role_id") not in role_set:
                err(f"{tid}: unknown role_id {topic.get('role_id')!r}")
            event_id = topic.get("event_id", "")
            if event_id:
                if event_id not in event_by_id:
                    err(f"{tid}: unknown event_id {event_id!r}")
                elif event_by_id[event_id].get("day") != stream.get("day"):
                    err(f"{tid}: event Day differs from stream Day")
            if not str(topic.get("heading") or "").strip() or not str(topic.get("summary") or "").strip():
                err(f"{tid}: heading and summary are required")
            for key in ("involved", "tags"):
                if not isinstance(topic.get(key), list) or not all(isinstance(x, str) for x in topic[key]):
                    err(f"{tid}: {key} must be a list of strings")
            heat = topic.get("heat")
            if not isinstance(heat, (int, float)) or not 0 <= heat <= 100:
                err(f"{tid}: heat must be 0..100")
            image = str(topic.get("image") or "").strip()
            if not image:
                warnings.append(f"{tid}: image thumbnail URL is empty")
            elif not (image.startswith("https://") or image.startswith("http://") or image.startswith("data:image/")):
                err(f"{tid}: image must be an http(s) URL or data:image URI")
            if seconds and seconds % 1800 == 0:
                warnings.append(f"{tid}: suspiciously round timestamp {hms(seconds)}; confirm it was directly verified")

    # Anti-reward-hack gate (Day 5+; earlier Days predate it): an event must be
    # one incident, not an all-night theme bucket.  Its displayed time_range
    # must cover the real times of its topics, and the real span must fit in
    # three hours.  Widening the label instead of splitting the event fails.
    def clock_minutes(value: str) -> int | None:
        m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", value.strip())
        if not m:
            return None
        h = int(m.group(1))
        return (h + 24 if h < 6 else h) * 60 + int(m.group(2))

    try:
        y0, m0, d0 = map(int, str(data.get("server_start_date", "")).split("-"))
        epoch = datetime(y0, m0, d0, 6, tzinfo=JST)
    except Exception:
        epoch = None
    if epoch:
        for event in events:
            if not isinstance(event.get("day"), int) or event["day"] < 5:
                continue
            eid = event["id"]
            members = []
            for stream in streams:
                try:
                    start = datetime.fromisoformat(str(stream.get("start_iso", "")))
                except ValueError:
                    continue
                for topic in stream.get("topics") or []:
                    if topic.get("event_id") == eid and isinstance(topic.get("seconds"), int):
                        anchor = epoch + timedelta(days=event["day"] - 1)
                        real = start.astimezone(JST) + timedelta(seconds=topic["seconds"])
                        members.append((stream.get("id"), (real - anchor).total_seconds() / 60 + 360))
            if len(members) < 2 or len({x[0] for x in members}) < 2:
                err(f"{eid}: multi-POV event needs topics from at least 2 streams")
                continue
            lo, hi = min(x[1] for x in members), max(x[1] for x in members)
            if hi - lo > 180:
                err(f"{eid}: real topic span is {hi - lo:.0f} min (>180); split theme buckets into incidents or drop event_id")
            parts = re.split(r"[〜~\-]", str(event.get("time_range") or ""))
            bounds = [clock_minutes(x) for x in parts] if len(parts) == 2 else [None]
            if len(bounds) != 2 or None in bounds:
                err(f"{eid}: time_range must be HH:MM〜HH:MM")
            else:
                a, b = bounds
                if b < a:
                    b += 1440
                if lo < a - 15 or hi > b + 15:
                    err(f"{eid}: topics fall outside displayed time_range {event.get('time_range')!r} (real span {lo:.0f}..{hi:.0f} clock-min)")

    day_topic_seconds: dict[str, int] = {}
    for stream in streams:
        if args.day is not None and stream.get("day") == args.day:
            for topic in stream.get("topics") or []:
                if topic.get("id") and isinstance(topic.get("seconds"), int):
                    day_topic_seconds[topic["id"]] = topic["seconds"]

    if args.evidence:
        if args.day is None:
            err("--evidence requires --day")
        else:
            try:
                evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
                rows = evidence.get("topics") if isinstance(evidence, dict) else evidence
                by_id = {r.get("topic_id"): r for r in rows or []}
                missing = day_topic_ids - set(by_id)
                extra = set(by_id) - day_topic_ids
                if missing:
                    err(f"evidence missing {len(missing)} Day {args.day} topics: {sorted(missing)[:10]}")
                if extra:
                    warnings.append(f"evidence has {len(extra)} ids not in Day {args.day} JSON")
                checks = [str(r.get("speaker_check") or "").strip() for r in rows or []]
                dup = sorted({c for c in checks if c and checks.count(c) > 1})
                if dup:
                    err(f"evidence speaker_check must be topic-specific, not copy-pasted ({len(dup)} duplicated text(s))")
                for tid in day_topic_ids & set(by_id):
                    row = by_id[tid]
                    ver = row.get("verification")
                    if ver not in {"own_transcript", "own_captions", "verified_offset"}:
                        err(f"{tid}: evidence verification must be own_transcript, own_captions, or verified_offset")
                    checked = row.get("checked_seconds")
                    if not (
                        isinstance(checked, list)
                        and len(checked) == 2
                        and all(isinstance(x, int) and not isinstance(x, bool) for x in checked)
                        and 0 <= checked[0] < checked[1]
                    ):
                        err(f"{tid}: evidence checked_seconds must be [start, end] with 0 <= start < end")
                    else:
                        span = checked[1] - checked[0]
                        t_sec = day_topic_seconds.get(tid)
                        if ver in {"own_captions", "own_transcript"} and t_sec is not None:
                            if not (checked[0] <= t_sec <= checked[1]):
                                err(f"{tid}: topic seconds {t_sec}s is outside checked_seconds {checked}")
                        if ver == "own_captions" and span < 120:
                            warnings.append(
                                f"{tid}: checked_seconds span is only {span}s (<120s); widen pre/post context to verify speaker attribution"
                            )
                        elif ver == "own_transcript" and span < 60:
                            warnings.append(
                                f"{tid}: checked_seconds span is only {span}s (<60s); confirm speaker attribution & outcome"
                            )
                    if ver == "verified_offset":
                        anchors = row.get("offset_anchors")
                        if not isinstance(anchors, list) or len(anchors) < 3:
                            err(f"{tid}: verified_offset requires offset_anchors with >= 3 anchors")
                        else:
                            offsets = []
                            for a in anchors:
                                if all(isinstance(a.get(k), int) for k in ("target_seconds", "reference_seconds", "offset_seconds")):
                                    if abs(a["target_seconds"] - a["reference_seconds"] - a["offset_seconds"]) > 1:
                                        err(f"{tid}: offset anchor arithmetic does not hold: {a}")
                                    offsets.append(a["offset_seconds"])
                            if offsets and max(offsets) - min(offsets) > 2:
                                err(f"{tid}: offset anchors disagree by {max(offsets) - min(offsets)}s (>2s)")
                    if not row.get("sources"):
                        err(f"{tid}: evidence sources are required")
                    if not str(row.get("note") or "").strip():
                        err(f"{tid}: evidence note is required")
                    if args.day >= 2:
                        sc = str(row.get("speaker_check") or "").strip()
                        if len(sc) < 12:
                            err(
                                f"{tid}: evidence speaker_check (>=12 chars) is required for Day 2+ to document POV speaker attribution"
                            )
            except Exception as exc:
                err(f"cannot validate evidence: {exc}")

    print(f"streams={len(streams)} topics={len(topic_ids)} events={len(events)}")
    if args.day is not None:
        day_streams = [s for s in streams if s.get("day") == args.day]
        print(
            f"Day {args.day}: streams={len(day_streams)} topics={len(day_topic_ids)} "
            f"events={sum(1 for e in events if e.get('day') == args.day)}"
        )
        for s in sorted(day_streams, key=lambda x: x.get("channel", "")):
            print(f"  {s.get('channel')}: {len(s.get('topics') or [])} topics")
    for warning in warnings:
        print(f"WARN: {warning}")
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        print(f"FAIL: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1
    print(f"PASS: 0 errors, {len(warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
