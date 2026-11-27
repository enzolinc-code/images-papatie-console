"""Read-only Xiaohongshu topic discovery with honest snapshot-based trends."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import re
import sqlite3
import uuid

TZ = timezone(timedelta(hours=8))
COUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([万千wk]?)", re.I)
TAG_RE = re.compile(r"#([^#\s\[\]]{1,30})(?:\[话题\])?#")


def parse_count(value):
    if isinstance(value, (int, float)):
        return max(0, int(value))
    match = COUNT_RE.search(str(value or "").replace(",", ""))
    if not match:
        return 0
    number = float(match.group(1))
    multiplier = {"万": 10000, "w": 10000, "千": 1000, "k": 1000}.get(match.group(2).lower(), 1)
    return int(number * multiplier)


def extract_tags(value):
    tags = []
    for raw in TAG_RE.findall(str(value or "")):
        tag = re.sub(r"\s+", "", raw)
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def unwrap(value):
    return value["data"] if isinstance(value, dict) and "data" in value else value


def feed_rows(response):
    value = unwrap(response)
    if not isinstance(value, dict):
        return []
    feeds = value.get("feeds")
    if isinstance(feeds, dict):
        feeds = feeds.get("_value") or feeds.get("value")
    if not isinstance(feeds, list):
        return []
    rows = []
    for item in feeds:
        if not isinstance(item, dict) or item.get("modelType") not in (None, "note"):
            continue
        card = item.get("noteCard") or {}
        note_id = str(item.get("id") or "")
        if not note_id or not isinstance(card, dict):
            continue
        interact = card.get("interactInfo") or {}
        user = card.get("user") or {}
        cover = card.get("cover") or {}
        rows.append({
            "id": note_id,
            "xsec_token": str(item.get("xsecToken") or ""),
            "title": str(card.get("displayTitle") or "").strip(),
            "type": str(card.get("type") or ""),
            "author": str(user.get("nickname") or user.get("nickName") or ""),
            "user_id": str(user.get("userId") or ""),
            "likes": parse_count(interact.get("likedCount")),
            "comments": parse_count(interact.get("commentCount")),
            "collects": parse_count(interact.get("collectedCount")),
            "shares": parse_count(interact.get("sharedCount")),
            "cover": str(cover.get("urlDefault") or cover.get("url") or ""),
            "url": "https://www.xiaohongshu.com/explore/" + note_id,
        })
    return rows


def detail_text(response):
    value = unwrap(response)
    note = value.get("note") if isinstance(value, dict) else None
    if not isinstance(note, dict):
        return {}, ""
    return note, "\n".join(str(note.get(key) or "") for key in ("title", "desc"))


def note_heat(row):
    interactions = row.get("likes", 0) + 2 * row.get("comments", 0) + 1.5 * row.get("collects", 0) + 2 * row.get("shares", 0)
    return round(math.log1p(max(0, interactions)), 4)


def aggregate(feeds, details):
    topics = {}
    for row in feeds:
        note_id = row["id"]
        for tag in extract_tags((row.get("title") or "") + "\n" + details.get(note_id, "")):
            topic = topics.setdefault(tag, {
                "topic": tag, "note_ids": set(), "seeds": set(), "likes": 0,
                "comments": 0, "collects": 0, "shares": 0, "top_titles": [],
                "links": [], "heat": 0.0,
            })
            if note_id in topic["note_ids"]:
                continue
            topic["note_ids"].add(note_id)
            topic["seeds"].add(row.get("seed", ""))
            topic["likes"] += row["likes"]
            topic["comments"] += row["comments"]
            topic["collects"] += row["collects"]
            topic["shares"] += row["shares"]
            topic["heat"] += note_heat(row)
            if row.get("title"):
                topic["top_titles"].append({"title": row["title"], "url": row["url"], "heat": note_heat(row)})
            topic["links"].append(row["url"])
    result = []
    for topic in topics.values():
        topic["top_titles"].sort(key=lambda item: item["heat"], reverse=True)
        result.append({
            "topic": topic["topic"], "evidence_count": len(topic["note_ids"]),
            "seeds": sorted(seed for seed in topic["seeds"] if seed),
            "likes": topic["likes"], "comments": topic["comments"],
            "collects": topic["collects"], "shares": topic["shares"],
            "heat": round(topic["heat"], 3), "top_titles": topic["top_titles"][:3],
            "links": list(dict.fromkeys(topic["links"]))[:5],
        })
    result.sort(key=lambda item: (item["heat"], item["evidence_count"]), reverse=True)
    return result


def init_db(db):
    db.execute("CREATE TABLE IF NOT EXISTS topic_scans(scan_id TEXT PRIMARY KEY,account TEXT NOT NULL,scanned_at TEXT NOT NULL,seeds TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS topic_snapshots(
        scan_id TEXT NOT NULL,account TEXT NOT NULL,topic TEXT NOT NULL,
        evidence_count INTEGER NOT NULL,heat REAL NOT NULL,likes INTEGER NOT NULL,
        comments INTEGER NOT NULL,collects INTEGER NOT NULL,shares INTEGER NOT NULL,
        seed TEXT NOT NULL,PRIMARY KEY(scan_id,account,topic))""")


