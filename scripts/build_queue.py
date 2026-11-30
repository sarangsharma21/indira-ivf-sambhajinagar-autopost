"""Build Instagram/Facebook-ready JPEGs and queue.json from posts_50/."""

from __future__ import annotations

import json
import re
from pathlib import Path
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
POSTS_DIR = BASE_DIR / "posts_50"
READY_DIR = BASE_DIR / "posts_ready"
CAPTIONS_MD = POSTS_DIR / "captions_and_hashtags.md"
QUEUE_FILE = BASE_DIR / "queue.json"

HEADER_RE = re.compile(r"^##\s+(\d+)\.\s+\[(EN|MR)\]\s+(.+?)\s*$")
FIELD_RE = re.compile(r"^-\s+\*\*(File|Caption|CTA|Hashtags):\*\*\s*(.+?)\s*$")


def parse_captions_md(md_path: Path) -> list[dict[str, str]]:
    """Parse all post entries from captions_and_hashtags.md."""
    lines = md_path.read_text(encoding="utf-8").splitlines()
    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None

    for line in lines:
        header_match = HEADER_RE.match(line)
        if header_match:
            if current:
                entries.append(current)
            current = {
                "id": header_match.group(1).zfill(2),
                "language": header_match.group(2),
                "title": header_match.group(3).strip(),
            }
            continue

        if current:
            field_match = FIELD_RE.match(line)
            if field_match:
                key = field_match.group(1).lower()
                val = field_match.group(2).strip().strip("`")
                current[key] = val

    if current:
        entries.append(current)

    return entries


def convert_to_jpeg(src_png: Path, dst_jpg: Path) -> tuple[int, int, int]:
    """Convert a PNG graphic to an Instagram/Facebook-compliant sRGB JPEG."""
    dst_jpg.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_png) as img:
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            background.paste(rgba, mask=rgba.split()[3])
            rgb = background
        else:
            rgb = img.convert("RGB")
        rgb.save(dst_jpg, format="JPEG", quality=95, optimize=True, subsampling=0)
        w, h = rgb.size
    return w, h, dst_jpg.stat().st_size


def format_full_caption(entry: dict[str, str]) -> str:
    """Format title, caption body, CTA, and hashtags into a clean social caption."""
    parts = [
        entry["title"],
        entry["caption"],
        entry["cta"],
        entry["hashtags"],
    ]
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def main() -> int:
    if not CAPTIONS_MD.exists():
        raise FileNotFoundError(f"Missing captions file: {CAPTIONS_MD}")

    existing_by_id: dict[str, dict] = {}
    if QUEUE_FILE.exists():
        for item in json.loads(QUEUE_FILE.read_text(encoding="utf-8")):
            existing_by_id[item["id"]] = item

    entries = parse_captions_md(CAPTIONS_MD)
    if len(entries) != 50:
        raise RuntimeError(f"Expected 50 entries in {CAPTIONS_MD}, found {len(entries)}")

    queue: list[dict] = []
    for entry in entries:
        for required in ("file", "caption", "cta", "hashtags"):
            if not entry.get(required):
                raise RuntimeError(f"Post {entry['id']} is missing required field '{required}'")

        src_png = POSTS_DIR / entry["file"]
        if not src_png.exists():
            raise FileNotFoundError(f"Missing PNG for post {entry['id']}: {src_png}")

        jpg_name = f"{src_png.stem}.jpg"
        dst_jpg = READY_DIR / jpg_name
        w, h, size_bytes = convert_to_jpeg(src_png, dst_jpg)

        prev = existing_by_id.get(entry["id"], {})
        queue.append(
            {
                "id": entry["id"],
                "language": entry["language"],
                "title": entry["title"],
                "source_png": f"posts_50/{src_png.name}",
                "image": f"posts_ready/{jpg_name}",
                "width": w,
                "height": h,
                "size_bytes": size_bytes,
                "caption": format_full_caption(entry),
                "status": prev.get("status", "pending"),
                "published_at": prev.get("published_at"),
                "fb_post_id": prev.get("fb_post_id"),
                "ig_media_id": prev.get("ig_media_id"),
            }
        )

    QUEUE_FILE.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Built {len(queue)} posts into {READY_DIR.name}/ and {QUEUE_FILE.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
