#!/usr/bin/env python3
"""Turn a video (YouTube, Instagram, any yt-dlp site, or a local file) into knowledge.

For each video it stores, under $X_KB_DIR/media/<id>/ (default ~/.x-knowledge):
  info.json         metadata (title, description, uploader, chapters, ...)
  transcript.txt    captions when the site has them, else local Whisper (mlx-whisper)
  frames/*.jpg      one frame per scene change, so on-screen content is kept as documentation
  contact_sheet.jpg all frames on one image, for a quick visual read

and merges one record into the shared knowledge base through x-knowledge's kb.py.

Usage:
  video.py fetch URL_OR_PATH [--cookies] [--max-frames N] [--model M] [--lang L]
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KB_SCRIPT = Path(__file__).resolve().parents[2] / "x-knowledge" / "scripts" / "kb.py"
WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
SILENCE_DB = -50.0
TRANSCRIPT_LIMIT = 20000
HALLUCINATIONS = {
    "thank you", "thanks for watching", "thank you for watching", "you", "bye",
    "gracias", "gracias por ver", "subtítulos realizados por la comunidad de amara.org",
}


def kb_dir():
    return Path(os.environ.get("X_KB_DIR", Path.home() / ".x-knowledge"))


def run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def vtt_to_text(vtt):
    """Plain text from WebVTT, without cue timings, inline tags or YouTube's rolling repeats."""
    lines = []
    for raw in vtt.splitlines():
        line = raw.strip()
        if not line or line == "WEBVTT" or "-->" in line or re.match(r"^(Kind|Language|NOTE)\b", line):
            continue
        if line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    deduped = []
    for line in lines:
        if line not in deduped[-3:]:
            deduped.append(line)
    return "\n".join(deduped)


def caption_codes(video_lang, lang):
    codes = []
    for code in (lang, video_lang, "es", "en"):
        if code:
            code = code.split("-")[0].lower()
            if code not in codes:
                codes.append(code)
    return codes


def caption_langs(video_lang, lang):
    """yt-dlp --sub-langs regex for original tracks only.

    YouTube lists auto-translations as '<target>-<source>' (es-en, en-de); requesting them
    triggers HTTP 429 and aborts the download, so only bare codes, regional variants (es-ES)
    and '-orig' tracks are selected.
    """
    return f"({'|'.join(caption_codes(video_lang, lang))})(-[A-Z][A-Za-z]*|-orig)?"


def is_hallucination(text):
    """Whisper writes filler like 'Thank you.' on audio without speech."""
    cleaned = re.sub(r"[^\w\s.'áéíóúñ]", "", text.strip().lower()).strip(" .")
    return not cleaned or cleaned in HALLUCINATIONS


def duration_of(path):
    probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    try:
        return float(probe.stdout.strip())
    except ValueError:
        return 0.0


def is_silent(path):
    """True when the file has no audio stream or its peak stays below SILENCE_DB."""
    result = run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"])
    match = re.search(r"max_volume:\s*(-?inf|-?[\d.]+) dB", result.stderr)
    if not match:
        return True
    return float(match.group(1)) <= SILENCE_DB


def extract_frames(video, out_dir, max_frames=40, scene=0.3):
    """One JPEG per scene change (plus the first frame), capped evenly, and a contact sheet."""
    frames_dir = Path(out_dir) / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    scale = "scale='min(1280,iw)':-2"
    run(["ffmpeg", "-loglevel", "error", "-i", str(video),
         "-vf", f"select='eq(n\\,0)+gt(scene\\,{scene})',{scale}", "-fps_mode", "vfr", "-q:v", "3",
         str(frames_dir / "frame_%03d.jpg")], check=True)
    frames = sorted(frames_dir.glob("*.jpg"))

    duration = duration_of(video)
    if len(frames) < 4 and duration >= 10:
        # Few cuts (talking head, screen recording): sample evenly, at most one frame per 2 s.
        for frame in frames:
            frame.unlink()
        interval = duration / max(1, min(max_frames, 12, int(duration // 2)))
        run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf", f"fps=1/{interval:.3f},{scale}",
             "-q:v", "3", str(frames_dir / "frame_%03d.jpg")], check=True)
        frames = sorted(frames_dir.glob("*.jpg"))

    if len(frames) > max_frames:
        step = len(frames) / max_frames
        keep = {frames[int(i * step)] for i in range(max_frames)}
        for frame in frames:
            if frame not in keep:
                frame.unlink()
        frames = sorted(keep)

    if frames:
        build_contact_sheet(frames, Path(out_dir) / "contact_sheet.jpg")
    return frames


def build_contact_sheet(frames, target, columns=4):
    rows = math.ceil(len(frames) / columns)
    with tempfile.TemporaryDirectory() as tmp:
        for index, frame in enumerate(frames):
            os.symlink(frame.resolve(), Path(tmp) / f"{index:04d}.jpg")
        run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "1", "-i", str(Path(tmp) / "%04d.jpg"),
             "-vf", f"scale=320:-2,tile={columns}x{rows}:padding=4", "-frames:v", "1", "-q:v", "3", str(target)],
            check=True)