def attach_trends(db, account, scan_id, topics, scanned_at):
    previous = db.execute("SELECT scan_id FROM topic_scans WHERE account=? AND scan_id<>? ORDER BY scanned_at DESC LIMIT 1", (account, scan_id)).fetchone()
    previous_rows = {}
    if previous:
        previous_rows = {row[0]: row[1] for row in db.execute("SELECT topic,evidence_count FROM topic_snapshots WHERE scan_id=? AND account=?", (previous[0], account))}
    for topic in topics:
        prior = previous_rows.get(topic["topic"])
        if prior is None:
            topic.update(trend="基线", change=None, trend_note="首次记录，建立样本基线")
            continue
        change = (topic["evidence_count"] - prior) / max(1, prior)
        topic["change"] = round(change, 3)
        if change >= .25:
            topic.update(trend="升温", trend_note=f"样本话题数较上次增加{round(change*100)}%")
        elif change <= -.2:
            topic.update(trend="降温", trend_note=f"样本话题数较上次减少{abs(round(change*100))}%")
        else:
            topic.update(trend="平稳", trend_note="样本话题数与上次接近")
    db.execute("INSERT INTO topic_scans(scan_id,account,scanned_at,seeds) VALUES(?,?,?,?)", (scan_id, account, scanned_at.isoformat(timespec="seconds"), "[]"))
    db.executemany("""INSERT INTO topic_snapshots(scan_id,account,topic,evidence_count,heat,likes,comments,collects,shares,seed)
        VALUES(?,?,?,?,?,?,?,?,?,?)""", [(
        scan_id, account, topic["topic"], topic["evidence_count"], topic["heat"],
        topic["likes"], topic["comments"], topic["collects"], topic["shares"],
        "、".join(topic.get("seeds", [])),
    ) for topic in topics])


def scan(account, seeds, search_fn, detail_fn, db=None, detail_limit=6, now=None):
    seeds = list(dict.fromkeys(str(seed).strip() for seed in seeds if str(seed).strip()))
    if not account:
        raise ValueError("请选择用于只读搜索的账号")
    if not seeds or len(seeds) > 6 or any(len(seed) > 30 for seed in seeds):
        raise ValueError("请填写1至6个关键词，每个不超过30字")
    if detail_limit < 0 or detail_limit > 12:
        raise ValueError("详情核验数量需为0至12")
    all_feeds, seen_ids, search_errors = [], set(), []
    for seed in seeds:
        try:
            response = search_fn(account, seed, {"sort_by":"最多点赞","note_type":"不限","publish_time":"一周内","search_scope":"不限","location":"不限"})
            for row in feed_rows(response):
                if row["id"] not in seen_ids:
                    seen_ids.add(row["id"])
                    row["seed"] = seed
                    all_feeds.append(row)
        except Exception as exc:
            search_errors.append({"seed":seed,"error":str(exc)[:300]})
    all_feeds.sort(key=lambda row:(row["likes"],row["comments"],row["collects"]), reverse=True)
    selected = all_feeds[:max(detail_limit * len(seeds), detail_limit)]
    details, detail_errors = {}, []
    for row in selected:
        try:
            _note, text = detail_fn(account, row)
            details[row["id"]] = text
        except Exception as exc:
            detail_errors.append({"note_id":row["id"],"error":str(exc)[:300]})
    topics = aggregate(all_feeds, details)
    scanned_at = (now or datetime.now(TZ)).astimezone(TZ)
    if db is not None:
        scan_id = uuid.uuid4().hex
        attach_trends(db, account, scan_id, topics, scanned_at)
        db.commit()
    else:
        for topic in topics:
            topic.update(trend="基线", change=None, trend_note="未保存历史快照")
    warnings = []
    if search_errors:
        warnings.append(f"{len(search_errors)}个关键词搜索失败")
    if detail_errors:
        warnings.append(f"{len(detail_errors)}篇详情未读取，话题可能不完整")
    if not topics:
        warnings.append("本次样本未发现公开话题标签")
    return {
        "account":account, "scanned_at":scanned_at.isoformat(timespec="seconds"),
        "seeds":seeds, "notes":len(all_feeds), "topics":topics[:30],
        "warnings":warnings, "search_errors":search_errors,
        "detail_errors":detail_errors,
        "source":"xiaohongshu-mcp feeds/search + feeds/detail", "read_only":True,
    }
