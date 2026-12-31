import argparse
import os
import sys
from pathlib import Path

import uvicorn

from yukburger.openrouter import OpenRouter, OpenRouterError
from yukburger.script import VOICES
from yukburger.server import create_app
from yukburger.studio import READER, VOICE_MODEL, Studio


def speak(studio: Studio, id: str, only: int | None, voice: str | None) -> None:
    """Record the lines that have no recording yet, or another take of one."""
    lines = list(studio.load(id).lines())
    if only is None:
        chosen = [(review, speaker) for review, speaker, line in lines if not line.recorded]
        if not chosen:
            print("Every line is recorded. For another take, use --line." if lines else "There is no script yet.")
    elif 1 <= only <= len(lines):
        review, speaker, _ = lines[only - 1]
        chosen = [(review, speaker)]
        if voice:
            with studio.edit(id) as project:
                studio.line(project, review.id, speaker).voice = voice
    else:
        raise ValueError(f"There is no line {only}: the script has {len(lines)}.")
    for review, speaker in chosen:
        print(studio.record(id, review.id, speaker))


def main() -> None:
    parser = argparse.ArgumentParser(prog="yukburger", description="Reads funny Google Maps reviews aloud.")
    parser.add_argument("--projects", type=Path, default=Path("projects"), help="folder of projects (%(default)s)")
    parser.add_argument("--reader", default=READER, help="OpenRouter model that reads and directs (%(default)s)")
    parser.add_argument("--voice-model", default=VOICE_MODEL, help="OpenRouter speech model (%(default)s)")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="open the editor in the browser")
    serve.add_argument("--port", type=int, default=8017)

    record = commands.add_parser("speak", help="record the lines that have no recording yet")
    record.add_argument("project", help="name of its folder")
    record.add_argument("--line", type=int, help="record another take of only this line")
    record.add_argument("--voice", choices=VOICES, help="change the voice of that line")

    args = parser.parse_args()
    if args.command == "speak" and args.voice and args.line is None:
        parser.error("--voice needs --line")
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        sys.exit("Set OPENROUTER_API_KEY, for example in .env, and run: uv run --env-file .env yukburger …")
    studio = Studio(args.projects, OpenRouter(key), args.reader, args.voice_model)
    if args.command == "serve":
        password = os.environ.get("YUKBURGER_PASSWORD")
        if not password:
            print("It opens without a password. To ask for one, set YUKBURGER_PASSWORD, for example in .env.")
        address = os.environ.get("YUKBURGER_ADDRESS")
        try:
            app = create_app(studio, password, address)
        except ValueError as error:
            sys.exit(f"YUKBURGER_ADDRESS: {error}")
        print(f"yukburger is at {address or f'http://localhost:{args.port}'}")
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
        return
    try:
        speak(studio, args.project, args.line, args.voice)
    except (OpenRouterError, LookupError, ValueError, OSError) as error:
        sys.exit(str(error))
