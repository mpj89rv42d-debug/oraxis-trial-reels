#!/usr/bin/env python3
"""Публикует следующий ролик из очереди как пробный Reels (Trial Reels) в Instagram.

Очередь: папка queue/. Берётся первый по алфавиту .mp4/.mov.
Подпись: файл с тем же именем и расширением .txt (необязательно).
После публикации видео и подпись переносятся в published/, а в published/log.csv
дописывается строка с датой и id публикации.

Переменные окружения:
  IG_ACCESS_TOKEN   токен системного пользователя Meta (бессрочный) с правами
                    instagram_basic и instagram_content_publish
  IG_USER_ID        id профессионального аккаунта @oraxis_systems в Graph API
  GRAPH_HOST        graph.facebook.com (по умолчанию) или graph.instagram.com
  GRADUATION        MANUAL (по умолчанию: удачные ролики переводите к подписчикам
                    вручную в приложении) или SS_PERFORMANCE (Instagram решает сам)
  SHARE_TO_FEED     true/false, показывать ли ролик в сетке профиля (по умолчанию false)
  POSTS_PER_RUN     сколько роликов публиковать за один запуск (по умолчанию 1)
  VIDEO_BASE_URL    публичный адрес папки queue/, откуда Instagram скачает видео

Запуск: python publish.py [--dry-run]
"""
import csv
import datetime as dt
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_VERSION = "v23.0"
# graph.facebook.com — для токена системного пользователя (вход через Facebook для компаний);
# graph.instagram.com — для токена из «входа через Instagram».
GRAPH = f"https://{os.environ.get('GRAPH_HOST', 'graph.facebook.com')}/{API_VERSION}"
ROOT = Path(__file__).resolve().parent
QUEUE = ROOT / "queue"
DONE = ROOT / "published"
VIDEO_EXT = {".mp4", ".mov"}


def request(method, url, *, data=None, headers=None, body=None, timeout=600):
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {e.read().decode()}")


def next_video():
    videos = sorted(p for p in QUEUE.iterdir() if p.suffix.lower() in VIDEO_EXT)
    return videos[0] if videos else None


def main():
    dry_run = "--dry-run" in sys.argv
    per_run = max(1, int(os.environ.get("POSTS_PER_RUN", "1") or 1))
    for i in range(per_run):
        if not publish_one(dry_run):
            break
        if i + 1 < per_run and not dry_run:
            time.sleep(60)  # небольшая пауза между роликами


def publish_one(dry_run):
    video = next_video()
    if video is None:
        print("Очередь пуста, публиковать нечего.")
        return False

    caption_file = video.with_suffix(".txt")
    caption = caption_file.read_text(encoding="utf-8").strip() if caption_file.exists() else ""
    graduation = os.environ.get("GRADUATION", "MANUAL").upper()
    if graduation not in {"SS_PERFORMANCE", "MANUAL"}:
        raise SystemExit("GRADUATION должен быть SS_PERFORMANCE или MANUAL")
    share_to_feed = os.environ.get("SHARE_TO_FEED", "false").lower()

    print(f"Ролик: {video.name} ({video.stat().st_size / 1e6:.1f} МБ)")
    print(f"Подпись: {caption[:80]!r}{'…' if len(caption) > 80 else ''}")
    print(f"Режим перевода к подписчикам: {graduation}")
    if dry_run:
        print("Пробный прогон (--dry-run): ничего не отправлено.")
        return False

    token = os.environ["IG_ACCESS_TOKEN"]
    user_id = os.environ["IG_USER_ID"]
    auth = {"Authorization": f"Bearer {token}"}

    # 1. Контейнер Reels с пометкой «пробный».
    # trial_params Instagram принимает только при загрузке по ссылке (video_url),
    # в документации Meta для прямой загрузки файла (upload_type=resumable) его нет.
    params = {
        "media_type": "REELS",
        "caption": caption,
        "share_to_feed": share_to_feed,
        "trial_params": json.dumps({"graduation_strategy": graduation}),
    }
    base_url = os.environ.get("VIDEO_BASE_URL", "").rstrip("/")
    if not base_url:
        raise SystemExit("Не задан VIDEO_BASE_URL: без публичной ссылки на видео Instagram не делает ролик пробным.")
    params["video_url"] = f"{base_url}/{urllib.parse.quote(video.name)}"
    container = request("POST", f"{GRAPH}/{user_id}/media", headers=auth, data=params)
    container_id = container["id"]
    print(f"Контейнер создан: {container_id}, видео по ссылке {params['video_url']}")

    # 2. Ожидание обработки (до ~10 минут).
    for _ in range(60):
        status = request("GET", f"{GRAPH}/{container_id}?fields=status_code,status", headers=auth)
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in {"ERROR", "EXPIRED"}:
            raise SystemExit(f"Instagram не принял видео: {status}")
        time.sleep(10)
    else:
        raise SystemExit("Обработка видео не закончилась за 10 минут, попробуем в следующий запуск.")

    # 3. Публикация.
    published = request("POST", f"{GRAPH}/{user_id}/media_publish", headers=auth,
                        data={"creation_id": container_id})
    media_id = published["id"]
    print(f"Опубликовано как пробный Reels, id {media_id}")
    try:
        info = request("GET", f"{GRAPH}/{media_id}?fields=media_product_type,is_shared_to_feed,permalink", headers=auth)
        if str(info.get("is_shared_to_feed")).lower() == "true" and share_to_feed == "false":
            print("ВНИМАНИЕ: Instagram показал ролик в сетке, хотя просили не показывать.")
        print(f"Проверка Instagram: {info}")
    except SystemExit as e:
        print(f"Не удалось проверить публикацию: {e}")

    # 4. Перенос в published/ и журнал.
    DONE.mkdir(exist_ok=True)
    shutil.move(str(video), DONE / video.name)
    if caption_file.exists():
        shutil.move(str(caption_file), DONE / caption_file.name)
    log = DONE / "log.csv"
    new = not log.exists()
    with log.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["published_at_utc", "file", "media_id", "graduation"])
        w.writerow([dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), video.name, media_id, graduation])
    return True


if __name__ == "__main__":
    main()
