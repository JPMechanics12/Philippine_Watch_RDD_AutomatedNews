from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

import requests
from dotenv import load_dotenv

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo  # type: ignore


GRAPH_VERSION = os.getenv("FB_GRAPH_VERSION", "v25.0")
PAGE_NAME = os.getenv("FB_PAGE_NAME", "philippineswatchh").strip()
PAGE_ID = os.getenv("FB_PAGE_ID", "").strip()
PAGE_ACCESS_TOKEN = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()
TIMEZONE_NAME = os.getenv("FB_TIMEZONE", "Asia/Manila").strip()
BASE_FOLDER = Path(
    os.getenv(
        "PW_BASE_FOLDER",
        r"C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News",
    )
)
OUTPUT_ROOT = Path(os.getenv("PW_OUTPUT_FOLDER", str(BASE_FOLDER / "Output files")))
REQUEST_TIMEOUT = int(os.getenv("FB_REQUEST_TIMEOUT", "60"))
MAX_PAGES = int(os.getenv("FB_MAX_PAGES", "25"))
USER_AGENT = os.getenv(
    "PW_USER_AGENT",
    "PhilippinesWatchDailyCollector/1.0 (+local automation)",
)

API_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"
load_dotenv()

# Re-read env after loading .env
GRAPH_VERSION = os.getenv("FB_GRAPH_VERSION", GRAPH_VERSION)
PAGE_NAME = os.getenv("FB_PAGE_NAME", PAGE_NAME).strip()
PAGE_ID = os.getenv("FB_PAGE_ID", PAGE_ID).strip()
PAGE_ACCESS_TOKEN = os.getenv("FB_PAGE_ACCESS_TOKEN", PAGE_ACCESS_TOKEN).strip()
TIMEZONE_NAME = os.getenv("FB_TIMEZONE", TIMEZONE_NAME).strip()
BASE_FOLDER = Path(os.getenv("PW_BASE_FOLDER", str(BASE_FOLDER)))
OUTPUT_ROOT = Path(os.getenv("PW_OUTPUT_FOLDER", str(OUTPUT_ROOT)))
REQUEST_TIMEOUT = int(os.getenv("FB_REQUEST_TIMEOUT", str(REQUEST_TIMEOUT)))
MAX_PAGES = int(os.getenv("FB_MAX_PAGES", str(MAX_PAGES)))
USER_AGENT = os.getenv("PW_USER_AGENT", USER_AGENT)
API_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT})


@dataclass
class MediaAsset:
    url: str
    kind: str
    suggested_name: str
    fallback_ext: Optional[str] = None


class FBError(RuntimeError):
    pass


def now_local() -> datetime:
    return datetime.now(ZoneInfo(TIMEZONE_NAME))


