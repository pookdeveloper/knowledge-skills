import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "video-knowledge" / "scripts"
VIDEO = SCRIPTS / "video.py"
sys.path.insert(0, str(SCRIPTS))


def make_video(path, audio):
    """Three 2-second solid colour scenes; audio is a sine tone or silence.

    Colours differ in luminance (the scene filter scores luma), so each cut is a clear scene change.
    """
    source = "sine=frequency=440:duration=6" if audio == "tone" else "anullsrc=r=44100:cl=mono"
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2",
        "-f", "lavfi", "-i", "color=c=white:s=320x240:d=2",
        "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=2",
        "-f", "lavfi", "-t", "6", "-i", source,
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map", "[v]", "-map", "3:a", "-shortest", str(path),
    ], check=True)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class VideoKnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = dict(os.environ, X_KB_DIR=str(self.dir / "kb"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_vtt_to_text_drops_timing_tags_and_rolling_duplicates(self):
        import video

        vtt = (
            "WEBVTT\nKind: captions\n\n"
            "00:00:00.000 --> 00:00:02.000\nhola <00:00:01.000><c>a todos</c>\n\n"
            "00:00:02.000 --> 00:00:04.000\nhola a todos\nhoy vemos el RSI\n\n"
            "00:00:04.000 --> 00:00:06.000\nhoy vemos el RSI\n"
        )
        self.assertEqual(video.vtt_to_text(vtt), "hola a todos\nhoy vemos el RSI")

    def test_extract_frames_keeps_one_frame_per_scene_and_builds_contact_sheet(self):
        import video

        clip = self.dir / "clip.mp4"
        make_video(clip, "tone")
        frames = video.extract_frames(clip, self.dir / "out", max_frames=20)

        self.assertEqual(len(frames), 3)
        self.assertTrue((self.dir / "out" / "contact_sheet.jpg").is_file())

    def test_is_silent_tells_silence_from_sound(self):
        import video

        silent, tone = self.dir / "silent.mp4", self.dir / "tone.mp4"
        make_video(silent, "silence")
        make_video(tone, "tone")

        self.assertTrue(video.is_silent(silent))
        self.assertFalse(video.is_silent(tone))

    def test_caption_langs_selects_original_tracks_not_auto_translations(self):
        import re
        import video

        pattern = video.caption_langs("en", None)
        for track in ("en", "en-US", "en-orig", "es", "es-ES"):
            self.assertTrue(re.fullmatch(pattern, track), track)
        for track in ("es-en", "en-de", "de", "fr"):
            self.assertFalse(re.fullmatch(pattern, track), track)
        self.assertTrue(re.fullmatch(video.caption_langs(None, "de"), "de"))

    def test_is_hallucination_flags_whisper_filler_only(self):
        import video

        self.assertTrue(video.is_hallucination("Thank you."))
        self.assertTrue(video.is_hallucination("  Gracias.  "))
        self.assertFalse(video.is_hallucination("Hoy vemos como operar el RSI en 1h"))

    def test_fetch_local_silent_video_stores_frames_and_kb_record(self):
        clip = self.dir / "setup.mp4"
        make_video(clip, "silence")

        result = subprocess.run(
            [sys.executable, str(VIDEO), "fetch", str(clip)], env=self.env, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        record = json.loads((self.dir / "kb" / "posts.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(record["sources"], ["video"])
        self.assertEqual(record["transcript_source"], "silent")
        self.assertEqual(record["frames"], 3)
        media = Path(record["media_dir"])
        self.assertTrue((media / "contact_sheet.jpg").is_file())
        self.assertEqual(len(list((media / "frames").glob("*.jpg"))), 3)
        self.assertIn("frames: 3", result.stdout)


if __name__ == "__main__":
    unittest.main()
