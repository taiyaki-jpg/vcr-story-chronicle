#!/usr/bin/env python3
"""Local viewer + Live Radar server for VCR STORY Chronicle (zero API keys).

Serves the static viewer (index.html, data/, etc.) on http://127.0.0.1:8765 and
adds a lightweight `/api/live-radar` JSON endpoint that polls public YouTube
channel `/streams` pages and public Twitch channel pages for the streamers in
`config.json`.

Features:
- Live status, stream title, concurrent viewer counts (YouTube), and start time
- Rolling viewer history (last 60 snapshots) to detect sudden viewer surges
  (#1 Live Event Radar) and viewer gainers/losers (#37 Viewer Flow)
- No cookies, no logins, no private/undocumented APIs; strictly public pages +
  optional yt-dlp metadata for live Twitch stream titles.

Usage:
  python3 tools/live_radar_server.py --port 8765
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import functools
import http.server
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

JST = datetime.timezone(datetime.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"


def _parse_int(text: str) -> int | None:
    if not text:
        return None
    s = text.replace(",", "").replace(" ", "")
    m_man = re.search(r"([0-9]+(?:\.[0-9]+)?)万", s)
    if m_man:
        return int(round(float(m_man.group(1)) * 10000))
    m_k = re.search(r"([0-9]+(?:\.[0-9]+)?)[kK]", s)
    if m_k:
        return int(round(float(m_k.group(1)) * 1000))
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else None


def _extract_yt_live(data: dict) -> dict | None:
    """Walk ytInitialData for a currently-LIVE lockupViewModel or videoRenderer."""
    found: dict | None = None

    def walk(obj):
        nonlocal found
        if found is not None:
            return
        if isinstance(obj, dict):
            # 2025/2026 YouTube lockupViewModel
            cid = obj.get("contentId")
            if isinstance(cid, str) and len(cid) == 11 and "contentImage" in obj:
                blob = json.dumps(obj.get("contentImage", {}), ensure_ascii=False)
                if "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE" in blob or '"imageName":"LIVE"' in blob:
                    meta = (obj.get("metadata") or {}).get("lockupMetadataViewModel") or {}
                    title = ((meta.get("title") or {}).get("content")) or ""
                    rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
                    viewers = None
                    for row in rows:
                        for part in row.get("metadataParts") or []:
                            txt = ((part.get("text") or {}).get("content")) or part.get("accessibilityLabel") or ""
                            if any(k in txt for k in ("視聴中", "watching")):
                                viewers = _parse_int(txt)
                                break
                    found = {
                        "video_id": cid,
                        "title": title,
                        "viewers": viewers,
                        "url": f"https://www.youtube.com/watch?v={cid}",
                        "thumbnail": f"https://i.ytimg.com/vi/{cid}/hqdefault.jpg",
                    }
                    return
            # Legacy videoRenderer fallback
            vid = obj.get("videoId")
            if isinstance(vid, str) and len(vid) == 11 and "title" in obj:
                badges = json.dumps(obj.get("badges") or obj.get("thumbnailOverlays") or [], ensure_ascii=False)
                if '"style":"LIVE"' in badges or '"style": "LIVE"' in badges:
                    runs = (obj.get("title") or {}).get("runs") or []
                    title = "".join(r.get("text", "") for r in runs)
                    v_runs = (obj.get("viewCountText") or {}).get("runs") or []
                    v_txt = "".join(r.get("text", "") for r in v_runs) or (obj.get("viewCountText") or {}).get("simpleText", "")
                    found = {
                        "video_id": vid,
                        "title": title,
                        "viewers": _parse_int(v_txt) if any(k in v_txt for k in ("視聴中", "watching")) else None,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                    }
                    return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)
    return found


def probe_youtube(streamer: dict) -> dict:
    url = (streamer.get("url") or "").strip()
    if not url:
        return {"is_live": False, "error": "no url"}
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja,en;q=0.9"})
    try:
        html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "ignore")
    except Exception as exc:
        return {"is_live": False, "error": str(exc)[:100]}
    m = re.search(r"var ytInitialData = (\{.+?\});</script>", html)
    if not m:
        return {"is_live": False, "error": "no ytInitialData"}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return {"is_live": False, "error": "bad json"}
    live = _extract_yt_live(data)
    if not live:
        return {"is_live": False}
    return {"is_live": True, **live}


def probe_twitch(streamer: dict) -> dict:
    url = (streamer.get("url") or "").strip()
    m = re.search(r"twitch\.tv/([^/?#]+)", url)
    if not m:
        return {"is_live": False, "error": "bad twitch url"}
    login = m.group(1)
    ch_url = f"https://www.twitch.tv/{login}"
    req = urllib.request.Request(ch_url, headers={"User-Agent": UA})
    try:
        html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "ignore")
    except Exception as exc:
        return {"is_live": False, "error": str(exc)[:100]}
    if '"isLiveBroadcast":true' not in html:
        return {"is_live": False}

    title = f"{streamer.get('name', login)} (Twitch LIVE)"
    started_iso = None
    exe = shutil.which("yt-dlp")
    cmd = [exe] if exe else [sys.executable, "-m", "yt_dlp"]
    try:
        res = subprocess.run(
            cmd + ["--skip-download", "--dump-single-json", "--no-warnings", ch_url],
            capture_output=True, text=True, timeout=12,
        )
        if res.returncode == 0 and res.stdout.strip():
            info = json.loads(res.stdout)
            title = info.get("description") or info.get("title") or title
            if info.get("timestamp"):
                started_iso = datetime.datetime.fromtimestamp(info["timestamp"], JST).isoformat(timespec="seconds")
    except Exception:
        pass
    return {
        "is_live": True,
        "video_id": f"tw_{login}",
        "title": title,
        "viewers": None,
        "url": ch_url,
        "thumbnail": "",
        "started_iso": started_iso,
    }


class RadarState:
    def __init__(self, config_path: Path, poll_interval: int = 60):
        self.config_path = config_path
        self.poll_interval = poll_interval
        self.lock = threading.Lock()
        self.history: list[dict] = []  # list of {ts, viewers_by_name, live_names}
        self.latest: dict = {
            "polled_at": None,
            "polling": False,
            "streamers_checked": 0,
            "live_count": 0,
            "vcr_live_count": 0,
            "total_yt_viewers": 0,
            "live_streams": [],
            "alerts": [],
            "flow": {"gainers": [], "losers": [], "window_seconds": 0},
            "timeline": [],
        }
        self._poll_done = threading.Event()
        self._poll_done.set()

    def poll_once(self, wait: bool = True) -> dict:
        with self.lock:
            if self.latest.get("polling"):
                ev = self._poll_done
            else:
                self.latest["polling"] = True
                self._poll_done = threading.Event()
                ev = None

        if ev is not None:
            if wait:
                ev.wait(timeout=25.0)
            with self.lock:
                return dict(self.latest)

        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
            streamers = cfg.get("streamers") or []
            keywords = [k.lower() for k in (cfg.get("title_keywords") or ["VCR STORY", "VCRSTORY", "VCR GTA", "VCRGTA"])]

            def check_one(s: dict) -> dict:
                pf = s.get("platform") or ("twitch" if "twitch.tv" in (s.get("url") or "") else "youtube")
                res = probe_twitch(s) if pf == "twitch" else probe_youtube(s)
                title = res.get("title") or ""
                is_vcr = any(k in title.lower() for k in keywords) or ("gta" in title.lower())
                return {
                    "name": s.get("name", ""),
                    "platform": pf,
                    "role_id": s.get("role_id", "other"),
                    "faction": s.get("faction", ""),
                    "is_live": bool(res.get("is_live")),
                    "is_vcr": is_vcr,
                    "video_id": res.get("video_id", ""),
                    "title": title,
                    "viewers": res.get("viewers"),
                    "url": res.get("url") or s.get("url", ""),
                    "thumbnail": res.get("thumbnail", ""),
                    "started_iso": res.get("started_iso"),
                    "error": res.get("error", ""),
                }

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                checked = list(pool.map(check_one, streamers))

            now_ts = time.time()
            now_iso = datetime.datetime.fromtimestamp(now_ts, JST).isoformat(timespec="seconds")
            live = [r for r in checked if r["is_live"]]
            live.sort(key=lambda r: (1 if r["is_vcr"] else 0, r["viewers"] or 0), reverse=True)

            viewers_map = {r["name"]: r["viewers"] for r in live if isinstance(r["viewers"], int)}
            live_names = {r["name"] for r in live}
            total_yt = sum(viewers_map.values())

            with self.lock:
                self.history.append({
                    "ts": now_ts,
                    "label": datetime.datetime.fromtimestamp(now_ts, JST).strftime("%H:%M"),
                    "total_yt_viewers": total_yt,
                    "live_count": len(live),
                    "viewers": viewers_map,
                    "live_names": sorted(live_names),
                })
                if len(self.history) > 60:
                    self.history = self.history[-60:]

                # Compare against a snapshot ~3..5 min ago (or earliest available)
                baseline = None
                for snap in reversed(self.history[:-1]):
                    if now_ts - snap["ts"] >= 150:
                        baseline = snap
                        break
                if baseline is None and len(self.history) >= 2:
                    baseline = self.history[0]

                alerts = []
                gainers = []
                losers = []
                win_sec = 0

                if baseline is not None:
                    win_sec = int(now_ts - baseline["ts"])
                    prev_v = baseline["viewers"]
                    prev_names = set(baseline["live_names"])
                    for r in live:
                        nm = r["name"]
                        cur = r["viewers"]
                        if nm not in prev_names and r["is_vcr"]:
                            alerts.append({
                                "kind": "started",
                                "name": nm,
                                "delta": cur or 0,
                                "pct": None,
                                "title": r["title"],
                                "url": r["url"],
                                "reason": f"{nm} が VCR 配信を開始",
                            })
                        if isinstance(cur, int) and nm in prev_v:
                            delta = cur - prev_v[nm]
                            pct = round(100.0 * delta / max(1, prev_v[nm]), 1)
                            r["delta"] = delta
                            r["delta_pct"] = pct
                            if delta >= 150:
                                gainers.append({"name": nm, "delta": delta, "pct": pct, "viewers": cur, "url": r["url"]})
                            elif delta <= -150:
                                losers.append({"name": nm, "delta": delta, "pct": pct, "viewers": cur, "url": r["url"]})
                            if (delta >= 1200) or (delta >= 400 and pct >= 15.0):
                                alerts.append({
                                    "kind": "surge",
                                    "name": nm,
                                    "delta": delta,
                                    "pct": pct,
                                    "title": r["title"],
                                    "url": r["url"],
                                    "reason": f"{nm} 同接急増 +{delta:,} (+{pct}%)",
                                })
                    # Also note streams that ended in the window as flow sources
                    for ended_nm in sorted(prev_names - live_names):
                        lost = prev_v.get(ended_nm)
                        if lost and lost >= 300:
                            losers.append({"name": f"{ended_nm} (配信終了)", "delta": -lost, "pct": -100.0, "viewers": 0, "url": ""})

                gainers.sort(key=lambda x: x["delta"], reverse=True)
                losers.sort(key=lambda x: x["delta"])

                self.latest = {
                    "polled_at": now_iso,
                    "polling": False,
                    "streamers_checked": len(checked),
                    "live_count": len(live),
                    "vcr_live_count": sum(1 for r in live if r["is_vcr"]),
                    "total_yt_viewers": total_yt,
                    "live_streams": live,
                    "alerts": alerts[:10],
                    "flow": {"gainers": gainers[:6], "losers": losers[:6], "window_seconds": win_sec},
                    "timeline": [
                        {"label": h["label"], "total_yt_viewers": h["total_yt_viewers"], "live_count": h["live_count"]}
                        for h in self.history[-24:]
                    ],
                }
                return dict(self.latest)
        except Exception as exc:
            with self.lock:
                self.latest["polling"] = False
                self.latest["error"] = str(exc)
                return dict(self.latest)
        finally:
            self._poll_done.set()


class RadarHandler(http.server.SimpleHTTPRequestHandler):
    radar: RadarState

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/live-radar":
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("refresh") == ["1"] or self.radar.latest.get("polled_at") is None:
                payload = self.radar.poll_once()
            else:
                payload = self.radar.latest
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        if "/api/live-radar" in (args[0] if args else ""):
            return
        super().log_message(fmt, *args)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--interval", type=int, default=60, help="background poll interval in seconds")
    ap.add_argument("--once", action="store_true", help="poll once, print summary JSON, and exit")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = ROOT / cfg_path
    radar = RadarState(cfg_path, poll_interval=args.interval)

    if args.once:
        res = radar.poll_once()
        print(f"polled_at={res['polled_at']} checked={res['streamers_checked']} "
              f"live={res['live_count']} vcr_live={res['vcr_live_count']} total_yt_viewers={res['total_yt_viewers']:,}")
        for r in res["live_streams"][:12]:
            v = f"{r['viewers']:,}" if isinstance(r["viewers"], int) else "LIVE"
            tag = "VCR" if r["is_vcr"] else "OTHER"
            print(f"  [{tag:5s}] {r['name']:12s} ({r['platform']:7s}) {v:>7s} | {r['title'][:46]}")
        return 0

    def bg_loop():
        while True:
            radar.poll_once()
            time.sleep(max(30, args.interval))

    threading.Thread(target=bg_loop, daemon=True).start()

    handler_cls = functools.partial(RadarHandler, directory=str(ROOT))
    RadarHandler.radar = radar
    httpd = http.server.ThreadingHTTPServer((args.host, args.port), handler_cls)
    print(f"VCR STORY Chronicle + Live Radar running at http://{args.host}:{args.port}/index.html")
    print(f"Polling {cfg_path.name} every {args.interval}s (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
