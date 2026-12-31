"""Makes a reel: when everything happens, what it sounds like, and the video itself.

The page reel.html draws the picture for any moment. The editor plays it as a preview, and here a browser without a
window draws it frame by frame, so the video looks like the preview.
"""

import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import imageio_ffmpeg
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Page, sync_playwright

from yukburger.project import Look, Project, Review

LEAD = 0.9  # seconds from the start of a review until the first word, while its card appears
GAP = 0.45  # between two speakers
TAIL = 1.3  # after the last word
SHORTEST = 3.5  # Instagram wants at least 3 seconds
FPS = 30
LOUDNESS = -16.0  # LUFS, about what phones play without being turned up
MUSIC = {"quiet": -26.0, "normal": -20.0, "loud": -14.0}  # dB below the voices
FADE = 1.5  # seconds at the end of the music
RENDERER = 2  # raise this when videos come out differently, to mark the old ones as outdated


class ReelError(Exception):
    pass


def ffmpeg(*args: str) -> str:
    """Run ffmpeg and return what it reports."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", *args]
    done = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise ReelError(f"ffmpeg failed: {done.stderr.strip().splitlines()[-1]}")
    return done.stderr


@cache
def measure(file: Path) -> tuple[float, float]:
    """The length of a recording in seconds, and what it takes in dB to make it as loud as the others."""
    report = ffmpeg("-i", str(file), "-vn", "-af", "ebur128", "-f", "null", "-")
    hours, minutes, seconds = re.findall(r"time=(\d+):(\d+):([\d.]+)", report)[-1]
    loudness = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", report)[-1])
    # ffmpeg reports -70 for silence, which no gain would help.
    gain = LOUDNESS - loudness if loudness > -60 else 0.0
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds), round(gain, 1)


def timeline(project: Project, look: Look, folder: Path, reviews: list[Review]) -> dict[str, Any]:
    """Everything that is seen and heard in a reel, with its times in seconds."""
    scenes = []
    clock = 0.0
    for review in reviews:
        at = clock + LEAD
        lines = []
        for owner, speaker, line in project.lines():
            if owner.id != review.id:
                continue
            take = line.chosen
            if take is None:
                raise ValueError("Some lines have no recording yet. Record them first.")
            seconds, gain = measure(folder / take.file)
            lines.append(
                {
                    "speaker": speaker,
                    "file": take.file,
                    "gain": gain,
                    "start": round(at, 3),
                    "end": round(at + seconds, 3),
                    "words": [
                        {"text": word.text, "start": round(at + word.start, 3), "end": round(at + word.end, 3)}
                        for word in take.spoken
                    ],
                    "subtitle": line.subtitle,
                }
            )
            at += seconds + GAP
        end = round(max(clock + SHORTEST, at - GAP + TAIL), 3)
        reply = review.reply.text if review.reply and review.reply.include else None
        scenes.append(
            {
                "start": round(clock, 3),
                "end": end,
                "screenshot": review.screenshot,
                "author": review.author if look.names else None,
                "place": review.place if look.names else None,
                "stars": review.stars,
                "age": review.age,
                "text": review.text,
                "language": review.language,
                "reply": reply,
                "reply_language": review.reply.language if reply else None,
                "lines": lines,
            }
        )
        clock = end
    # Switches that came later are left out while they are off, so that earlier videos still count as current.
    unused = {"combined"} if look.as_read else {"combined", "as_read"}
    reel = {"seconds": clock, "look": look.model_dump(exclude=unused), "scenes": scenes}
    if project.music:
        _, gain = measure(folder / project.music.file)
        reel["music"] = {"file": project.music.file, "gain": round(gain + MUSIC[project.music.level], 1)}
    return reel


def fingerprint(reel: dict[str, Any]) -> str:
    """Changes whenever the finished video would."""
    return hashlib.sha256(json.dumps([RENDERER, reel], sort_keys=True).encode()).hexdigest()[:16]


def mix(reel: dict[str, Any], folder: Path, target: Path) -> None:
    """Put the recordings in their places, equally loud, with the music under them, in one WAV file."""
    lines = [line for scene in reel["scenes"] for line in scene["lines"]]
    # Silence of the whole length comes first, so that the sound is as long as the picture.
    inputs = ["-f", "lavfi", "-t", str(reel["seconds"]), "-i", "anullsrc=r=48000:cl=mono"]
    filters = []
    for number, line in enumerate(lines, 1):
        inputs += ["-i", str(folder / line["file"])]
        delay = round(line["start"] * 1000)
        filters.append(f"[{number}:a]aresample=48000,volume={line['gain']}dB,adelay={delay}:all=1[a{number}]")
    if music := reel.get("music"):
        inputs += ["-stream_loop", "-1", "-i", str(folder / music["file"])]
        end = f"atrim=end={reel['seconds']},afade=t=out:st={reel['seconds'] - FADE}:d={FADE}"
        filters.append(f"[{len(lines) + 1}:a]aresample=48000,volume={music['gain']}dB,{end}[a{len(lines) + 1}]")
    every = "[0:a]" + "".join(f"[a{number}]" for number in range(1, len(filters) + 1))
    filters.append(
        f"{every}amix=inputs={len(filters) + 1}:duration=first:normalize=0,alimiter=limit=0.84:level=0[mixed]"
    )
    ffmpeg("-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[mixed]", "-c:a", "pcm_s16le", str(target))


def _open(page: Page, url: str, width: int, height: int) -> None:
    page.set_viewport_size({"width": width, "height": height})
    page.goto(url)
    page.wait_for_function("window.ready === true || window.failed", timeout=20_000)
    if problem := page.evaluate("window.failed"):
        raise ReelError(f"The reel couldn't be drawn: {problem}")


def render(
    url: str,
    cookies: dict[str, str],
    reel: dict[str, Any],
    sound: Path,
    video: Path,
    cover: Path,
    pictures: list[Path],
    progress: Callable[[float], None],
) -> None:
    """Draw the video, its cover, and one picture for each review. The url is where reel.html shows this reel."""
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.context.add_cookies(
                    [{"name": name, "value": value, "url": url} for name, value in cookies.items()]
                )
                for number, picture in enumerate(pictures):
                    _open(page, f"{url}&format=post&scene={number}", 1080, 1350)
                    page.screenshot(path=picture, type="jpeg", quality=93)
                _open(page, f"{url}&format=cover", 1080, 1920)
                page.screenshot(path=cover, type="jpeg", quality=93)
                _open(page, f"{url}&format=reel", 1080, 1920)
                _film(page, reel["seconds"], sound, video, progress)
            finally:
                browser.close()
    except BrowserError as error:
        hint = " Run: uv run playwright install chromium-headless-shell" if "install" in error.message else ""
        raise ReelError(f"The browser that draws the video failed: {error.message.splitlines()[0]}.{hint}") from error


def _film(page: Page, seconds: float, sound: Path, video: Path, progress: Callable[[float], None]) -> None:
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-", "-i", str(sound),
        "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        # What Instagram asks for: closed groups of pictures, no edit lists, and the index at the front.
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-g", "60", "-flags", "+cgop", "-bf", "0",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-use_editlist", "0", "-movflags", "+faststart",
        str(video),
    ]  # fmt: skip
    frames = round(seconds * FPS)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as encoder:
        assert encoder.stdin and encoder.stderr
        try:
            before, picture = None, b""
            for frame in range(frames):
                # seek() returns the same answer when nothing has moved, and then the last picture is used again.
                state = page.evaluate("time => window.seek(time)", frame / FPS)
                if state != before:
                    before, picture = state, page.screenshot(type="jpeg", quality=95)
                encoder.stdin.write(picture)
                progress((frame + 1) / frames)
            encoder.stdin.close()
        except BrokenPipeError:
            pass  # ffmpeg gave up, and says why below
        except BaseException:
            encoder.kill()
            raise
        problem = encoder.stderr.read().decode(errors="replace").strip()
        if encoder.wait():
            raise ReelError(f"The video couldn't be made: {problem or 'ffmpeg failed'}")


def alt_text(review: Review, names: bool) -> str:
    """A description of the picture for people who can't see it."""
    stars = f" with {review.stars} of 5 stars" if review.stars is not None else ""
    place = f" of {review.place}" if review.place and names else ""
    text = f"Google Maps review{place}{stars}: “{review.text}”"
    if review.reply and review.reply.include:
        text += f" The owner replies: “{review.reply.text}”"
    return text
