import argparse
import os
import sys
from pathlib import Path

from yukburger.openrouter import OpenRouter, OpenRouterError
from yukburger.project import Line, Project, Take
from yukburger.reading import read_reviews
from yukburger.script import VOICES, cast, direct

READER = "anthropic/claude-sonnet-5.6"
VOICE_MODEL = "elevenlabs/eleven-v4"


def write_script(api: OpenRouter, folder: Path, images: list[Path], model: str) -> None:
    if (folder / "project.json").exists():
        raise ValueError(f"{folder} already has a script. Pick another folder, or delete it to start over.")
    reviews = [review for image in images for review in read_reviews(api, model, image)]
    if not reviews:
        raise ValueError("No reviews found in the screenshots.")
    lines = cast(reviews)
    # Saved before the tags are added, so that an error there doesn't lose the reviews.
    project = Project(reviews=reviews, lines=lines)
    project.save(folder)
    plain = direct(api, model, reviews, lines) if lines else []
    project.save(folder)

    for number, review in enumerate(reviews, 1):
        stars = f"{review.stars}★" if review.stars is not None else "no stars"
        author = review.author or "no name"
        place = f" about {review.place}" if review.place else ""
        print(f"Review {number}: {author}{place}, {stars}, {review.language}, {review.sentiment}")
        if review.cut_off or (review.reply and review.reply.cut_off):
            print("  ! The text is cut off in the screenshot.")
        if review.translated_from:
            print(f"  ! Google translated this from {review.translated_from}. For the original, use a new screenshot.")
    for number, line in enumerate(lines, 1):
        print(f"\nLine {number} ({line.speaker}, {line.voice}):\n  {line.speech}")
        if number - 1 in plain:
            print("  ! No tags: the model kept changing the words.")
    print(f"\nEdit {folder / 'project.json'} if you like, then run: yukburger speak {folder}")


def record(api: OpenRouter, folder: Path, project: Project, number: int, model: str) -> Path:
    line: Line = project.lines[number]
    audio, words = api.speak(model, line.voice, line.language, line.speech)
    name = f"{number + 1:02}-{line.speaker}-{line.voice}-take{len(line.takes) + 1}.mp3"
    (folder / name).write_bytes(audio)
    line.takes.append(Take(file=name, voice=line.voice, speech=line.speech, words=words))
    # Saved after every line: each one costs money.
    project.save(folder)
    return folder / name


def speak(api: OpenRouter, folder: Path, only: int | None, voice: str | None, model: str) -> None:
    project = Project.load(folder)
    if only is not None:
        if not 1 <= only <= len(project.lines):
            raise ValueError(f"There is no line {only}: the script has {len(project.lines)}.")
        if voice:
            project.lines[only - 1].voice = voice
        numbers = [only - 1]
    else:
        numbers = [number for number, line in enumerate(project.lines) if not line.recorded]
        if not numbers:
            print("Every line is recorded. For another take, use --line.")
    for number in numbers:
        path = record(api, folder, project, number, model)
        print(f"{path} ({len(project.lines[number].speech)} characters)")


def main() -> None:
    parser = argparse.ArgumentParser(prog="yukburger", description="Reads funny Google Maps reviews aloud.")
    commands = parser.add_subparsers(dest="command", required=True)

    script = commands.add_parser("script", help="read screenshots and write the script")
    script.add_argument("folder", type=Path, help="new folder for the project, such as projects/soup")
    script.add_argument("images", type=Path, nargs="+", help="screenshots, in the order they should be read")
    script.add_argument("--model", default=READER, help="OpenRouter model that reads and directs (%(default)s)")

    voice = commands.add_parser("speak", help="record the lines that have no recording yet")
    voice.add_argument("folder", type=Path)
    voice.add_argument("--line", type=int, help="record another take of only this line")
    voice.add_argument("--voice", choices=VOICES, help="change the voice of that line")
    voice.add_argument("--model", default=VOICE_MODEL, help="OpenRouter speech model (%(default)s)")

    args = parser.parse_args()
    if args.command == "speak" and args.voice and args.line is None:
        parser.error("--voice needs --line")
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        sys.exit("Set OPENROUTER_API_KEY, for example in .env, and run: uv run --env-file .env yukburger …")
    api = OpenRouter(key)
    try:
        if args.command == "script":
            write_script(api, args.folder, args.images, args.model)
        else:
            speak(api, args.folder, args.line, args.voice, args.model)
    except (OpenRouterError, ValueError, OSError) as error:
        sys.exit(str(error))