def transcribe(media, out_dir, model, lang):
    """Local Whisper on the audio track. Returns (text, source)."""
    if is_silent(media):
        return "", "silent"
    if not shutil.which("mlx_whisper"):
        return "", "missing-whisper"
    audio = Path(out_dir) / "audio.wav"
    run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", str(audio)],
        check=True)
    cmd = ["mlx_whisper", str(audio), "--model", model, "--output-dir", str(out_dir),
           "--output-format", "txt", "--output-name", "whisper"]
    if lang:
        cmd += ["--language", lang]
    result = run(cmd)
    audio.unlink(missing_ok=True)
    output = Path(out_dir) / "whisper.txt"
    if result.returncode != 0 or not output.exists():
        return "", "whisper-failed"
    text = output.read_text(encoding="utf-8").strip()
    output.unlink()
    if is_hallucination(text):
        return "", "silent"
    return text, "whisper"


def ytdlp(args, url, cookies):
    cmd = ["yt-dlp", "--no-warnings", "--no-progress"]
    if cookies:
        cmd += ["--cookies-from-browser", "chrome"]
    return run(cmd + args + [url])


def fetch_remote(url, cookies, lang):
    info_result = ytdlp(["--dump-single-json", "--skip-download"], url, cookies)
    if info_result.returncode != 0:
        sys.exit(f"yt-dlp could not read {url}: {info_result.stderr.strip()[-400:]}"
                 + ("" if cookies else "\nRetry with --cookies (uses your logged-in Chrome)."))
    info = json.loads(info_result.stdout)
    media_id = f"{info.get('extractor_key', 'video').lower()}-{info['id']}"
    out_dir = kb_dir() / "media" / media_id
    out_dir.mkdir(parents=True, exist_ok=True)

    video_lang = info.get("language")
    ytdlp(["--skip-download", "--ignore-errors", "--write-subs", "--write-auto-subs",
           "--sub-langs", caption_langs(video_lang, lang), "--sub-format", "vtt",
           "-o", str(out_dir / "subs")], url, cookies)
    order = caption_codes(lang or video_lang, None)
    captions = sorted(out_dir.glob("subs*.vtt"),
                      key=lambda p: order.index(p.name.split(".")[1].split("-")[0])
                      if p.name.split(".")[1].split("-")[0] in order else len(order))
    transcript, source = "", ""
    if captions:
        transcript, source = vtt_to_text(captions[0].read_text(encoding="utf-8")), "captions"
        for caption in captions:
            caption.unlink()

    download = ytdlp(["-f", "bv*[height<=720]+ba/b[height<=720]/b", "--merge-output-format", "mp4",
                      "-o", str(out_dir / "video.%(ext)s")], url, cookies)
    videos = sorted(out_dir.glob("video.*"))
    if download.returncode != 0 or not videos:
        sys.exit(f"yt-dlp could not download {url}: {download.stderr.strip()[-400:]}")
    return info, out_dir, videos[0], transcript, source


def fetch_local(path):
    path = Path(path).resolve()
    media_id = "video-" + hashlib.sha1(str(path).encode()).hexdigest()[:10]
    out_dir = kb_dir() / "media" / media_id
    out_dir.mkdir(parents=True, exist_ok=True)
    info = {"title": path.stem, "webpage_url": path.as_uri(), "duration": duration_of(path)}
    return info, out_dir, path, "", ""


def platform_of(info, local):
    if local:
        return "video"
    key = info.get("extractor_key", "").lower()
    if "youtube" in key:
        return "youtube"
    if "instagram" in key:
        return "instagram"
    return "video"


def cmd_fetch(args):
    local = Path(args.target).exists()
    if local:
        info, out_dir, media, transcript, source = fetch_local(args.target)
    else:
        info, out_dir, media, transcript, source = fetch_remote(args.target, args.cookies, args.lang)

    if not transcript:
        transcript, source = transcribe(media, out_dir, args.model, args.lang)
    frames = extract_frames(media, out_dir, max_frames=args.max_frames)
    if not local and not args.keep_video:
        media.unlink(missing_ok=True)

    (out_dir / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    if transcript:
        (out_dir / "transcript.txt").write_text(transcript, encoding="utf-8")

    description = (info.get("description") or "").strip()
    record = {
        "url": info.get("webpage_url") or args.target,
        "user": info.get("uploader") or info.get("channel"),
        "date": info.get("upload_date"),
        "text": "\n".join(part for part in (info.get("title"), description[:2000]) if part),
        "platform": platform_of(info, local),
        "duration": info.get("duration"),
        "chapters": [c.get("title") for c in info.get("chapters") or []],
        "transcript": transcript[:TRANSCRIPT_LIMIT],
        "transcript_source": source,
        "frames": len(frames),
        "media_dir": str(out_dir),
        "links": sorted(set(re.findall(r"https?://\S+", description))),
    }
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
        json.dump([record], handle, ensure_ascii=False)
    ingest = run([sys.executable, str(KB_SCRIPT), "ingest", handle.name, "--source", record["platform"]])
    os.unlink(handle.name)
    if ingest.returncode != 0:
        sys.exit(f"kb ingest failed: {ingest.stderr.strip()}")

    print(f"url: {record['url']}")
    print(f"transcript: {source} ({len(transcript)} chars)")
    print(f"frames: {len(frames)} in {out_dir / 'frames'}")
    print(f"contact sheet: {out_dir / 'contact_sheet.jpg'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch")
    fetch.add_argument("target", help="video URL or local file")
    fetch.add_argument("--cookies", action="store_true", help="use the logged-in Chrome session (Instagram)")
    fetch.add_argument("--max-frames", type=int, default=40)
    fetch.add_argument("--model", default=WHISPER_MODEL)
    fetch.add_argument("--lang", default=None, help="spoken language hint, e.g. es or en")
    fetch.add_argument("--keep-video", action="store_true", help="keep the downloaded video file")
    fetch.set_defaults(func=cmd_fetch)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
