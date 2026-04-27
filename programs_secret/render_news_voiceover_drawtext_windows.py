#!/usr/bin/env python3
r"""
render_news_voiceover_drawtext_windows.py

Philippines Watch recap renderer for Windows.

Default:
- auto-uses the latest valid folder inside Automated News\Output files
- 15 seconds per news item
- no voiceover unless --with-voiceover is used
- loops background music from Design if available
- uses Design\Infog.png as the template overlay
- uses an enlarged blurred version of the story media as background
- centers the clear post/reel media
- keeps RECAP untouched
- writes the date in the lower-left red strip
- removes/covers the gray strip on the lower-right
- uses actual reel video when both video and thumbnail exist
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}

WIDTH = 1920
HEIGHT = 1080
FPS = 30

BASE_DIR = Path(r"C:\Users\Mark Bona\OneDrive\Desktop\PhilippineWatch\Automated News")
OUTPUT_FILES_DIR = BASE_DIR / "Output files"
DESIGN_DIR = BASE_DIR / "Design"
FONT_DIR = DESIGN_DIR / "Font"
INFOG_PATH = DESIGN_DIR / "Infog.png"

DATE_FONT_FILE = FONT_DIR / "Poppins-BoldItalic.ttf"
HEADLINE_FONT_FILE = FONT_DIR / "Poppins-SemiBold.ttf"
INTRO_FONT_FILE = FONT_DIR / "Poppins-Bold.ttf"

DEFAULT_STORY_DURATION = 15.0
VOICEOVER_LEADOUT = 0.6
INTRO_DURATION = 4.0

MEDIA_X = 386
MEDIA_Y = 64
MEDIA_W = 1148
MEDIA_H = 769

BOTTOM_COVER_X = 228
BOTTOM_COVER_Y = 548
BOTTOM_COVER_W = 796
BOTTOM_COVER_H = 28
BOTTOM_COVER_COLOR = "0x4E1186@1.0"

DATE_AREA_X = 0
DATE_AREA_Y = 548
DATE_AREA_W = 228
DATE_AREA_H = 28
DATE_FONT_SIZE = 17

HEADLINE_AREA_X = 8
HEADLINE_AREA_Y = 452
HEADLINE_AREA_W = 1008
HEADLINE_AREA_H = 92
HEADLINE_BASE_SIZE = 30
HEADLINE_MIN_SIZE = 20
HEADLINE_BASE_LINE_HEIGHT = 31
HEADLINE_MAX_LINES = 2

EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002702-\U000027B0"
    "\U000024C2-\U0001F251"
    "]+",
    flags=re.UNICODE,
)
HASHTAG_TOKEN_RE = re.compile(r"(?<!\w)#\w+")
URL_RE = re.compile(r"https?://\S+|www\.\S+", flags=re.IGNORECASE)
LEADING_PUNCT_RE = re.compile(r"^[^A-Za-z0-9]+")


def ensure_exists(path: Path, label: str) -> Path:
    if not path.exists():
        raise FileNotFoundError(f"{label} not found: {path}")
    return path


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def remove_emoji(text: str) -> str:
    return EMOJI_RE.sub("", text or "")


def normalize_line(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00a0", " ")
    text = remove_emoji(text)
    text = URL_RE.sub("", text)
    text = HASHTAG_TOKEN_RE.sub("", text)
    text = text.replace("\\n", " ")
    text = re.sub(r"[_*~`]+", "", text)
    text = text.replace("“", '"').replace("”", '"')
    text = text.replace("‘", "'").replace("’", "'")
    return normalize_spaces(text)


def escape_drawtext(text: str) -> str:
    text = text or ""
    text = text.replace("'", "’")
    text = text.replace("\\", "\\\\")
    text = text.replace(":", r"\:")
    text = text.replace(",", r"\,")
    text = text.replace(";", r"\;")
    text = text.replace("[", r"\[").replace("]", r"\]")
    text = text.replace("%", r"\%")
    return text


def ffmpeg_fontfile(path: Path) -> str:
    return escape_drawtext(str(path).replace("\\", "/"))


def concat_quote(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", r"'\''")


def run_cmd(cmd: Sequence[str], *, quiet: bool = False) -> None:
    if not quiet:
        print("  [cmd]", " ".join(str(x) for x in cmd))
    result = subprocess.run(list(cmd), capture_output=quiet, text=True)
    if result.returncode != 0:
        if quiet:
            if result.stdout:
                print(result.stdout[-4000:])
            if result.stderr:
                print(result.stderr[-4000:])
        raise subprocess.CalledProcessError(result.returncode, list(cmd), result.stdout, result.stderr)


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    value = json.loads(result.stdout).get("format", {}).get("duration")
    if value is None:
        raise ValueError(f"Cannot determine duration for {path}")
    return float(value)


def wrap_text(text: str, max_chars: int) -> List[str]:
    words = normalize_spaces(text).split()
    if not words:
        return []
    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def split_caption_parts(caption: str) -> Tuple[str, str]:
    raw_lines = [line.strip() for line in unicodedata.normalize("NFKC", caption or "").splitlines()]
    cleaned_lines: List[str] = []

    for raw in raw_lines:
        if not raw:
            continue
        line = normalize_line(raw)
        if not line:
            continue
        if raw.strip().startswith("#") or line.startswith("#"):
            continue
        if raw.lstrip().startswith(("🎥", "📹", "📷", "🎞", "▶", "►")):
            line = re.sub(r"^[^A-Za-z0-9]+:?\s*", "", line)
            if line:
                line = f"Video: {line}"
        cleaned_lines.append(line)

    if not cleaned_lines:
        return "Breaking News", ""

    headline = LEADING_PUNCT_RE.sub("", cleaned_lines[0]).strip()
    headline = normalize_spaces(headline) or "Breaking News"
    body = normalize_spaces(" ".join(cleaned_lines[1:]))
    return headline, body


def extract_headline(caption: str, max_chars: int = 220) -> str:
    headline, _ = split_caption_parts(caption)
    headline = normalize_spaces(headline)
    if len(headline) > max_chars:
        headline = headline[:max_chars].strip()
    return headline or "Breaking News"


def make_tts_text(caption: str) -> str:
    headline, body = split_caption_parts(caption)
    return normalize_spaces(f"{headline}. {body}" if body else headline)


def slugify(text: str, fallback: str = "story") -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", text or "").strip("._-")
    return value[:100] or fallback


def format_story_date(dt: datetime) -> str:
    full = dt.strftime("%B %d, %Y")
    short = dt.strftime("%b %d, %Y")
    # Keep the user-preferred title case when it fits; otherwise fall back to the abbreviated month.
    return full if estimate_text_width(full, DATE_FONT_SIZE) <= (DATE_AREA_W - 18) else short


def build_story_date(item: Dict, fallback_date: str) -> str:
    meta = item.get("meta") or {}
    summary = item.get("summary") or {}
    candidates: List[str] = []

    for key in ("created_time", "created_at", "timestamp", "publish_time", "published_at", "date", "datetime"):
        value = meta.get(key) or summary.get(key)
        if value:
            candidates.append(str(value))

    for value in candidates:
        raw = value.strip()
        if not raw:
            continue
        try:
            return format_story_date(datetime.fromisoformat(raw.replace("Z", "+00:00")))
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y"):
            try:
                return format_story_date(datetime.strptime(raw, fmt))
            except ValueError:
                continue

    for fmt in ("%Y-%m-%d", "%Y_%m_%d", "%Y%m%d"):
        try:
            return format_story_date(datetime.strptime(fallback_date, fmt))
        except ValueError:
            continue
    return fallback_date


def has_news_content(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    try:
        return any(child.is_dir() and (child / "media").exists() for child in folder.iterdir())
    except OSError:
        return False


def parse_date_folder_name(name: str) -> float:
    for fmt in ("%Y-%m-%d", "%Y_%m_%d", "%Y%m%d"):
        try:
            return datetime.strptime(name, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def find_latest_output_folder(output_root: Path) -> Path:
    ensure_exists(output_root, "Output files folder")
    candidates = [p for p in output_root.iterdir() if has_news_content(p)]
    if not candidates:
        raise FileNotFoundError(f"No valid news output folders found inside: {output_root}")
    return max(candidates, key=lambda p: (p.stat().st_mtime, parse_date_folder_name(p.name), p.name.lower()))


def find_items(folder: Path) -> Tuple[List[Dict], str, str]:
    summary_path = folder / "run_summary.json"
    summary_meta: Dict[str, Dict] = {}
    page_name = "Philippines Watch"
    date_label = folder.name

    if summary_path.exists():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            page_name = summary.get("page_name", page_name)
            for entry in summary.get("items", []):
                entry_folder = entry.get("folder", "")
                folder_name = Path(entry_folder).name if entry_folder else ""
                if folder_name:
                    summary_meta[folder_name] = entry
        except Exception as exc:
            print(f"[warn] Could not read run_summary.json: {exc}")

    items: List[Dict] = []
    for subdir in sorted(folder.iterdir()):
        if not subdir.is_dir() or not (subdir / "media").exists():
            continue

        caption = ""
        cap_path = subdir / "caption.txt"
        if cap_path.exists():
            caption = cap_path.read_text(encoding="utf-8", errors="ignore").strip()

        meta: Dict = {}
        kind = "post"
        meta_path = subdir / "metadata.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8", errors="ignore"))
                kind = meta.get("kind", kind)
            except Exception:
                meta = {}

        summary_entry = summary_meta.get(subdir.name, {})
        if not caption:
            caption = summary_entry.get("caption", "")
        if summary_entry.get("kind"):
            kind = summary_entry.get("kind", kind)

        items.append({"folder": subdir, "name": subdir.name, "kind": kind, "caption": caption, "meta": meta, "summary": summary_entry})

    return items, page_name, date_label


def choose_media(item: Dict) -> Tuple[Path, str]:
    media_dir = item["folder"] / "media"
    if not media_dir.exists():
        raise FileNotFoundError(f"No media directory in {item['folder']}")

    files = sorted(p for p in media_dir.iterdir() if p.is_file())
    videos = [p for p in files if p.suffix.lower() in VIDEO_EXTENSIONS]
    images = [p for p in files if p.suffix.lower() in IMAGE_EXTENSIONS]

    def image_key(path: Path) -> Tuple[int, str]:
        name = path.name.lower()
        if "thumb" in name or "thumbnail" in name:
            return (9, name)
        if any(token in name for token in ("infog", "infographic", "post", "card")):
            return (0, name)
        return (3, name)

    def video_key(path: Path) -> Tuple[int, str]:
        name = path.name.lower()
        score = 5
        if "reel" in name:
            score -= 3
        if "video" in name:
            score -= 2
        return (score, name)

    videos = sorted(videos, key=video_key)
    images = sorted(images, key=image_key)

    kind = str(item.get("kind") or "post").lower()
    has_thumbnail = any("thumb" in p.name.lower() or "thumbnail" in p.name.lower() for p in images)

    if videos and (kind == "reel" or has_thumbnail or any("reel" in p.name.lower() for p in videos)):
        return videos[0], "video"

    if images:
        return images[0], "image"
    if videos:
        return videos[0], "video"
    raise FileNotFoundError(f"No supported media found in {media_dir}")



def item_has_video(item: Dict) -> bool:
    media_dir = item["folder"] / "media"
    if not media_dir.exists():
        return False
    return any(p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS for p in media_dir.iterdir())


def headline_key(item: Dict) -> str:
    headline = extract_headline(item.get("caption", ""))
    value = re.sub(r"[^A-Z0-9]+", "", headline.upper())
    return value[:120]


def remove_reel_thumbnail_duplicates(items: List[Dict]) -> List[Dict]:
    """Skip still-image posts that duplicate a reel/video item.

    Some scraped reel posts produce both:
      1) a reel folder with 01_reel_video.mp4
      2) a post/item folder with 01_full_picture.jpg thumbnail

    The recap should use only the video version.
    """
    reel_keys = set()
    for item in items:
        kind = str(item.get("kind") or "").lower()
        if kind == "reel" or item_has_video(item):
            key = headline_key(item)
            if key:
                reel_keys.add(key)

    filtered: List[Dict] = []
    skipped = 0
    for item in items:
        key = headline_key(item)
        kind = str(item.get("kind") or "").lower()
        if key in reel_keys and not item_has_video(item) and kind != "reel":
            skipped += 1
            continue
        filtered.append(item)

    if skipped:
        print(f"[info] Skipped {skipped} duplicate reel thumbnail/post item(s).")
    return filtered


def find_existing_voiceover(item_folder: Path) -> Optional[Path]:
    search_dirs = [item_folder, item_folder / "media", item_folder / "audio", item_folder / "voiceover"]
    candidates: List[Path] = []
    for search_dir in search_dirs:
        if not search_dir.exists() or not search_dir.is_dir():
            continue
        for path in sorted(search_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            lower = path.name.lower()
            if any(token in lower for token in ("voice", "vo", "tts", "narration", "headline")):
                return path
            if "bgm" in lower or "music" in lower:
                continue
            candidates.append(path)
    return candidates[0] if candidates else None


def generate_voiceover_windows(text: str, output_wav: Path, work_dir: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("Automatic voiceover generation is only supported on Windows")

    text_path = work_dir / f"{output_wav.stem}_tts.txt"
    ps_path = work_dir / f"{output_wav.stem}_tts.ps1"
    text_path.write_text(text, encoding="utf-8")

    ps_text_path = str(text_path).replace("'", "''")
    ps_output_wav = str(output_wav).replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Speech\n"
        f"$readerPath = '{ps_text_path}'\n"
        f"$outPath = '{ps_output_wav}'\n"
        "$text = Get-Content -LiteralPath $readerPath -Raw -Encoding UTF8\n"
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$voices = $synth.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo }\n"
        "$preferred = $voices | Where-Object {\n"
        "    ($_.Culture -and $_.Culture.Name -match '^fil') -or\n"
        "    ($_.Name -match 'tagalog|filipino|filipina') -or\n"
        "    ($_.Description -match 'tagalog|filipino|filipina')\n"
        "} | Select-Object -First 1\n"
        "if (-not $preferred) { $preferred = $voices | Select-Object -First 1 }\n"
        "if ($preferred) { $synth.SelectVoice($preferred.Name) }\n"
        "$synth.Rate = 0\n"
        "$synth.Volume = 100\n"
        "$synth.SetOutputToWaveFile($outPath)\n"
        "$synth.Speak($text)\n"
        "$synth.Dispose()\n"
    )
    ps_path.write_text(ps_script, encoding="utf-8")
    run_cmd(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_path)], quiet=True)

    if not output_wav.exists():
        raise RuntimeError(f"Voiceover generation failed for {output_wav.name}")
    return output_wav


def get_voiceover_path(item: Dict, temp_dir: Path, *, enabled: bool) -> Optional[Path]:
    if not enabled:
        return None

    existing = find_existing_voiceover(item["folder"])
    if existing:
        return existing

    tts_text = make_tts_text(item.get("caption", ""))
    if not tts_text:
        return None

    wav_path = temp_dir / f"{slugify(item['name'])}_voiceover.wav"
    return generate_voiceover_windows(tts_text, wav_path, temp_dir)


def find_background_music(design_dir: Path) -> Optional[Path]:
    if not design_dir.exists():
        return None

    candidates: List[Tuple[int, str, Path]] = []
    for path in design_dir.iterdir():
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        name = path.name.lower()
        score = 100
        if "continousmusic" in name or "continuousmusic" in name:
            score -= 50
        if "music" in name:
            score -= 20
        if "bgm" in name:
            score -= 10
        candidates.append((score, name, path))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1]))
    return candidates[0][2]


def estimate_text_width(text: str, font_size: int) -> float:
    width = 0.0
    for ch in text:
        if ch == " ":
            width += font_size * 0.34
        elif ch in ".,;:!/|’":
            width += font_size * 0.28
        elif ch in "MW@#%&":
            width += font_size * 0.86
        elif ch.isdigit():
            width += font_size * 0.58
        elif ch.isupper():
            width += font_size * 0.64
        else:
            width += font_size * 0.55
    return width


def wrap_text_by_width(text: str, font_size: int, max_width: int) -> List[str]:
    words = normalize_spaces(text).split()
    if not words:
        return []

    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if estimate_text_width(candidate, font_size) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def choose_balanced_two_line_split(words: List[str], font_size: int, max_width: int) -> List[str]:
    if len(words) <= 1:
        return [" ".join(words)]

    best_lines = [" ".join(words)]
    best_score = float("inf")
    for i in range(1, len(words)):
        a = " ".join(words[:i])
        b = " ".join(words[i:])
        width_a = estimate_text_width(a, font_size)
        width_b = estimate_text_width(b, font_size)
        if width_a > max_width or width_b > max_width:
            continue
        score = abs(width_a - width_b)
        if score < best_score:
            best_score = score
            best_lines = [a, b]
    return best_lines


def fit_headline_layout(headline: str) -> Tuple[List[str], int, int]:
    headline = normalize_spaces(headline).upper()
    if not headline:
        return ["BREAKING NEWS"], HEADLINE_BASE_SIZE, HEADLINE_BASE_LINE_HEIGHT

    words = headline.split()
    prefer_two_lines = len(words) >= 7 or len(headline) >= 58

    # For short headlines, allow a single larger line.
    if not prefer_two_lines:
        for font_size in range(34, HEADLINE_MIN_SIZE - 1, -1):
            if estimate_text_width(headline, font_size) <= HEADLINE_AREA_W:
                line_height = max(24, int(round(HEADLINE_BASE_LINE_HEIGHT * (font_size / float(HEADLINE_BASE_SIZE)))))
                return [headline], font_size, line_height

    # Main path: use 1–2 lines, preferring a balanced 2-line block.
    for font_size in range(HEADLINE_BASE_SIZE, HEADLINE_MIN_SIZE - 1, -1):
        greedy_lines = wrap_text_by_width(headline, font_size, HEADLINE_AREA_W)
        if len(greedy_lines) == 1 and not prefer_two_lines:
            line_height = max(24, int(round(HEADLINE_BASE_LINE_HEIGHT * (font_size / float(HEADLINE_BASE_SIZE)))))
            return greedy_lines, font_size, line_height
        if len(greedy_lines) <= 2:
            if len(greedy_lines) == 2:
                lines = choose_balanced_two_line_split(words, font_size, HEADLINE_AREA_W)
            else:
                lines = greedy_lines
            if len(lines) <= 2 and all(estimate_text_width(line, font_size) <= HEADLINE_AREA_W for line in lines):
                line_height = max(24, int(round(HEADLINE_BASE_LINE_HEIGHT * (font_size / float(HEADLINE_BASE_SIZE)))))
                return lines, font_size, line_height

    # Fallback: balanced 2 lines at minimum size, never ellipsized.
    lines = choose_balanced_two_line_split(words, HEADLINE_MIN_SIZE, HEADLINE_AREA_W)
    if len(lines) == 1:
        lines = wrap_text_by_width(headline, HEADLINE_MIN_SIZE, HEADLINE_AREA_W)
    return lines[:2], HEADLINE_MIN_SIZE, 24


def render_intro_card(out_path: Path, page_name: str, date_label: str) -> float:
    font_path = ffmpeg_fontfile(ensure_exists(INTRO_FONT_FILE, "Intro font"))
    title = escape_drawtext(page_name.upper())
    date_text = escape_drawtext(date_label.upper())
    filter_complex = (
        f"[0:v]drawtext=text='{title}':fontfile='{font_path}':fontsize=42:fontcolor=white:x=(w-tw)/2:y=210,"
        f"drawtext=text='{date_text}':fontfile='{font_path}':fontsize=22:fontcolor=0xD7D7D7:x=(w-tw)/2:y=270,"
        f"fade=t=in:st=0:d=0.25,fade=t=out:st={INTRO_DURATION - 0.3:.3f}:d=0.3[v];"
        f"[1:a]atrim=0:{INTRO_DURATION:.3f}[a]"
    )

    run_cmd(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=0x050505:size={WIDTH}x{HEIGHT}:rate={FPS}:duration={INTRO_DURATION:.3f}",
            "-f", "lavfi", "-t", f"{INTRO_DURATION:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            "-t", f"{INTRO_DURATION:.3f}",
            "-r", str(FPS),
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            str(out_path),
        ],
        quiet=False,
    )
    return INTRO_DURATION


def render_item_clip(
    item: Dict,
    out_path: Path,
    design_overlay: Path,
    background_music: Optional[Path],
    fallback_date_label: str,
    temp_dir: Path,
    story_duration: float,
    *,
    with_voiceover: bool,
) -> float:
    media_path, media_type = choose_media(item)
    voiceover_path = get_voiceover_path(item, temp_dir, enabled=with_voiceover)

    if media_type == "video":
        try:
            media_duration = ffprobe_duration(media_path)
        except Exception:
            media_duration = story_duration
        source_duration = min(media_duration, story_duration)
    else:
        source_duration = story_duration

    voice_duration = ffprobe_duration(voiceover_path) if voiceover_path is not None else 0.0
    actual_duration = max(story_duration, voice_duration + VOICEOVER_LEADOUT)
    pad_duration = max(0.0, actual_duration - source_duration)

    headline = extract_headline(item.get("caption", ""))
    headline_lines, headline_font_size, headline_line_height = fit_headline_layout(headline)
    date_text = build_story_date(item, fallback_date_label)

    if media_type == "image":
        media_input = ["-loop", "1", "-t", f"{actual_duration:.3f}", "-i", str(media_path)]
    else:
        media_input = ["-i", str(media_path)]

    cmd: List[str] = ["ffmpeg", "-y", *media_input]
    input_index = 1

    overlay_index = input_index
    cmd.extend(["-loop", "1", "-t", f"{actual_duration:.3f}", "-i", str(design_overlay)])
    input_index += 1

    music_index: Optional[int] = None
    if background_music is not None:
        music_index = input_index
        cmd.extend(["-stream_loop", "-1", "-i", str(background_music)])
        input_index += 1

    voice_index: Optional[int] = None
    if voiceover_path is not None:
        voice_index = input_index
        cmd.extend(["-i", str(voiceover_path)])
        input_index += 1

    silent_index: Optional[int] = None
    if background_music is None and voiceover_path is None:
        silent_index = input_index
        cmd.extend(["-f", "lavfi", "-t", f"{actual_duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo"])
        input_index += 1

    source_chain = f"[0:v]fps={FPS},trim=duration={source_duration:.3f},setpts=PTS-STARTPTS"
    if pad_duration > 0:
        source_chain += f",tpad=stop_mode=clone:stop_duration={pad_duration:.3f}"
    source_chain += ",split=2[src_bg][src_fg]"

    background_chain = (
        f"[src_bg]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},setsar=1,boxblur=24:2,eq=brightness=-0.18:saturation=0.82[bg]"
    )
    foreground_chain = (
        f"[src_fg]scale={MEDIA_W}:{MEDIA_H}:force_original_aspect_ratio=decrease,"
        f"setsar=1,format=rgba,pad={MEDIA_W}:{MEDIA_H}:(ow-iw)/2:(oh-ih)/2:color=black@0[fg]"
    )
    # No dark/gray square behind the media. The clear video/image is placed directly on the blurred background.
    compose_chain = f"[bg][fg]overlay={MEDIA_X}:{MEDIA_Y}[composed]"
    overlay_chain = f"[{overlay_index}:v]scale={WIDTH}:{HEIGHT},format=rgba[design];[composed][design]overlay=0:0[ovr]"

    headline_font = ffmpeg_fontfile(ensure_exists(HEADLINE_FONT_FILE, "Headline font"))
    date_font = ffmpeg_fontfile(ensure_exists(DATE_FONT_FILE, "Date font"))

    draw_filters: List[str] = [
        f"drawbox=x={BOTTOM_COVER_X}:y={BOTTOM_COVER_Y}:w={BOTTOM_COVER_W}:h={BOTTOM_COVER_H}:color={BOTTOM_COVER_COLOR}:t=fill",
        f"drawtext=text='{escape_drawtext(date_text)}':fontfile='{date_font}':fontsize={DATE_FONT_SIZE}:fontcolor=white:borderw=1.0:bordercolor=0x000000@0.35:x={DATE_AREA_X}+({DATE_AREA_W}-tw)/2:y={DATE_AREA_Y}+({DATE_AREA_H}-th)/2",
    ]

    total_text_height = len(headline_lines) * headline_line_height
    headline_start_y = HEADLINE_AREA_Y + max(0, int((HEADLINE_AREA_H - total_text_height) / 2)) + 4
    for line_index, line in enumerate(headline_lines):
        draw_filters.append(
            f"drawtext=text='{escape_drawtext(line)}':fontfile='{headline_font}':fontsize={headline_font_size}:"
            f"fontcolor=white:borderw=1.3:bordercolor=0x000000@0.40:"
            f"x={HEADLINE_AREA_X}+({HEADLINE_AREA_W}-tw)/2:y={headline_start_y + line_index * headline_line_height}"
        )

    draw_chain = f"[ovr]{','.join(draw_filters)},fade=t=in:st=0:d=0.25[v]"

    audio_parts: List[str] = []
    if music_index is not None:
        audio_parts.append(
            f"[{music_index}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{actual_duration:.3f},volume=0.22,afade=t=in:st=0:d=0.12,"
            f"afade=t=out:st={max(0.0, actual_duration - 0.15):.3f}:d=0.15[bgm]"
        )
    if voice_index is not None:
        audio_parts.append(
            f"[{voice_index}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"aresample=async=1:first_pts=0,apad,atrim=0:{actual_duration:.3f},"
            f"afade=t=in:st=0:d=0.08,afade=t=out:st={max(0.0, actual_duration - 0.12):.3f}:d=0.12[vo]"
        )

    if music_index is not None and voice_index is not None:
        audio_parts.append("[bgm][vo]amix=inputs=2:duration=longest:dropout_transition=0[a]")
    elif music_index is not None:
        audio_parts.append("[bgm]anull[a]")
    elif voice_index is not None:
        audio_parts.append("[vo]anull[a]")
    else:
        audio_parts.append(f"[{silent_index}:a]atrim=0:{actual_duration:.3f}[a]")

    filter_complex = ";".join([source_chain, background_chain, foreground_chain, compose_chain, overlay_chain, draw_chain] + audio_parts)

    cmd.extend(
        [
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            "-t", f"{actual_duration:.3f}",
            "-r", str(FPS),
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            str(out_path),
        ]
    )

    run_cmd(cmd, quiet=False)
    return actual_duration


def concat_clips(clips: Sequence[Path], output_path: Path, work_dir: Path) -> None:
    list_path = work_dir / "concat_list.txt"
    list_path.write_text("\n".join(f"file '{concat_quote(path)}'" for path in clips) + "\n", encoding="utf-8")
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", "-movflags", "+faststart", str(output_path)], quiet=False)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render the Philippines Watch recap video.")
    src = parser.add_mutually_exclusive_group(required=False)
    src.add_argument("--folder", help="Specific dated output folder containing the news item subfolders")
    src.add_argument("--summary", help="Path to a specific run_summary.json")

    parser.add_argument("--output-files-root", default=str(OUTPUT_FILES_DIR), help="Root Output files folder used when --folder/--summary is omitted")
    parser.add_argument("--output", default=None, help="Output MP4 path")
    parser.add_argument("--resolution", choices=["landscape", "vertical"], default="landscape", help="Accepted for compatibility. This renderer outputs 1024x576 landscape.")
    parser.add_argument("--duration", "--delay", "--story-duration", dest="story_duration", type=float, default=DEFAULT_STORY_DURATION, help="Seconds per news item. Default: 15")
    parser.add_argument("--limit", type=int, default=0, help="Render only the first N stories")
    parser.add_argument("--only-kind", choices=["post", "reel"], default=None, help="Render only posts or only reels")
    parser.add_argument("--with-voiceover", action="store_true", help="Generate/reuse voiceover. Default is off")
    parser.add_argument("--no-music", action="store_true", help="Disable background music from the Design folder")
    parser.add_argument("--intro", action="store_true", help="Add a short intro card before the first story")
    parser.add_argument("--no-intro", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def resolve_folder(args: argparse.Namespace) -> Path:
    if args.summary:
        summary_path = Path(args.summary).expanduser().resolve()
        if not summary_path.exists():
            raise FileNotFoundError(f"Summary file not found: {summary_path}")
        return summary_path.parent
    if args.folder:
        folder = Path(args.folder).expanduser().resolve()
        if not folder.exists():
            raise FileNotFoundError(f"Folder not found: {folder}")
        return folder
    return find_latest_output_folder(Path(args.output_files_root).expanduser().resolve())


def main() -> int:
    args = parse_args()

    ensure_exists(DESIGN_DIR, "Design folder")
    ensure_exists(FONT_DIR, "Font folder")
    design_overlay = ensure_exists(INFOG_PATH, "Infog background")
    ensure_exists(DATE_FONT_FILE, "Date font")
    ensure_exists(HEADLINE_FONT_FILE, "Headline font")
    ensure_exists(INTRO_FONT_FILE, "Intro font")

    background_music = None if args.no_music else find_background_music(DESIGN_DIR)

    folder = resolve_folder(args)
    items, page_name, date_label = find_items(folder)
    items = remove_reel_thumbnail_duplicates(items)

    if args.only_kind:
        items = [item for item in items if item.get("kind") == args.only_kind]
    if args.limit and args.limit > 0:
        items = items[: args.limit]

    if not items:
        print(f"[fatal] No items found in {folder}")
        return 1

    output_path = Path(args.output).expanduser().resolve() if args.output else folder / f"news_recap_landscape_{date_label}.mp4"

    print("\n" + "=" * 72)
    print("  Philippines Watch — Recap Renderer")
    print(f"  Source folder : {folder}")
    print(f"  Stories       : {len(items)}")
    print(f"  Per story     : {args.story_duration:.1f}s")
    print(f"  Voiceover     : {'ON' if args.with_voiceover else 'OFF'}")
    print(f"  Music         : {background_music if background_music else 'OFF'}")
    print(f"  Resolution    : {WIDTH}x{HEIGHT}")
    print(f"  Output        : {output_path}")
    print(f"  Infog overlay : {design_overlay}")
    print("=" * 72 + "\n")

    errors: List[str] = []
    rendered_clips: List[Path] = []

    with tempfile.TemporaryDirectory(prefix="pw_news_render_") as tmp_dir_name:
        tmp_dir = Path(tmp_dir_name)
        clip_index = 0

        if args.intro and not args.no_intro:
            intro_path = tmp_dir / "clip_000_intro.mp4"
            print("[intro] Rendering intro card...")
            try:
                render_intro_card(intro_path, page_name=page_name, date_label=date_label)
                rendered_clips.append(intro_path)
                clip_index += 1
                print(f"  -> {INTRO_DURATION:.1f}s\n")
            except Exception as exc:
                print(f"  [warn] Intro card failed: {exc}\n")

        total = len(items)
        for idx, item in enumerate(items, start=1):
            clip_path = tmp_dir / f"clip_{clip_index:03d}_{idx:02d}.mp4"
            label = item["name"][:90]
            print(f"[{idx}/{total}] {label}")
            try:
                duration = render_item_clip(
                    item=item,
                    out_path=clip_path,
                    design_overlay=design_overlay,
                    background_music=background_music,
                    fallback_date_label=date_label,
                    temp_dir=tmp_dir,
                    story_duration=args.story_duration,
                    with_voiceover=args.with_voiceover,
                )
                rendered_clips.append(clip_path)
                clip_index += 1
                print(f"  -> {duration:.1f}s\n")
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                print(f"  [error] {exc}\n")

        if not rendered_clips:
            print("[fatal] All story clips failed")
            return 1

        print(f"[compile] Assembling {len(rendered_clips)} clips...")
        try:
            concat_clips(rendered_clips, output_path, tmp_dir)
        except Exception as exc:
            print(f"[fatal] Compilation failed: {exc}")
            return 1

    print("\n" + "=" * 72)
    print(f"  Output : {output_path}")
    if errors:
        print(f"\n  Skipped ({len(errors)} errors):")
        for err in errors:
            print(f"    - {err}")
    print("=" * 72 + "\n")
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
