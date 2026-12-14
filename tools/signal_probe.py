#!/usr/bin/env python3
"""Candidate-only cross-stream signal detector and offset alignment helper.

Reads cached captions (work/<id>.ja.json3), optional live_chat replays
(work/<id>.live_chat.json), and optional audio/transcript windows in work/.
Writes ONLY to work/ (gitignored) and NEVER modifies data/summary.json.

All outputs are for candidate discovery and anchor pre-search only.
Adopting any scene into data/summary.json still requires direct transcript
verification per automation/DAILY_TASK.md.

Subcommands
-----------
events    Detect localized multi-POV event candidates and solo scene peaks in
          real JST time from cached captions and optional live_chat replays.
align     Estimate archive offset and co-presence either by:
            (a) --transcript <twitch.transcript.json> --captions <yt.ja.json3>
                (3-gram lag voting; works in cloud VMs where YT audio is 403)
            (b) --audio-a <a.m4a> --start-a <sec> --audio-b <b.m4a> --start-b <sec>
                (16-band log-spectrum & onset cross-correlation; Twitch x Twitch)
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

JST = datetime.timezone(datetime.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"

LAUGH_RE = re.compile(r"(草|ｗｗ|ww|笑|爆笑|神|やば|ヤバ|えぐ|エグ|おもろ|面白|！？|\?!|最高|天才)", re.I)
ENTITY_RE = re.compile(r"([ァ-ヴー]{3,10}|[一-龥]{2,6}[ァ-ヴー]{1,5}|[ァ-ヴー]{2,6}[一-龥]{1,4})")
ENTITY_STOP = {
    "コメント", "アーカイブ", "チャット", "チャンネル", "メンバー", "スパチャ", "スーパーチャット",
    "ゲーム", "サーバー", "スト鯖", "ストーリー", "タイトル", "システム", "スタート",
    "ナイス", "ナイスゥ", "カワイイ", "カッコイイ", "ヤバイ", "オモロ", "ワロタ",
    "メンバーシップ", "スタンプ", "アイコン", "エンジン", "ブレーキ", "スピード", "タイミング",
    "キャラクター", "ボイスチャット", "マイク", "ボリューム", "ミュート", "スマホ", "バイク",
    "チャット欄", "リロード", "ログイン", "ログアウト", "オンライン", "オフライン", "カメラ",
    "マップ", "アイテム", "ミッション", "クエスト", "イベント", "ランキング", "ポイント",
    "ガソリン", "ハンドル", "アクセル", "バック", "ジャンプ", "ダッシュ", "パンチ", "キック",
    "ダウン", "ダメージ", "アーマー", "ヘルス", "ゲージ", "メニュー", "ボタン", "クリック",
    "スーパー", "コンビニ", "ガレージ", "タクシー", "トラック", "ヘリコプター", "パトカー",
    "ロッカー", "ポケット", "インベントリ", "チュートリアル", "キャラクターメイク", "キャラクリ",
    "デフォルト", "カスタム", "フリー", "ランダム", "ノーマル", "レア", "ウルトラ",
}
AMBIGUOUS_ALIASES = {"ロウ", "イブ", "ミミ", "エマ", "リサ", "メイ", "叶", "YY", "伊波"}


def norm_no_space(s: str) -> str:
    return re.sub(r"[\s　]+", "", s).lower()


def hms(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def build_roster_lexicon(cfg: dict) -> dict[str, list[str]]:
    lex: dict[str, list[str]] = {}
    for s in cfg.get("streamers") or []:
        name = s["name"]
        toks = set()
        for raw in [name, *(s.get("aliases") or [])]:
            t = str(raw).strip()
            if not t or t in AMBIGUOUS_ALIASES:
                continue
            if len(t) >= 3 or (len(t) == 2 and re.fullmatch(r"[一-龥]{2}", t)):
                toks.add(norm_no_space(t))
        if "・" in name:
            for part in name.split("・"):
                if len(part) >= 3 and part not in AMBIGUOUS_ALIASES:
                    toks.add(norm_no_space(part))
        lex[name] = sorted(toks, key=len, reverse=True)
    return lex


def map_channel(channel: str, roster_names: list[str], lex: dict[str, list[str]]) -> str:
    ch_n = norm_no_space(channel)
    for name in roster_names:
        if norm_no_space(name) in ch_n:
            return name
        for tok in lex.get(name, []):
            if tok in ch_n:
                return name
    return channel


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


def _connected_components(nodes: set[str], edges: list[tuple[str, str, str]]) -> list[tuple[set[str], list[str]]]:
    adj: dict[str, set[str]] = defaultdict(set)
    reasons_by_node: dict[str, list[str]] = defaultdict(list)
    for u, v, reason in edges:
        adj[u].add(v)
        adj[v].add(u)
        reasons_by_node[u].append(reason)
        reasons_by_node[v].append(reason)
    seen = set()
    comps = []
    for n in sorted(nodes):
        if n in seen or n not in adj:
            continue
        comp = set()
        stack = [n]
        rs = []
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            comp.add(cur)
            rs.extend(reasons_by_node[cur])
            for nb in adj[cur]:
                if nb not in seen:
                    stack.append(nb)
        if len(comp) >= 2:
            comps.append((comp, sorted(set(rs))))
    return comps


def _load_stream_minutes(stream: dict, own_name: str, lex: dict[str, list[str]], use_chat: bool) -> dict:
    sid = stream["id"]
    start_dt = datetime.datetime.fromisoformat(stream["start_iso"]).astimezone(JST)
    start_epoch = int(start_dt.timestamp())
    minutes: dict[int, dict] = {}

    def get_bin(m_epoch: int) -> dict:
        b = minutes.get(m_epoch)
        if b is None:
            b = {
                "chat_msg": 0,
                "chat_laugh": 0,
                "mentions_chat": Counter(),
                "mentions_cap": Counter(),
                "entities_chat": Counter(),
                "entities_cap": Counter(),
                "chat_samples": [],
            }
            minutes[m_epoch] = b
        return b

    chat_path = WORK / f"{sid}.live_chat.json"
    if not (chat_path.exists() and chat_path.stat().st_size > 10000):
        part_path = WORK / f"{sid}.live_chat.json.part"
        if part_path.exists() and part_path.stat().st_size > 10000:
            chat_path = part_path
    has_chat = False
    if use_chat and chat_path.exists() and chat_path.stat().st_size > 10000:
        has_chat = True
        with chat_path.open(encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                act = row.get("replayChatItemAction", {})
                off_ms = int(act.get("videoOffsetTimeMsec", -1))
                if off_ms < 0:
                    continue
                m_epoch = ((start_epoch + off_ms // 1000) // 60) * 60
                for a in act.get("actions", []):
                    ren = a.get("addChatItemAction", {}).get("item", {}).get("liveChatTextMessageRenderer")
                    if not ren:
                        continue
                    text = _extract_chat_text(ren)
                    if not text:
                        continue
                    b = get_bin(m_epoch)
                    b["chat_msg"] += 1
                    if LAUGH_RE.search(text):
                        b["chat_laugh"] += 1
                    low = norm_no_space(text)
                    for rname, toks in lex.items():
                        if rname != own_name and any(tok in low for tok in toks):
                            b["mentions_chat"][rname] += 1
                    for ent in ENTITY_RE.findall(text):
                        if ent not in ENTITY_STOP:
                            b["entities_chat"][ent] += 1
                    if len(b["chat_samples"]) < 3 and len(text) >= 4:
                        b["chat_samples"].append(" ".join(text.split())[:36])

    cap_path = WORK / f"{sid}.ja.json3"
    has_cap = False
    if cap_path.exists() and cap_path.stat().st_size > 1000:
        has_cap = True
        cap = json.loads(cap_path.read_text(encoding="utf-8"))
        for ev in cap.get("events", []):
            off_s = int(ev.get("tStartMs", 0) // 1000)
            txt = "".join(s.get("utf8", "") for s in ev.get("segs") or []).strip().replace("\n", " ")
            if not txt:
                continue
            m_epoch = ((start_epoch + off_s) // 60) * 60
            b = get_bin(m_epoch)
            low = norm_no_space(txt)
            for rname, toks in lex.items():
                if rname != own_name and any(tok in low for tok in toks):
                    b["mentions_cap"][rname] += 1
            for ent in ENTITY_RE.findall(txt):
                if ent not in ENTITY_STOP:
                    b["entities_cap"][ent] += 1

    msg_vals = [b["chat_msg"] for b in minutes.values() if b["chat_msg"] > 0]
    laugh_vals = [b["chat_laugh"] for b in minutes.values() if b["chat_msg"] > 0]
    med_msg = statistics.median(msg_vals) if msg_vals else 0.0
    mad_msg = max((statistics.median([abs(v - med_msg) for v in msg_vals]) * 1.4826) if msg_vals else 1.0, 2.0)
    med_l = statistics.median(laugh_vals) if laugh_vals else 0.0
    mad_l = max((statistics.median([abs(v - med_l) for v in laugh_vals]) * 1.4826) if laugh_vals else 1.0, 1.5)

    for b in minutes.values():
        if has_chat and b["chat_msg"] > 0:
            z_m = (b["chat_msg"] - med_msg) / mad_msg
            z_l = (b["chat_laugh"] - med_l) / mad_l
            b["peak_score"] = round(0.6 * z_m + 0.4 * z_l, 2)
            b["is_hot"] = (b["peak_score"] >= 3.0) and (b["chat_msg"] >= max(10, 2.0 * med_msg))
        else:
            b["peak_score"] = 0.0
            b["is_hot"] = False

    return {
        "id": sid,
        "name": own_name,
        "channel": stream.get("channel", own_name),
        "start_epoch": start_epoch,
        "has_chat": has_chat,
        "has_cap": has_cap,
        "minutes": minutes,
    }


def cmd_events(args: argparse.Namespace) -> int:
    WORK.mkdir(exist_ok=True)
    cfg = json.loads((ROOT / args.config).read_text(encoding="utf-8"))
    raw = json.loads(Path(args.streams).read_text(encoding="utf-8"))
    stream_list = raw.get("streams") if isinstance(raw, dict) else raw
    if args.day is not None:
        stream_list = [s for s in stream_list if s.get("day") == args.day]
    yt_streams = [s for s in stream_list if s.get("platform", "youtube") == "youtube"]
    if not yt_streams:
        print("no YouTube streams in input")
        return 1

    lex = build_roster_lexicon(cfg)
    roster_names = [s["name"] for s in cfg.get("streamers") or []]
    streams_data = [
        _load_stream_minutes(s, map_channel(s.get("channel", s["id"]), roster_names, lex), lex, not args.captions_only)
        for s in yt_streams
    ]
    streams_data = [sd for sd in streams_data if sd["has_cap"] or sd["has_chat"]]
    if not streams_data:
        print("no cached work/<id>.ja.json3 or .live_chat.json found; run source_probe.py captions first")
        return 1

    # Global entity DF for bursty proper nouns
    entity_df: Counter = Counter()
    total_mins = 0
    all_mins: set[int] = set()
    for sd in streams_data:
        for m, b in sd["minutes"].items():
            total_mins += 1
            all_mins.add(m)
            for e in (set(b["entities_cap"]) | (set() if args.captions_only else set(b["entities_chat"]))):
                entity_df[e] += 1
    max_df = max(15, int(0.015 * total_mins))
    specific_ents = {e for e, c in entity_df.items() if 2 <= c <= max_df}

    by_id = {sd["id"]: sd for sd in streams_data}
    name_to_sid = {sd["name"]: sd["id"] for sd in streams_data}
    minute_events: list[dict] = []

    for m in sorted(all_mins):
        edges: list[tuple[str, str, str]] = []
        nodes: set[str] = set()
        hot_scores: dict[str, float] = {}
        warm_ids: set[str] = set()
        ent_to_sids: dict[str, list[str]] = defaultdict(list)
        mentions_in_m: dict[str, Counter] = {}

        for sd in streams_data:
            sid = sd["id"]
            b0 = sd["minutes"].get(m)
            sc = b0["peak_score"] if b0 else 0.0
            if b0 and b0["is_hot"]:
                hot_scores[sid] = sc
            mc, ec, max_sc = Counter(), Counter(), sc
            for dm in (-60, 0, 60):
                b = sd["minutes"].get(m + dm)
                if not b:
                    continue
                max_sc = max(max_sc, b["peak_score"])
                mc.update(b["mentions_cap"])
                if not args.captions_only:
                    mc.update(b["mentions_chat"])
                for e, c in b["entities_cap"].items():
                    if e in specific_ents:
                        ec[e] += c
                if not args.captions_only:
                    for e, c in b["entities_chat"].items():
                        if e in specific_ents:
                            ec[e] += c
            if max_sc >= 2.2:
                warm_ids.add(sid)
            if mc:
                mentions_in_m[sid] = mc
            for e, c in ec.items():
                if c >= (2 if args.captions_only else 3):
                    ent_to_sids[e].append(sid)

        # Require mention or shared specific entity (no pure co_spike edges to avoid unrelated laugh collisions)
        for sid, mc in mentions_in_m.items():
            for target_name, cnt in mc.items():
                target_node = name_to_sid.get(target_name, f"ext:{target_name}")
                mutual = target_node in mentions_in_m and by_id[sid]["name"] in mentions_in_m[target_node]
                if mutual or cnt >= 4 or (sid in hot_scores and cnt >= 3) or (target_node in warm_ids and sid in warm_ids and cnt >= 2):
                    edges.append((sid, target_node, f"mention:{target_name}({cnt})"))
                    nodes.update([sid, target_node])

        for e, sids in ent_to_sids.items():
            uniq = sorted(set(sids))
            if len(uniq) >= 2:
                for i in range(len(uniq) - 1):
                    edges.append((uniq[i], uniq[i + 1], f"ent:{e}"))
                nodes.update(uniq)

        for comp, reasons in _connected_components(nodes, edges):
            yt_sids = sorted(x for x in comp if not x.startswith("ext:"))
            ext_names = sorted(x[4:] for x in comp if x.startswith("ext:"))
            score = sum(hot_scores.get(s, 0.0) for s in yt_sids) + 2.5 * len(comp) + len(reasons)
            minute_events.append({
                "minute": m,
                "nodes": comp,
                "streams": yt_sids,
                "ext": ext_names,
                "reasons": reasons,
                "score": score,
            })

    # Localized clustering (gap <= 4m, Jaccard >= 0.4, max span <= 20m)
    clusters: list[dict] = []
    for ev in minute_events:
        m = ev["minute"]
        placed = False
        for cl in reversed(clusters):
            if m - cl["end"] > 240 or m - cl["start"] > 1200:
                continue
            inter = len(cl["nodes"] & ev["nodes"])
            union = len(cl["nodes"] | ev["nodes"])
            if union > 0 and (inter / union) >= 0.4:
                cl["end"] = max(cl["end"], m)
                cl["nodes"] |= ev["nodes"]
                cl["streams"] = sorted(x for x in cl["nodes"] if not x.startswith("ext:"))
                cl["ext"] = sorted(x[4:] for x in cl["nodes"] if x.startswith("ext:"))
                cl["reasons"].update(ev["reasons"])
                cl["active_mins"] += 1
                if ev["score"] > cl["peak_score"]:
                    cl["peak_score"] = ev["score"]
                    cl["peak_minute"] = m
                placed = True
                break
        if not placed:
            clusters.append({
                "start": m,
                "end": m,
                "peak_minute": m,
                "nodes": set(ev["nodes"]),
                "streams": list(ev["streams"]),
                "ext": list(ev["ext"]),
                "reasons": Counter(ev["reasons"]),
                "peak_score": ev["score"],
                "active_mins": 1,
            })

    event_cands = [cl for cl in clusters if cl["active_mins"] >= 2 or cl["peak_score"] >= 15.0]
    event_cands.sort(key=lambda c: c["peak_score"], reverse=True)

    # Solo scene candidates from cached live_chat streams
    covered = {(sid, m) for cl in event_cands for sid in cl["streams"] for m in range(cl["start"] - 120, cl["end"] + 121, 60)}
    solo_cands = []
    for sd in streams_data:
        if not sd["has_chat"]:
            continue
        sid = sd["id"]
        hot_ms = sorted(m for m, b in sd["minutes"].items() if b["is_hot"] and (sid, m) not in covered)
        merged = []
        for m in hot_ms:
            if merged and m - merged[-1]["end"] <= 180:
                merged[-1]["end"] = m
                sc = sd["minutes"][m]["peak_score"]
                if sc > merged[-1]["peak_score"]:
                    merged[-1]["peak_score"] = sc
                    merged[-1]["peak_minute"] = m
            else:
                merged.append({
                    "stream_id": sid,
                    "name": sd["name"],
                    "start_jst": datetime.datetime.fromtimestamp(m, JST).isoformat(timespec="minutes"),
                    "offset_seconds": m - sd["start_epoch"],
                    "offset_hms": hms(m - sd["start_epoch"]),
                    "peak_score": sd["minutes"][m]["peak_score"],
                    "samples": sd["minutes"][m]["chat_samples"],
                    "end": m,
                    "peak_minute": m,
                })
        solo_cands.extend(merged)
    solo_cands.sort(key=lambda x: x["peak_score"], reverse=True)

    out_events = []
    for cl in event_cands[: args.top]:
        out_events.append({
            "start_jst": datetime.datetime.fromtimestamp(cl["start"], JST).isoformat(timespec="minutes"),
            "end_jst": datetime.datetime.fromtimestamp(cl["end"], JST).isoformat(timespec="minutes"),
            "score": round(cl["peak_score"], 1),
            "active_mins": cl["active_mins"],
            "streams": [
                {
                    "id": sid,
                    "name": by_id[sid]["name"],
                    "offset_seconds": cl["peak_minute"] - by_id[sid]["start_epoch"],
                    "offset_hms": hms(cl["peak_minute"] - by_id[sid]["start_epoch"]),
                }
                for sid in cl["streams"]
            ],
            "external_mentions": cl["ext"],
            "top_signals": [r for r, _ in cl["reasons"].most_common(5)],
        })

    stamp = datetime.datetime.now(JST).strftime("%Y%m%d_%H%M%S")
    out_path = WORK / f"signal_events_{stamp}.json"
    out_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.datetime.now(JST).isoformat(timespec="seconds"),
                "streams_loaded": len(streams_data),
                "chat_loaded": sum(1 for sd in streams_data if sd["has_chat"]),
                "event_candidates": out_events,
                "solo_candidates": [
                    {k: v for k, v in sc.items() if k not in ("end", "peak_minute")}
                    for sc in solo_cands[: args.top]
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"loaded={len(streams_data)} (chat={sum(1 for sd in streams_data if sd['has_chat'])}) "
          f"event_candidates={len(event_cands)} solo_candidates={len(solo_cands)}")
    for i, ev in enumerate(out_events[:15], 1):
        who = [f"{s['name']}@{s['offset_hms']}" for s in ev["streams"]] + [f"*{x}" for x in ev["external_mentions"]]
        print(f"  #{i:2d} {ev['start_jst'][11:16]}..{ev['end_jst'][11:16]} sc={ev['score']:5.1f} | {', '.join(who[:4])} | {ev['top_signals'][:3]}")
    print(f"-> {out_path}")
    return 0


def _align_text(transcript_path: Path, captions_path: Path, min_off: int, max_off: int) -> int:
    tr = json.loads(transcript_path.read_text(encoding="utf-8"))
    cap = json.loads(captions_path.read_text(encoding="utf-8"))
    segs = tr.get("segments") or []
    if not segs:
        print("transcript has no segments")
        return 1
    tw_lo = min(s["start"] for s in segs)
    tw_hi = max(s["end"] for s in segs)
    yt_lo = tw_lo - max_off - 30
    yt_hi = tw_hi - min_off + 30

    yt_grams: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for ev in cap.get("events", []):
        t0 = ev.get("tStartMs", 0) / 1000.0
        if not (yt_lo <= t0 <= yt_hi):
            continue
        raw = "".join(s.get("utf8", "") for s in ev.get("segs") or []).strip().replace("\n", " ")
        c = norm_no_space(raw)
        for i in range(len(c) - 2):
            g = c[i : i + 3]
            if len(set(g)) > 1:
                yt_grams[g].append((t0, raw))

    votes: Counter = Counter()
    matches_by_off: dict[int, list[tuple[float, float, str, str]]] = defaultdict(list)
    for seg in segs:
        t_tw = float(seg["start"])
        raw_tw = seg["text"].strip()
        c = norm_no_space(raw_tw)
        for i in range(len(c) - 2):
            g = c[i : i + 3]
            if g in yt_grams:
                for t_yt, raw_yt in yt_grams[g]:
                    off = int(round(t_tw - t_yt))
                    if min_off <= off <= max_off:
                        votes[off] += 1
                        if len(matches_by_off[off]) < 20:
                            matches_by_off[off].append((t_tw, t_yt, raw_tw[:40], raw_yt[:40]))

    if not votes:
        print("estimated_offset=NONE votes=0 (not co-present in search window)")
        return 1

    scored = [(o, sum(votes[o + d] for d in range(-2, 3))) for o in range(min_off, max_off + 1)]
    best_off, best_v = max(scored, key=lambda x: x[1])
    second_v = max((v for o, v in scored if abs(o - best_off) > 10), default=0)
    snr = best_v / max(1, second_v)
    verdict = "LIKELY_COPRESENT" if (best_v >= 15 and snr >= 1.6) else "WEAK_OR_UNRELATED"
    print(f"mode=3gram_text estimated_offset={best_off:+d}s (tw - yt) votes={best_v} 2nd={second_v} snr={snr:.2f}x verdict={verdict}")
    shown = set()
    for d in (0, -1, 1, -2, 2):
        for t_tw, t_yt, rtw, ryt in matches_by_off.get(best_off + d, []):
            key = (int(t_tw // 5), int(t_yt // 5))
            if key in shown:
                continue
            shown.add(key)
            print(f"  anchor_cand tw={hms(t_tw)}({int(t_tw)}s) yt={hms(t_yt)}({int(t_yt)}s) diff={int(round(t_tw-t_yt)):+d}s | TW:{rtw} || YT:{ryt}")
            if len(shown) >= 6:
                break
        if len(shown) >= 6:
            break
    return 0


def _align_audio(path_a: Path, start_a: float, path_b: Path, start_b: float) -> int:
    import numpy as np

    def load_pcm(p: Path, sr: int = 8000) -> np.ndarray:
        raw = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(p), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
            capture_output=True, check=True,
        ).stdout
        return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0

    def stft_bands(x: np.ndarray, sr: int = 8000, hop: int = 400, win: int = 800, n_bands: int = 16) -> np.ndarray:
        n_frames = 1 + (len(x) - win) // hop
        frames = np.lib.stride_tricks.as_strided(x, shape=(n_frames, win), strides=(x.strides[0] * hop, x.strides[0]))
        spec = np.abs(np.fft.rfft(frames * np.hanning(win), axis=1)) ** 2
        freqs = np.fft.rfftfreq(win, 1.0 / sr)
        edges = np.geomspace(120.0, 3800.0, n_bands + 1)
        bands = np.zeros((n_bands, n_frames), dtype=np.float32)
        for i in range(n_bands):
            m = (freqs >= edges[i]) & (freqs < edges[i + 1])
            if np.any(m):
                bands[i] = np.log1p(spec[:, m].mean(axis=1) * 1e4)
        return bands

    def xcorr_bands(sa_mat: np.ndarray, sb_mat: np.ndarray) -> tuple[int, float, float]:
        F, T_a = sa_mat.shape
        _, T_b = sb_mat.shape
        if T_b < T_a:
            raise SystemExit("audio-b must be at least as long as audio-a (audio-a is searched inside audio-b)")
        n = 1 << (T_a + T_b - 1).bit_length()
        total = np.zeros(T_b - T_a + 1, dtype=np.float64)
        for f in range(F):
            a = sa_mat[f] - sa_mat[f].mean()
            b = sb_mat[f] - sb_mat[f].mean()
            na = np.linalg.norm(a) + 1e-9
            cs1 = np.concatenate([[0.0], np.cumsum(sb_mat[f], dtype=np.float64)])
            cs2 = np.concatenate([[0.0], np.cumsum(sb_mat[f].astype(np.float64) ** 2)])
            sums = cs1[T_a:] - cs1[:-T_a]
            sq = cs2[T_a:] - cs2[:-T_a]
            nb = np.sqrt(np.maximum(sq - (sums ** 2) / T_a, 1e-12))
            cc = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)[: T_b - T_a + 1]
            total += cc / (na * nb)
        r = total / F
        idx = int(np.argmax(r))
        peak = float(r[idx])
        med = float(np.median(r))
        mad = float(np.median(np.abs(r - med))) + 1e-9
        return idx, peak, (peak - med) / (1.4826 * mad)

    fps = 20
    xa, xb = load_pcm(path_a), load_pcm(path_b)
    ba, bb = stft_bands(xa), stft_bands(xb)
    idx_s, r_s, z_s = xcorr_bands(ba, bb)
    idx_d, r_d, z_d = xcorr_bands(np.diff(ba, axis=1), np.diff(bb, axis=1))
    off_s = start_a - (start_b + idx_s / fps)
    off_d = start_a - (start_b + idx_d / fps)
    verdict = "LIKELY_COPRESENT" if (z_d >= 8.0 and r_s >= 0.25) else "WEAK_OR_UNRELATED"
    print(f"mode=audio_spectral offset_spec={off_s:+.2f}s (r={r_s:.4f}, z={z_s:.1f}) "
          f"offset_onset={off_d:+.2f}s (r={r_d:.4f}, z={z_d:.1f}) verdict={verdict}")
    return 0


def cmd_align(args: argparse.Namespace) -> int:
    if args.transcript and args.captions:
        return _align_text(Path(args.transcript), Path(args.captions), args.min_offset, args.max_offset)
    if args.audio_a and args.audio_b:
        return _align_audio(Path(args.audio_a), args.start_a, Path(args.audio_b), args.start_b)
    raise SystemExit("provide either (--transcript + --captions) or (--audio-a + --audio-b)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("events", help="Detect localized multi-POV event and solo scene candidates")
    p.add_argument("--streams", default=str(ROOT / "data/summary.json"), help="JSON with streams[].id/start_iso/channel")
    p.add_argument("--config", default="config.json")
    p.add_argument("--day", type=int, help="filter streams to this Day")
    p.add_argument("--captions-only", action="store_true", help="ignore live_chat replays (fast mode)")
    p.add_argument("--top", type=int, default=25, help="top candidates to write/print (default: 25)")
    p.set_defaults(fn=cmd_events)

    p = sub.add_parser("align", help="Estimate offset and co-presence (text 3-gram or audio spectral xcorr)")
    p.add_argument("--transcript", help="Twitch ASR work/*.transcript.json")
    p.add_argument("--captions", help="YouTube captions work/*.ja.json3")
    p.add_argument("--min-offset", type=int, default=-1800)
    p.add_argument("--max-offset", type=int, default=1800)
    p.add_argument("--audio-a", help="Query audio window (shorter)")
    p.add_argument("--start-a", type=float, default=0.0, help="Archive start seconds of audio-a")
    p.add_argument("--audio-b", help="Reference audio window (longer)")
    p.add_argument("--start-b", type=float, default=0.0, help="Archive start seconds of audio-b")
    p.set_defaults(fn=cmd_align)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