def day_bounds_local(target_date: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    current = target_date.astimezone(ZoneInfo(TIMEZONE_NAME)) if target_date else now_local()
    start = datetime.combine(current.date(), dtime.min, tzinfo=ZoneInfo(TIMEZONE_NAME))
    end = start + timedelta(days=1)
    return start, end


def ensure_env() -> None:
    if not PAGE_ACCESS_TOKEN:
        raise FBError(
            "FB_PAGE_ACCESS_TOKEN is missing. Put your Page access token in the environment or .env file."
        )


def fb_get(path_or_url: str, *, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    params = dict(params or {})
    if "access_token" not in params:
        params["access_token"] = PAGE_ACCESS_TOKEN

    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        url = path_or_url
    else:
        path = path_or_url.lstrip("/")
        url = f"{API_BASE}/{path}"

    response = SESSION.get(url, params=params, timeout=REQUEST_TIMEOUT)
    if response.status_code >= 400:
        try:
            payload = response.json()
        except Exception:
            payload = response.text
        raise FBError(f"Facebook API error {response.status_code}: {payload}")

    payload = response.json()
    if isinstance(payload, dict) and payload.get("error"):
        raise FBError(json.dumps(payload["error"], ensure_ascii=False))
    return payload


def paginate(edge: str, *, params: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    page_count = 0
    next_ref: Optional[str] = edge
    next_params: Optional[Dict[str, Any]] = dict(params)

    while next_ref and page_count < MAX_PAGES:
        payload = fb_get(next_ref, params=next_params)
        next_params = None
        data = payload.get("data", []) if isinstance(payload, dict) else []
        for item in data:
            yield item
        next_ref = payload.get("paging", {}).get("next")
        page_count += 1


def resolve_page_id() -> str:
    if PAGE_ID:
        return PAGE_ID
    payload = fb_get(PAGE_NAME, params={"fields": "id,name"})
    page_id = str(payload.get("id", "")).strip()
    if not page_id:
        raise FBError(f"Could not resolve a Page ID from FB_PAGE_NAME={PAGE_NAME!r}")
    return page_id


def parse_fb_datetime(value: str) -> datetime:
    if value.endswith("Z"):
        value = value.replace("Z", "+00:00")
    return datetime.fromisoformat(value).astimezone(ZoneInfo(TIMEZONE_NAME))


def sanitize_name(value: str, max_len: int = 80) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    value = re.sub(r"_+", "_", value).strip("._")
    if not value:
        value = "item"
    return value[:max_len]


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def infer_ext_from_url(url: str) -> Optional[str]:
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix
    if suffix and len(suffix) <= 8:
        return suffix
    query = parse_qs(parsed.query)
    filename = query.get("filename") or query.get("file")
    if filename:
        suffix = Path(filename[0]).suffix
        if suffix:
            return suffix
    return None


def infer_ext_from_headers(response: requests.Response) -> Optional[str]:
    content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if not content_type:
        return None
    return mimetypes.guess_extension(content_type) or None


def download_file(url: str, dest_without_ext: Path, fallback_ext: Optional[str] = None) -> Optional[Path]:
    try:
        with SESSION.get(url, stream=True, timeout=REQUEST_TIMEOUT) as response:
            response.raise_for_status()
            ext = infer_ext_from_url(url) or infer_ext_from_headers(response) or fallback_ext or ".bin"
            if not ext.startswith("."):
                ext = f".{ext}"
            dest = dest_without_ext.with_suffix(ext)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "wb") as fh:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        fh.write(chunk)
            return dest
    except Exception as exc:
        print(f"[warn] Failed to download {url}: {exc}")
        return None


def extract_caption(item: Dict[str, Any]) -> str:
    for key in ("message", "description", "title", "story"):
        value = item.get(key)
        if value:
            return str(value)
    return ""


def normalize_media_url(url: Optional[str]) -> Optional[str]:
    if not url or not isinstance(url, str):
        return None
    return url.strip() or None


def collect_attachment_assets(attachments_data: Iterable[Dict[str, Any]]) -> Tuple[List[MediaAsset], List[str]]:
    assets: List[MediaAsset] = []
    seen: Set[str] = set()
    target_ids: List[str] = []

    def add_asset(url: Optional[str], kind: str, name: str, ext: Optional[str] = None) -> None:
        real_url = normalize_media_url(url)
        if not real_url or real_url in seen:
            return
        seen.add(real_url)
        assets.append(MediaAsset(real_url, kind=kind, suggested_name=name, fallback_ext=ext))

    def walk(att: Dict[str, Any], idx_prefix: str) -> None:
        media_type = str(att.get("media_type") or "unknown").lower()
        target = att.get("target") or {}
        target_id = target.get("id")
        if target_id:
            target_ids.append(str(target_id))

        media = att.get("media") or {}
        image = media.get("image") or {}
        image_src = image.get("src") or image.get("url")
        source = media.get("source") or att.get("source")
        url = att.get("url")

        if media_type in {"photo", "album", "multiple", "share", "link", "unknown"}:
            add_asset(image_src, "image", f"{idx_prefix}_image", ".jpg")
        elif media_type in {"video", "animated_image_video", "video_inline", "video_autoplay"}:
            add_asset(source, "video", f"{idx_prefix}_video", ".mp4")
            add_asset(image_src, "thumbnail", f"{idx_prefix}_thumb", ".jpg")
        else:
            add_asset(image_src, "image", f"{idx_prefix}_image", ".jpg")
            add_asset(source, "video", f"{idx_prefix}_video", ".mp4")

        add_asset(url, "link_preview", f"{idx_prefix}_link")

        subattachments = (att.get("subattachments") or {}).get("data", [])
        for sub_index, sub in enumerate(subattachments, start=1):
            walk(sub, f"{idx_prefix}_{sub_index}")

    for index, attachment in enumerate(attachments_data, start=1):
        walk(attachment, f"media_{index}")

    return assets, target_ids


def fetch_video_details(video_id: str) -> Dict[str, Any]:
    fields = [
        "id",
        "created_time",
        "description",
        "title",
        "permalink_url",
        "source",
        "picture",
        "thumbnails{uri,is_preferred}",
    ]
    return fb_get(video_id, params={"fields": ",".join(fields)})

def choose_best_thumbnail(thumbnails: Dict[str, Any]) -> Optional[str]:
    data = thumbnails.get("data", []) if isinstance(thumbnails, dict) else []
    preferred = None
    for item in data:
        uri = item.get("uri")
        if not uri:
            continue
        if item.get("is_preferred"):
            return str(uri)
        preferred = preferred or str(uri)
    return preferred

def fetch_today_posts(page_id: str, start_local: datetime, end_local: datetime) -> List[Dict[str, Any]]:
    fields = [
        "id",
        "created_time",
        "message",
        "story",
        "permalink_url",
        "full_picture",
        "status_type",
    ]
    params = {
        "fields": ",".join(fields),
        "limit": 100,
        "since": int(start_local.astimezone(timezone.utc).timestamp()),
        "until": int(end_local.astimezone(timezone.utc).timestamp()),
    }

    items: List[Dict[str, Any]] = []
    for item in paginate(f"{page_id}/published_posts", params=params):
        created_raw = item.get("created_time")
        if not created_raw:
            continue
        created_local = parse_fb_datetime(created_raw)
        if start_local <= created_local < end_local:
            items.append(item)
    return items
def fetch_reel_thumbnails(reel_id: str) -> Dict[str, Any]:
    """Fetch thumbnails for a reel via the dedicated edge."""
    try:
        payload = fb_get(f"{reel_id}/thumbnails", params={"fields": "uri,is_preferred"})
        return payload
    except FBError as exc:
        print(f"[warn] Could not fetch thumbnails for reel {reel_id}: {exc}")
        return {}
    
def fetch_today_reels(page_id: str, start_local: datetime, end_local: datetime) -> List[Dict[str, Any]]:
    fields = [
        "id",
        "created_time",
        "description",
        "permalink_url",
        "source",
        "picture",
        "thumbnails",   # <-- was "thumbnails{uri,is_preferred}"
        "title",
    ]
    params = {
        "fields": ",".join(fields),
        "limit": 100,
        "since": int(start_local.astimezone(timezone.utc).timestamp()),
        "until": int(end_local.astimezone(timezone.utc).timestamp()),
    }

    items: List[Dict[str, Any]] = []
    try:
        for item in paginate(f"{page_id}/video_reels", params=params):
            created_raw = item.get("created_time")
            if created_raw:
                created_local = parse_fb_datetime(created_raw)
                if start_local <= created_local < end_local:
                    items.append(item)
    except FBError as exc:
        print(f"[warn] Reels fetch failed: {exc}")
    return items


def post_folder_name(post: Dict[str, Any], prefix: str) -> str:
    created_local = parse_fb_datetime(post["created_time"]) if post.get("created_time") else now_local()
    post_id = str(post.get("id", "item")).replace("_", "-")
    caption = sanitize_name(extract_caption(post)[:50])
    base = f"{created_local.strftime('%H%M%S')}_{prefix}_{post_id}"
    if caption:
        base = f"{base}_{caption}"
    return sanitize_name(base, 140)


def save_post_item(date_folder: Path, post: Dict[str, Any], kind: str) -> Dict[str, Any]:
    item_folder = date_folder / post_folder_name(post, kind)
    item_folder.mkdir(parents=True, exist_ok=True)

    caption = extract_caption(post)
    if caption:
        write_text(item_folder / "caption.txt", caption)

    assets: List[MediaAsset] = []
    downloads: List[str] = []

    full_picture = post.get("full_picture")
    if full_picture:
        assets.append(MediaAsset(str(full_picture), kind="image", suggested_name="full_picture", fallback_ext=".jpg"))

    attachments = (post.get("attachments") or {}).get("data", [])
    attachment_assets, target_ids = collect_attachment_assets(attachments)
    assets.extend(attachment_assets)

    seen_download_urls: Set[str] = set()
    unique_assets: List[MediaAsset] = []
    for asset in assets:
        if asset.url in seen_download_urls:
            continue
        seen_download_urls.add(asset.url)
        unique_assets.append(asset)

    extra_video_details: List[Dict[str, Any]] = []
    for target_id in list(dict.fromkeys(target_ids)):
        try:
            video = fetch_video_details(target_id)
            extra_video_details.append(video)
            source = video.get("source")
            picture = video.get("picture")
            thumb = choose_best_thumbnail(video.get("thumbnails") or {})
            if source:
                unique_assets.append(MediaAsset(str(source), kind="video", suggested_name=f"video_{target_id}", fallback_ext=".mp4"))
            if thumb:
                unique_assets.append(MediaAsset(str(thumb), kind="thumbnail", suggested_name=f"video_{target_id}_thumb", fallback_ext=".jpg"))
            elif picture:
                unique_assets.append(MediaAsset(str(picture), kind="thumbnail", suggested_name=f"video_{target_id}_thumb", fallback_ext=".jpg"))
        except FBError as exc:
            print(f"[warn] Could not fetch video details for {target_id}: {exc}")

    # Reels edge items often already expose source/picture.
    if kind == "reel":
        source = post.get("source")
        picture = post.get("picture")
        reel_thumbnails = fetch_reel_thumbnails(str(post.get("id", ""))) if post.get("id") else {}
        thumb = choose_best_thumbnail(reel_thumbnails)
        if source:
            unique_assets.append(MediaAsset(str(source), kind="video", suggested_name="reel_video", fallback_ext=".mp4"))
        if thumb:
            unique_assets.append(MediaAsset(str(thumb), kind="thumbnail", suggested_name="reel_thumb", fallback_ext=".jpg"))
        elif picture:
            unique_assets.append(MediaAsset(str(picture), kind="thumbnail", suggested_name="reel_thumb", fallback_ext=".jpg"))
        if not source and post.get("id"):
            try:
                details = fetch_video_details(str(post["id"]))
                extra_video_details.append(details)
                if details.get("source"):
                    unique_assets.append(MediaAsset(str(details["source"]), kind="video", suggested_name="reel_video", fallback_ext=".mp4"))
                best_thumb = choose_best_thumbnail(details.get("thumbnails") or {})
                if best_thumb:
                    unique_assets.append(MediaAsset(str(best_thumb), kind="thumbnail", suggested_name="reel_thumb", fallback_ext=".jpg"))
                elif details.get("picture"):
                    unique_assets.append(MediaAsset(str(details["picture"]), kind="thumbnail", suggested_name="reel_thumb", fallback_ext=".jpg"))
            except FBError as exc:
                print(f"[warn] Could not fetch extra reel details: {exc}")

    saved_media: List[Dict[str, str]] = []
    media_folder = item_folder / "media"
    media_folder.mkdir(exist_ok=True)

    seen_final_urls: Set[str] = set()
    counter = 1
    for asset in unique_assets:
        if asset.url in seen_final_urls or asset.url.startswith("http") is False:
            continue
        seen_final_urls.add(asset.url)
        dest = media_folder / f"{counter:02d}_{sanitize_name(asset.suggested_name, 60)}"
        saved = download_file(asset.url, dest, asset.fallback_ext)
        if saved:
            downloads.append(str(saved))
            saved_media.append({
                "kind": asset.kind,
                "url": asset.url,
                "saved_to": str(saved),
            })
            counter += 1

    metadata = {
        "kind": kind,
        "page_name": PAGE_NAME,
        "page_id": PAGE_ID,
        "fetched_at": now_local().isoformat(),
        "post": post,
        "extra_video_details": extra_video_details,
        "saved_media": saved_media,
    }
    write_json(item_folder / "metadata.json", metadata)

    return {
        "kind": kind,
        "id": str(post.get("id", "")),
        "created_time": post.get("created_time"),
        "caption": caption,
        "folder": str(item_folder),
        "media_saved": len(saved_media),
        "permalink_url": post.get("permalink_url", ""),
    }


def main() -> int:
    ensure_env()
    page_id = resolve_page_id()
    globals()["PAGE_ID"] = page_id  # make resolved page id available in metadata

    start_local, end_local = day_bounds_local()
    date_folder = OUTPUT_ROOT / start_local.strftime("%Y-%m-%d")
    date_folder.mkdir(parents=True, exist_ok=True)

    print(f"[info] Page ID: {page_id}")
    print(f"[info] Collecting content from {start_local.isoformat()} to {end_local.isoformat()} ({TIMEZONE_NAME})")
    print(f"[info] Output folder: {date_folder}")

    posts = fetch_today_posts(page_id, start_local, end_local)
    reels = fetch_today_reels(page_id, start_local, end_local)

    summary_items: List[Dict[str, Any]] = []
    for post in posts:
        summary_items.append(save_post_item(date_folder, post, kind="post"))

    existing_ids = {item["id"] for item in summary_items}
    for reel in reels:
        if str(reel.get("id", "")) in existing_ids:
            continue
        summary_items.append(save_post_item(date_folder, reel, kind="reel"))

    summary = {
        "page_name": PAGE_NAME,
        "page_id": page_id,
        "timezone": TIMEZONE_NAME,
        "range_start": start_local.isoformat(),
        "range_end": end_local.isoformat(),
        "posts_found": len(posts),
        "reels_found": len(reels),
        "items_saved": len(summary_items),
        "items": summary_items,
    }
    write_json(date_folder / "run_summary.json", summary)

    latest_pointer = {
        "last_run": now_local().isoformat(),
        "latest_output_folder": str(date_folder),
        "summary_file": str(date_folder / "run_summary.json"),
    }
    write_json(OUTPUT_ROOT / "latest_run.json", latest_pointer)

    print(f"[done] Saved {len(summary_items)} item(s) to {date_folder}")
    print(f"[done] Summary: {date_folder / 'run_summary.json'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FBError as exc:
        print(f"[error] {exc}")
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("[error] Interrupted by user")
        raise SystemExit(130)
