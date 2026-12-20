#!/usr/bin/env python3
"""Собирает статистику по опубликованным роликам из published/log.csv в published/stats.csv."""
import csv
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

API_VERSION = "v23.0"
GRAPH = f"https://{os.environ.get('GRAPH_HOST', 'graph.facebook.com')}/{API_VERSION}"
ROOT = Path(__file__).resolve().parent
LOG = ROOT / "published" / "log.csv"
OUT = ROOT / "published" / "stats.csv"


def get(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:300]}


def main():
    token = os.environ["IG_ACCESS_TOKEN"]
    rows = list(csv.DictReader(LOG.open(encoding="utf-8")))
    out = []
    for row in rows:
        mid = row["media_id"]
        info = get(f"{GRAPH}/{mid}?fields=permalink,like_count,comments_count,is_shared_to_feed,media_product_type", token)
        ins = get(f"{GRAPH}/{mid}/insights?metric=views,reach,saved,shares,ig_reels_avg_watch_time", token)
        metrics = {m["name"]: m["values"][0]["value"] for m in ins.get("data", [])}
        out.append({
            "file": row["file"],
            "published_at_utc": row["published_at_utc"],
            "graduation": row["graduation"],
            "permalink": info.get("permalink", ""),
            "is_shared_to_feed": info.get("is_shared_to_feed", ""),
            "likes": info.get("like_count", ""),
            "comments": info.get("comments_count", ""),
            "views": metrics.get("views", ""),
            "reach": metrics.get("reach", ""),
            "saved": metrics.get("saved", ""),
            "shares": metrics.get("shares", ""),
            "avg_watch_ms": metrics.get("ig_reels_avg_watch_time", ""),
            "error": (info.get("error") or ins.get("error") or "")[:200],
        })
        print(out[-1])
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)


if __name__ == "__main__":
    main()
