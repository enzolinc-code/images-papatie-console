"""Exclusive media allocation inside one distribution batch; history remains advisory."""
from __future__ import annotations
import hashlib
import re
from collections import Counter
from typing import Any

ANGLES = (
    "整体视觉与配色：仅介绍用户明确提供的画面信息。",
    "人物造型与姿势：以用户提供的造型说明为准。",
    "场景构图与搭配：不虚构实际摆放、购买或使用经历。",
    "可观察的细节与个人偏好：不编造材质、价格或效果。",
)

def per_account(value: Any) -> int:
    if isinstance(value, bool) or str(value).strip() not in {str(i) for i in range(1, 19)}:
        raise ValueError("每账号图片数需为1至18")
    return int(value)

def allocate(body: dict, app: Any) -> dict:
    accounts = body.get("accounts", [])
    known = {a["name"] for a in app.all_accounts()}
    if not isinstance(accounts, list) or not accounts or any(a not in known for a in accounts):
        raise ValueError("请选择有效的分发账号")
    if len(set(accounts)) != len(accounts):
        raise ValueError("账号不能重复选择")
    ids = body.get("media", [])
    if not isinstance(ids, list) or not 1 <= len(ids) <= 500 or any(not isinstance(m, str) for m in ids):
        raise ValueError("请选择1至500张素材")
    count = per_account(body.get("per_account", 1))
    strategy = body.get("strategy", "average")
    if strategy not in ("average", "match", "manual"):
        raise ValueError("分配方式无效")
    topics = body.get("topics", {})
    tags = body.get("image_tags", {})
    if not isinstance(topics, dict) or not isinstance(tags, dict):
        raise ValueError("账号定位或图片说明格式无效")
    files = {}
    hashes = {}
    duplicates = []
    for mid in ids:
        if mid in files:
            continue
        record = app.media_record(mid)
        if record["ext"] not in (".png", ".jpg", ".jpeg", ".webp"):
            raise ValueError("独占分配只支持图片")
        path = app.media_path(mid)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in hashes:
            duplicates.append({"id": mid, "kept": hashes[digest], "name": record["name"]})
            continue
        hashes[digest] = mid
        files[mid] = {"id": mid, "name": record["name"], "hash": digest,
                      "description": str(tags.get(mid, ""))[:1000]}
    rows = [{"account": a, "media": [], "angle": ANGLES[i % len(ANGLES)]} for i, a in enumerate(accounts)]
    if strategy == "manual":
        manual = body.get("assignments", [])
        if not isinstance(manual, list) or len(manual) > len(accounts):
            raise ValueError("手动分配格式无效")
        seen_accounts = set()
        seen_hashes = set()
        for entry in manual:
            if not isinstance(entry, dict) or entry.get("account") not in accounts:
                raise ValueError("手动分配含未选中的账号")
            account = entry["account"]
            if account in seen_accounts:
                raise ValueError("同一账号只能有一个分配位置")
            seen_accounts.add(account)
            media = entry.get("media", [])
            if not isinstance(media, list) or len(media) > count:
                raise ValueError(f"每账号最多分配{count}张，请调整图片数或移出多余图片")
            for mid in media:
                if mid not in files:
                    raise ValueError("手动分配引用未选择或重复内容的图片，请重新分配")
                digest = files[mid]["hash"]
                if digest in seen_hashes:
                    raise ValueError("同批素材必须独占，不能分给两个位置")
                seen_hashes.add(digest)
            row = next(r for r in rows if r["account"] == account)
            row.update(media=list(media), angle=str(entry.get("angle", row["angle"]))[:1500])
    else:
        for index, mid in enumerate(files):
            available = [r for r in rows if len(r["media"]) < count]
            if not available:
                break
            if strategy == "match":
                info = files[mid]["name"] + " " + files[mid]["description"]
                def score(row):
                    words = [w for w in re.split(r"[,，、;；\s]+", str(topics.get(row["account"], ""))) if w]
                    return (sum(w.lower() in info.lower() for w in words),
                            -len(row["media"]), -accounts.index(row["account"]))
                target = max(available, key=score)
            else:
                target = min(available, key=lambda r: (len(r["media"]), accounts.index(r["account"])))
            target["media"].append(mid)
    assigned = {mid for row in rows for mid in row["media"]}
    leftovers = [mid for mid in files if mid not in assigned]
    warnings = []
    if duplicates:
        warnings.append(f"所选图片中有{len(duplicates)}张内容完全相同的副本，本批仅保留一份，不会分给不同账号。")
    empty = [r["account"] for r in rows if not r["media"]]
    short = [r["account"] for r in rows if 0 < len(r["media"]) < count]
    if empty:
        warnings.append(f"{len(empty)}个账号未分到图片，不会为这些账号生成或发布笔记。")
    if short:
        warnings.append(f"{len(short)}个账号未达到{count}张，仅使用实际分到的图片，不复制补齐。")
    if leftovers:
        warnings.append(f"{len(leftovers)}张素材尚未分配，不会随本批发布；可增加每账号张数或手动交换。")
    if strategy == "match":
        warnings.append("定位匹配仅使用账号关键词、文件名和你填写的图片说明，不是图片视觉识别或平台权重。")
    return {"strategy": strategy, "per_account": count, "rows": rows, "files": list(files.values()),
            "leftovers": leftovers, "duplicates": duplicates, "warnings": warnings,
            "notes": sum(bool(row["media"]) for row in rows), "assigned": len(assigned)}

def validate_notes(plan: dict, app: Any) -> None:
    """Keep cross-batch reuse legal; enforce the user's exclusivity only inside this plan."""
    if not plan.get("allocation"):
        return
    seen = set()
    counts: Counter = Counter()
    for note in plan["notes"]:
        draft = note["draft"]
        if len(draft["accounts"]) != 1 or draft["accounts"][0] != note["account"]:
            raise ValueError("每篇笔记必须绑定一个一致的目标账号")
        for mid in draft["media"]:
            digest = hashlib.sha256(app.media_path(mid).read_bytes()).hexdigest()
            if digest in seen:
                raise ValueError("本批出现重复图片，请在分配预览中调整；历史素材复用仍然允许")
            seen.add(digest)
            counts[note["account"]] += 1
    cap = plan["allocation"]["per_account"]
    if any(n > cap for n in counts.values()):
        raise ValueError(f"本批同一账号超过{cap}张；请调整目标账号，或重新设置每账号图片数")