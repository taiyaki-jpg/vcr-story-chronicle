#!/usr/bin/env python3
"""Source probe for daily verification (candidate data only).

Everything this tool writes goes to ``work/`` (gitignored).  It never touches
``data/summary.json``; adopting a scene into the canonical dataset still
requires reading the time window yourself and recording it in the evidence
ledger described in automation/DAILY_TASK.md.

Subcommands
-----------
meta URL                     Archive id, channel, title, start, duration, chapters, caption langs.
captions URL                 Download Japanese captions (YouTube json3) to work/.
window FILE START END        Print timed caption/transcript lines in [START, END] seconds.
                             START/END accept seconds or H:MM:SS. --grep REGEX filters lines.
transcribe URL START END     Download only that audio window (needs ffmpeg) and run local ASR
                             (faster-whisper) -> work/<id>_<start>_<end>.transcript.json with
                             timestamps in archive seconds.  Use for Twitch VODs, which have no
                             captions.  Keep windows short (<= 15 min) on CPU.
chatstart URL                Estimate the YouTube archive's zero time from live-chat replay
                             (timestampUsec - videoOffsetTimeMsec), reading only the first part.
chatpeaks URL                Download YouTube live-chat replay to work/ and extract top activity /
                             laugh peaks as candidate timestamps (never writes to data/).
scan                         Scan all channels in config.json (flat-playlist) for recent candidate
                             VCR STORY archives and save the list to work/scan_*.json.

No cookies, logins, or access-control workarounds are used.  If a source refuses
anonymous access, report it as unavailable instead of working around it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"


def ytdlp() -> list[str]:
    exe = shutil.which("yt-dlp")
    base = [exe] if exe else [sys.executable, "-m", "yt_dlp"]
    if shutil.which("node") and not shutil.which("deno"):
        base += ["--js-runtimes", "node"]
    return base


def to_seconds(value: str) -> int:
    if re.fullmatch(r"\d+", value):
        return int(value)
    parts = [int(p) for p in value.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    h, m, s = parts
    return h * 3600 + m * 60 + s


def hms(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def video_id(url: str) -> str:
    m = re.search(r"twitch\.tv/videos/(\d+)", url)
    if m:
        return f"tw_{m.group(1)}"
    m = re.search(r"(?:v=|youtu\.be/|/live/)([\w-]{11})", url)
    if m:
        return f"yt_{m.group(1)}"
    raise SystemExit(f"cannot identify archive id from {url}")


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def fetch_info(url: str) -> dict:
    WORK.mkdir(exist_ok=True)
    res = run(ytdlp() + ["--skip-download", "--dump-single-json", "--no-warnings", url], timeout=180)
    if res.returncode != 0:
        raise SystemExit(f"yt-dlp failed (source unavailable anonymously?):\n{res.stderr.strip()[-1500:]}")
    info = json.loads(res.stdout)
    vid = video_id(url)
    slim = {k: info.get(k) for k in (
        "id", "title", "channel", "channel_id", "channel_url", "uploader", "uploader_id",
        "duration", "release_timestamp", "timestamp", "live_status", "was_live", "webpage_url",
        "thumbnail", "chapters")}
    slim["caption_langs"] = sorted((info.get("subtitles") or {}).keys())
    slim["auto_caption_ja"] = any(k.startswith("ja") for k in (info.get("automatic_captions") or {}))
    slim["heatmap_points"] = len(info.get("heatmap") or [])
    (WORK / f"{vid}.meta.json").write_text(json.dumps(slim, ensure_ascii=False, indent=2), encoding="utf-8")
    return slim


def cmd_meta(args: argparse.Namespace) -> int:
    info = fetch_info(args.url)
    start_ts = info.get("release_timestamp") or (info.get("timestamp") if "twitch" in args.url else None)
    start = datetime.fromtimestamp(start_ts, JST).isoformat() if start_ts else None
    print(f"id={info['id']} channel={info.get('channel') or info.get('uploader')} live_status={info.get('live_status')}")
    print(f"title={info.get('title')}")
    print(f"duration={hms(info['duration']) if info.get('duration') else None} ({info.get('duration')}s)")
    print(f"start={start or 'UNKNOWN (YouTube: try `chatstart`; never guess a round time)'}")
    print(f"thumbnail={info.get('thumbnail')}")
    print(f"chapters={len(info.get('chapters') or [])} heatmap_points={info['heatmap_points']}")
    print(f"captions={info['caption_langs']} auto_ja={info['auto_caption_ja']}")
    return 0


def cmd_captions(args: argparse.Namespace) -> int:
    WORK.mkdir(exist_ok=True)
    vid = video_id(args.url)
    res = run(ytdlp() + ["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "ja,ja-orig",
                         "--sub-format", "json3", "--no-warnings", "-o", str(WORK / f"{vid}.%(ext)s"), args.url],
              timeout=300)
    files = sorted(WORK.glob(f"{vid}.ja*.json3"))
    if not files:
        print(res.stderr.strip()[-1500:])
        print("NO CAPTIONS: archive has no Japanese captions yet (or is a Twitch VOD). Use `transcribe`.")
        return 1
    for f in files:
        print(f)
    return 0


def load_lines(path: Path) -> list[tuple[float, str]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json3":
        data = json.loads(text)
        out = []
        for ev in data.get("events", []):
            segs = "".join(s.get("utf8", "") for s in ev.get("segs") or []).strip()
            if segs:
                out.append((ev.get("tStartMs", 0) / 1000, segs.replace("\n", " ")))
        return out
    if path.name.endswith(".transcript.json"):
        data = json.loads(text)
        return [(seg["start"], seg["text"]) for seg in data["segments"]]
    if path.suffix == ".vtt":
        out = []
        for m in re.finditer(r"(\d+):(\d\d):(\d\d)\.\d+ --> [^\n]+\n(.+?)(?:\n\n|\Z)", text, re.S):
            out.append((int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), " ".join(m[4].split())))
        return out
    raise SystemExit(f"unsupported file: {path}")


def cmd_window(args: argparse.Namespace) -> int:
    start, end = to_seconds(args.start), to_seconds(args.end)
    if end - start > 5400:
        raise SystemExit("window longer than 1.5h; narrow it (DAILY_TASK.md section 3)")
    print(
        "# NOTE: captions/ASR are NOT speaker-diarized; verify POV speaker attribution and pre/post outcome (DAILY_TASK.md §3)",
        file=sys.stderr,
    )
    pattern = re.compile(args.grep) if args.grep else None
    for t, line in load_lines(Path(args.file)):
        if start <= t <= end and (not pattern or pattern.search(line)):
            print(f"{hms(t)} ({int(t)}s) {line}")
    return 0


def cmd_transcribe(args: argparse.Namespace) -> int:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is required for --download-sections")
    start, end = to_seconds(args.start), to_seconds(args.end)
    if end <= start or end - start > 1800:
        raise SystemExit("use a window of 1..1800 seconds")
    WORK.mkdir(exist_ok=True)
    vid = video_id(args.url)
    audio = WORK / f"{vid}_{start}_{end}.m4a"
    if not audio.exists():
        fmt = "Audio_Only/audio_only/bestaudio/worst"
        res = run(ytdlp() + ["-f", fmt, "--download-sections", f"*{start}-{end}", "--no-warnings",
                             "-o", str(audio), args.url], timeout=900)
        if res.returncode != 0 or not audio.exists():
            print(res.stderr.strip()[-1500:])
            return 1
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit("pip install faster-whisper (see .agents/environment.json)")
    import numpy as np

    # Decode with the ffmpeg CLI (PyAV builds vary and can break faster-whisper's decoder).
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(audio), "-f", "s16le",
                          "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
    samples = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(samples, language="ja", vad_filter=True, beam_size=1)
    rows = [{"start": round(start + s.start, 1), "end": round(start + s.end, 1), "text": s.text.strip()}
            for s in segments]
    out = WORK / f"{vid}_{start}_{end}.transcript.json"
    out.write_text(json.dumps({"source": args.url, "window": [start, end], "model": args.model,
                               "segments": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print(f"{hms(r['start'])} ({int(r['start'])}s) {r['text']}")
    print(f"-> {out}")
    return 0


def cmd_chatstart(args: argparse.Namespace) -> int:
    WORK.mkdir(exist_ok=True)
    vid = video_id(args.url)
    target = WORK / f"{vid}.live_chat.json"
    used_cache = target.exists()
    if not used_cache:
        proc = subprocess.Popen(ytdlp() + ["--skip-download", "--write-subs", "--sub-langs", "live_chat",
                                           "--no-warnings", "-o", str(WORK / f"{vid}.%(ext)s"), args.url],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            proc.wait(timeout=args.seconds)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait()
    files = [p for p in (target, Path(str(target) + ".part")) if p.exists()]
    if not files:
        print("no live chat replay available")
        return 1
    starts = []
    with files[0].open(encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            action = row.get("replayChatItemAction", {})
            off = int(action.get("videoOffsetTimeMsec", -1))
            if off <= 60_000:  # skip waiting-room chat at offset 0
                continue
            for a in action.get("actions", []):
                for item in a.get("addChatItemAction", {}).get("item", {}).values():
                    if item.get("timestampUsec"):
                        starts.append(int(item["timestampUsec"]) / 1e6 - off / 1000)
            if len(starts) >= 3000:
                break
    if not used_cache:
        for p in files:
            p.unlink()
    if not starts:
        print("live chat replay had no usable messages")
        return 1
    est = min(starts) if args.min else statistics.median(starts)
    print(f"archive_zero_estimate={datetime.fromtimestamp(est, JST).isoformat(timespec='seconds')} "
          f"(n={len(starts)}, spread={max(starts) - min(starts):.1f}s; chat latency makes this a few s late)")
    return 0


LAUGH_RE = re.compile(r"(草|ｗｗ|ww|笑|爆笑|神|やば|ヤバ|えぐ|エグ|おもろ|面白|！？|\?!|最高|天才)", re.I)
NOISE_ONLY_RE = re.compile(r"^[\sｗw草笑!！?？。、・…ー～~]+$", re.I)


def _extract_chat_text(renderer: dict) -> str:
    runs = (renderer.get("message") or {}).get("runs") or []
    parts = []
    for r in runs:
        if "text" in r:
            parts.append(r["text"])
        elif "emoji" in r:
            sc = r["emoji"].get("shortcuts") or []
            if sc:
                parts.append(sc[0])
    return "".join(parts).strip()


def cmd_chatpeaks(args: argparse.Namespace) -> int:
    WORK.mkdir(exist_ok=True)
    src = Path(args.target)
    if src.exists():
        chat_file = src
        vid = src.name.split(".")[0]
    else:
        vid = video_id(args.target)
        chat_file = WORK / f"{vid}.live_chat.json"
        if not chat_file.exists():
            res = run(
                ytdlp() + ["--skip-download", "--write-subs", "--sub-langs", "live_chat",
                           "--no-warnings", "-o", str(WORK / f"{vid}.%(ext)s"), args.target],
                timeout=args.timeout,
            )
            if not chat_file.exists():
                part = Path(str(chat_file) + ".part")
                if part.exists():
                    chat_file = part
                else:
                    print(res.stderr.strip()[-1500:])
                    print("no live chat replay available")
                    return 1

    bucket = max(10, args.bucket)
    bins: dict[int, dict] = {}
    starts: list[float] = []
    total_msgs = 0

    with chat_file.open(encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            action = row.get("replayChatItemAction", {})
            off_ms = int(action.get("videoOffsetTimeMsec", -1))
            if off_ms <= 0:
                continue
            sec = off_ms // 1000
            b = (sec // bucket) * bucket
            for a in action.get("actions", []):
                item = a.get("addChatItemAction", {}).get("item", {})
                if len(starts) < 3000 and off_ms > 60_000:
                    for v in item.values():
                        if isinstance(v, dict) and v.get("timestampUsec"):
                            starts.append(int(v["timestampUsec"]) / 1e6 - off_ms / 1000)
                            break
                renderer = item.get("liveChatTextMessageRenderer")
                if not renderer:
                    continue
                text = _extract_chat_text(renderer)
                if not text:
                    continue
                total_msgs += 1
                entry = bins.get(b)
                if entry is None:
                    entry = {"total": 0, "laugh": 0, "samples": [], "fallback": []}
                    bins[b] = entry
                entry["total"] += 1
                if LAUGH_RE.search(text):
                    entry["laugh"] += 1
                clean = " ".join(text.split())[:48]
                if not NOISE_ONLY_RE.match(clean) and len(clean) >= 3:
                    if len(entry["samples"]) < 40:
                        entry["samples"].append(clean)
                elif len(entry["fallback"]) < 10:
                    entry["fallback"].append(clean)

    if not bins:
        print("no chat messages found in replay")
        return 1

    totals = [v["total"] for v in bins.values()]
    med = statistics.median(totals) or 1.0
    ranked = sorted(
        bins.items(),
        key=lambda kv: kv[1]["total"] + 0.5 * kv[1]["laugh"],
        reverse=True,
    )

    picked = []
    for b_sec, info in ranked:
        if any(abs(b_sec - p["seconds"]) < args.min_gap for p in picked):
            continue
        score = round(info["total"] + 0.5 * info["laugh"], 1)
        samples = info["samples"][:3] if info["samples"] else info["fallback"][:3]
        picked.append({
            "seconds": b_sec,
            "time_str": hms(b_sec),
            "total": info["total"],
            "laugh": info["laugh"],
            "ratio_vs_median": round(info["total"] / med, 2),
            "score": score,
            "samples": samples,
        })
        if len(picked) >= args.top:
            break

    picked.sort(key=lambda x: x["seconds"])
    start_est = (
        datetime.fromtimestamp(statistics.median(starts), JST).isoformat(timespec="seconds")
        if starts else None
    )
    out = WORK / f"{vid}.chatpeaks.json"
    out.write_text(
        json.dumps(
            {
                "source": args.target,
                "archive_zero_estimate": start_est,
                "total_messages": total_msgs,
                "bucket_seconds": bucket,
                "median_per_bucket": med,
                "peaks": picked,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"messages={total_msgs} buckets={len(bins)} median/{bucket}s={med:.1f} start={start_est}")
    for p in picked:
        sample_str = " / ".join(p["samples"])
        print(f"{p['time_str']} ({p['seconds']:5d}s) msg={p['total']:3d} laugh={p['laugh']:3d} "
              f"(x{p['ratio_vs_median']:.1f}) | {sample_str}")
    print(f"-> {out}")
    return 0


def _scan_one_streamer(s_cfg: dict, latest: int, keywords: list[str], include_all: bool) -> dict:
    name = s_cfg.get("name", "")
    url = (s_cfg.get("url") or "").strip()
    platform = s_cfg.get("platform") or ("twitch" if "twitch.tv" in url else "youtube")
    if not url:
        return {"name": name, "platform": platform, "ok": False, "error": "empty url", "items": []}
    cmd = ytdlp() + ["--flat-playlist", "--dump-json", "--no-warnings", "--playlist-end", str(latest), url]
    try:
        res = run(cmd, timeout=60)
    except subprocess.TimeoutExpired:
        return {"name": name, "platform": platform, "ok": False, "error": "timeout", "items": []}
    if res.returncode != 0 and not res.stdout.strip():
        err = (res.stderr.strip().splitlines() or ["yt-dlp failed"])[-1]
        return {"name": name, "platform": platform, "ok": False, "error": err[:160], "items": []}
    kw_lower = [k.lower() for k in keywords]
    items = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ent = json.loads(line)
        except ValueError:
            continue
        title = ent.get("title") or ""
        matched = (not kw_lower) or any(k in title.lower() for k in kw_lower)
        if not include_all and not matched:
            continue
        vid = str(ent.get("id") or "")
        v_url = ent.get("webpage_url") or ent.get("url") or ""
        if not v_url.startswith("http") and vid:
            if platform == "twitch":
                v_url = f"https://www.twitch.tv/videos/{vid.lstrip('v')}"
            else:
                v_url = f"https://www.youtube.com/watch?v={vid}"
        dur = ent.get("duration")
        items.append({
            "name": name,
            "platform": platform,
            "role_id": s_cfg.get("role_id", "other"),
            "id": vid,
            "title": title,
            "url": v_url,
            "duration": hms(dur) if isinstance(dur, (int, float)) and dur > 0 else "",
            "duration_sec": int(dur) if isinstance(dur, (int, float)) else None,
            "live_status": ent.get("live_status") or "",
            "matched": matched,
        })
    return {"name": name, "platform": platform, "ok": True, "error": "", "items": items}


def cmd_scan(args: argparse.Namespace) -> int:
    import concurrent.futures

    WORK.mkdir(exist_ok=True)
    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = ROOT / cfg_path
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    keywords = cfg.get("title_keywords") or ["VCR STORY", "VCRSTORY", "VCR GTA", "VCRGTA"]
    streamers = cfg.get("streamers") or []
    if args.only:
        needle = args.only.lower()
        streamers = [
            s for s in streamers
            if needle in str(s.get("name", "")).lower()
            or any(needle in str(a).lower() for a in (s.get("aliases") or []))
        ]
    if not streamers:
        print("no matching streamers in config")
        return 1

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(_scan_one_streamer, s, args.latest, keywords, args.all) for s in streamers]
        for fut in futs:
            results.append(fut.result())

    ok_count = sum(1 for r in results if r["ok"])
    candidates = [it for r in results for it in r["items"]]
    errors = [r for r in results if not r["ok"]]

    stamp = datetime.now(JST).strftime("%Y%m%d_%H%M%S")
    out = WORK / f"scan_{stamp}.json"
    out.write_text(
        json.dumps(
            {
                "scanned_at": datetime.now(JST).isoformat(timespec="seconds"),
                "config": str(cfg_path.name),
                "streamers_checked": len(streamers),
                "streamers_ok": ok_count,
                "errors": [{"name": e["name"], "error": e["error"]} for e in errors],
                "candidates": candidates,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"checked={len(streamers)} ok={ok_count} errors={len(errors)} candidates={len(candidates)}")
    for it in candidates:
        mark = "*" if it["matched"] else " "
        print(f"  [{mark}] {it['name']} ({it['platform']}/{it['role_id']}) {it['duration'] or '--:--:--'} | {it['title'][:56]} | {it['url']}")
    for e in errors:
        print(f"  [ERR] {e['name']}: {e['error']}")
    print(f"-> {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("meta"); p.add_argument("url"); p.set_defaults(fn=cmd_meta)
    p = sub.add_parser("captions"); p.add_argument("url"); p.set_defaults(fn=cmd_captions)
    p = sub.add_parser("window"); p.add_argument("file"); p.add_argument("start"); p.add_argument("end")
    p.add_argument("--grep"); p.set_defaults(fn=cmd_window)
    p = sub.add_parser("transcribe"); p.add_argument("url"); p.add_argument("start"); p.add_argument("end")
    p.add_argument("--model", default="small"); p.set_defaults(fn=cmd_transcribe)
    p = sub.add_parser("chatstart"); p.add_argument("url"); p.add_argument("--seconds", type=int, default=40)
    p.add_argument("--min", action="store_true", help="use earliest estimate instead of median")
    p.set_defaults(fn=cmd_chatstart)
    p = sub.add_parser("chatpeaks"); p.add_argument("target", help="YouTube URL or local .live_chat.json")
    p.add_argument("--bucket", type=int, default=30, help="bin size in seconds (default: 30)")
    p.add_argument("--top", type=int, default=25, help="number of candidate peaks (default: 25)")
    p.add_argument("--min-gap", type=int, default=180, help="minimum seconds between peaks (default: 180)")
    p.add_argument("--timeout", type=int, default=600, help="download timeout seconds (default: 600)")
    p.set_defaults(fn=cmd_chatpeaks)
    p = sub.add_parser("scan", help="Scan config.json channels for candidate VCR STORY archives")
    p.add_argument("--config", default="config.json")
    p.add_argument("--latest", type=int, default=3, help="recent items per channel (default: 3)")
    p.add_argument("--workers", type=int, default=4, help="parallel workers (default: 4)")
    p.add_argument("--only", help="filter to streamers matching this substring")
    p.add_argument("--all", action="store_true", help="include videos not matching title_keywords")
    p.set_defaults(fn=cmd_scan)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
