"""Automated 3-day Facebook Page & Instagram Business publisher for Indira IVF."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
QUEUE_FILE = BASE_DIR / os.getenv("QUEUE_FILE", "queue.json")
API_VERSION = os.getenv("META_API_VERSION", "v21.0")
POST_INTERVAL_DAYS = int(os.getenv("POST_INTERVAL_DAYS", "3"))
IST = timezone(timedelta(hours=5, minutes=30))
CONTAINER_POLL_SECONDS = 5
CONTAINER_MAX_WAIT_SECONDS = 90


def load_queue(queue_path: Path) -> list[dict[str, Any]]:
    if not queue_path.exists():
        raise FileNotFoundError(f"Queue file not found: {queue_path}")
    return json.loads(queue_path.read_text(encoding="utf-8"))


def save_queue(queue_path: Path, queue: list[dict[str, Any]]) -> None:
    queue_path.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_last_published_date_ist(queue: list[dict[str, Any]]) -> datetime.date | None:
    """Return the most recent published_at date in IST across all queue items."""
    dates = []
    for item in queue:
        ts = item.get("published_at")
        if not ts:
            continue
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        dates.append(dt.astimezone(IST).date())
    return max(dates) if dates else None


def is_post_due(queue: list[dict[str, Any]], interval_days: int) -> tuple[bool, str]:
    """Check whether enough days have elapsed since the last published post."""
    last_date = get_last_published_date_ist(queue)
    if last_date is None:
        return True, "No posts published yet; first post is due immediately."

    today_ist = datetime.now(IST).date()
    days_since = (today_ist - last_date).days
    next_due = last_date + timedelta(days=interval_days)
    if days_since >= interval_days:
        return True, f"Last posted on {last_date} ({days_since} days ago >= {interval_days}). Post is due today ({today_ist})."
    remaining = interval_days - days_since
    return (
        False,
        f"Last posted on {last_date} ({days_since} day(s) ago). Next post due in {remaining} day(s) on {next_due}.",
    )


def select_next_post(queue: list[dict[str, Any]], post_id: str | None = None) -> dict[str, Any] | None:
    """Select either a specific post_id or the next pending/partial post."""
    if post_id:
        norm = post_id.strip().zfill(2) if post_id.strip().isdigit() else post_id.strip()
        for item in queue:
            if item.get("id") == norm:
                return item
        raise ValueError(f"Post ID '{post_id}' not found in queue.json")

    for status in ("partial", "pending"):
        for item in queue:
            if item.get("status") == status:
                return item
    return None


def validate_jpeg(abs_image: Path) -> tuple[int, int, int]:
    if not abs_image.exists():
        raise FileNotFoundError(f"Image file missing: {abs_image}")
    with Image.open(abs_image) as img:
        w, h = img.size
        fmt = img.format
    if fmt != "JPEG":
        raise ValueError(f"Image must be JPEG for Instagram Graph API, got {fmt}: {abs_image}")
    size_bytes = abs_image.stat().st_size
    if size_bytes > 8 * 1024 * 1024:
        raise ValueError(f"Image exceeds 8 MB Instagram limit ({size_bytes} bytes): {abs_image}")
    return w, h, size_bytes


def build_public_image_url(rel_image: str) -> str:
    base_url = os.getenv("PUBLIC_MEDIA_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        repo = os.getenv("GITHUB_REPOSITORY", "").strip()
        branch = os.getenv("GITHUB_REF_NAME", "main").strip() or "main"
        if not repo:
            raise RuntimeError("Set GITHUB_REPOSITORY or PUBLIC_MEDIA_BASE_URL to construct public image URL for Instagram.")
        base_url = f"https://raw.githubusercontent.com/{repo}/{branch}"
    return f"{base_url}/{rel_image.lstrip('/')}"


def resolve_ig_api_host(access_token: str) -> str:
    return "https://graph.facebook.com" if access_token.startswith("EAA") else "https://graph.instagram.com"


def verify_facebook_credentials(page_id: str, page_token: str) -> None:
    resp = requests.get(
        f"https://graph.facebook.com/{API_VERSION}/{page_id}",
        params={"fields": "id,name", "access_token": page_token},
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(f"Facebook credential check failed ({resp.status_code}): {resp.text}")
    info = resp.json()
    print(f"[FB] Verified Page: {info.get('name', '?')} (id={info.get('id', page_id)})")


def verify_instagram_credentials(ig_user_id: str, ig_token: str) -> None:
    host = resolve_ig_api_host(ig_token)
    resp = requests.get(
        f"{host}/{API_VERSION}/{ig_user_id}",
        params={"fields": "id,username", "access_token": ig_token},
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(f"Instagram credential check failed ({resp.status_code}): {resp.text}")
    info = resp.json()
    print(f"[IG] Verified Account: @{info.get('username', '?')} (id={info.get('id', ig_user_id)}) via {host}")


def publish_to_facebook_page(page_id: str, page_token: str, abs_image: Path, caption: str) -> str:
    """Upload a photo directly to the Facebook Page feed."""
    url = f"https://graph.facebook.com/{API_VERSION}/{page_id}/photos"
    with open(abs_image, "rb") as img_file:
        resp = requests.post(
            url,
            data={
                "caption": caption,
                "published": "true",
                "access_token": page_token,
            },
            files={"source": (abs_image.name, img_file, "image/jpeg")},
            timeout=60,
        )
    if not resp.ok:
        raise RuntimeError(f"Facebook photo publish failed ({resp.status_code}): {resp.text}")
    data = resp.json()
    post_id = data.get("post_id") or data.get("id")
    print(f"[FB SUCCESS] Published Facebook Page post ID: {post_id}")
    return str(post_id)


def wait_for_ig_container(api_host: str, creation_id: str, access_token: str) -> None:
    deadline = time.time() + CONTAINER_MAX_WAIT_SECONDS
    while time.time() < deadline:
        resp = requests.get(
            f"{api_host}/{API_VERSION}/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"IG container status check failed ({resp.status_code}): {resp.text}")
        data = resp.json()
        status = data.get("status_code") or data.get("status")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG media container failed: {data}")
        time.sleep(CONTAINER_POLL_SECONDS)
    raise TimeoutError(f"Timed out waiting for Instagram container {creation_id} to finish.")


def publish_to_instagram(ig_user_id: str, ig_token: str, image_url: str, caption: str) -> str:
    """Create and publish an Instagram feed photo via Instagram Graph API."""
    head = requests.head(image_url, allow_redirects=True, timeout=20)
    if head.status_code >= 400:
        raise RuntimeError(
            f"Public image URL returned HTTP {head.status_code} ({image_url}). "
            "Ensure the repository is public or PUBLIC_MEDIA_BASE_URL is configured."
        )

    api_host = resolve_ig_api_host(ig_token)
    create_resp = requests.post(
        f"{api_host}/{API_VERSION}/{ig_user_id}/media",
        data={
            "image_url": image_url,
            "caption": caption,
            "access_token": ig_token,
        },
        timeout=45,
    )
    if not create_resp.ok:
        raise RuntimeError(f"IG container creation failed ({create_resp.status_code}): {create_resp.text}")

    creation_id = create_resp.json()["id"]
    print(f"[IG] Created media container {creation_id}, waiting for processing...")
    wait_for_ig_container(api_host, creation_id, ig_token)

    publish_resp = requests.post(
        f"{api_host}/{API_VERSION}/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": ig_token},
        timeout=45,
    )
    if not publish_resp.ok:
        raise RuntimeError(f"IG media publish failed ({publish_resp.status_code}): {publish_resp.text}")

    media_id = publish_resp.json()["id"]
    print(f"[IG SUCCESS] Published Instagram media ID: {media_id}")
    return str(media_id)


def main() -> int:
    parser = argparse.ArgumentParser(description="Indira IVF 3-Day Facebook & Instagram Auto-Poster")
    parser.add_argument("--dry-run", action="store_true", help="Validate schedule, image, and API tokens without posting")
    parser.add_argument("--force", action="store_true", help="Bypass the 3-day interval check")
    parser.add_argument("--post-id", default="", help="Optional specific post ID (01..50)")
    parser.add_argument(
        "--platform",
        choices=("both", "facebook", "instagram"),
        default="both",
        help="Target platform(s) to publish to",
    )
    args = parser.parse_args()

    queue = load_queue(QUEUE_FILE)
    due, reason = is_post_due(queue, POST_INTERVAL_DAYS)
    print(f"[SCHEDULE] {reason}")

    if not due and not args.force and not args.post_id and not args.dry_run:
        print("[SKIP] Interval has not elapsed yet. Nothing to post today.")
        return 0

    post = select_next_post(queue, args.post_id or None)
    if not post:
        print("[DONE] All 50 posts in queue.json have been published!")
        return 0

    rel_image = post["image"]
    abs_image = BASE_DIR / rel_image
    w, h, size_bytes = validate_jpeg(abs_image)

    print("=" * 68)
    print(f"Post ID   : {post['id']} [{post.get('language', '')}] - {post.get('title', '')}")
    print(f"Image     : {rel_image} ({w}x{h}, {size_bytes // 1024} KB, JPEG)")
    print(f"Platform  : {args.platform}")
    print(f"Caption   :\n{post['caption']}\n")
    print("=" * 68)

    fb_page_id = os.getenv("FB_PAGE_ID", "").strip()
    fb_token = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_USER_ID", "").strip()
    ig_token = os.getenv("IG_ACCESS_TOKEN", "").strip() or fb_token

    want_fb = args.platform in ("both", "facebook")
    want_ig = args.platform in ("both", "instagram")

    if args.dry_run:
        if want_fb and fb_page_id and fb_token:
            verify_facebook_credentials(fb_page_id, fb_token)
        if want_ig:
            if os.getenv("GITHUB_REPOSITORY") or os.getenv("PUBLIC_MEDIA_BASE_URL"):
                print(f"[IG] Image URL: {build_public_image_url(rel_image)}")
            if ig_user_id and ig_token:
                verify_instagram_credentials(ig_user_id, ig_token)
        print("[DRY RUN] Validation succeeded. No posts published and queue.json unchanged.")
        return 0

    errors: list[str] = []

    if want_fb:
        if post.get("fb_post_id") and not args.force:
            print(f"[FB] Already published (fb_post_id={post['fb_post_id']}), skipping duplicate FB upload.")
        else:
            if not fb_page_id or not fb_token:
                errors.append("Missing FB_PAGE_ID or FB_PAGE_ACCESS_TOKEN secret.")
            else:
                try:
                    post["fb_post_id"] = publish_to_facebook_page(
                        page_id=fb_page_id,
                        page_token=fb_token,
                        abs_image=abs_image,
                        caption=post["caption"],
                    )
                except Exception as exc:
                    errors.append(f"Facebook error: {exc}")

    if want_ig:
        if post.get("ig_media_id") and not args.force:
            print(f"[IG] Already published (ig_media_id={post['ig_media_id']}), skipping duplicate IG upload.")
        else:
            if not ig_user_id or not ig_token:
                errors.append("Missing IG_USER_ID or IG_ACCESS_TOKEN / FB_PAGE_ACCESS_TOKEN secret.")
            else:
                try:
                    image_url = build_public_image_url(rel_image)
                    post["ig_media_id"] = publish_to_instagram(
                        ig_user_id=ig_user_id,
                        ig_token=ig_token,
                        image_url=image_url,
                        caption=post["caption"],
                    )
                except Exception as exc:
                    errors.append(f"Instagram error: {exc}")

    fb_done = (not want_fb) or bool(post.get("fb_post_id"))
    ig_done = (not want_ig) or bool(post.get("ig_media_id"))

    if fb_done and ig_done:
        post["status"] = "published"
        post["published_at"] = datetime.now(timezone.utc).isoformat()
        post.pop("last_error", None)
    elif post.get("fb_post_id") or post.get("ig_media_id"):
        post["status"] = "partial"
        post["last_error"] = " | ".join(errors)
    else:
        post["last_error"] = " | ".join(errors)

    save_queue(QUEUE_FILE, queue)

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print(f"[SUCCESS] Post {post['id']} published and saved to queue.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
