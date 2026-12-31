# yukburger

Turns screenshots of funny Google Maps reviews into narrated Instagram posts and reels.

**Early days:** for now it reads the screenshots, writes a script and records the voices. The editor, the post and the reel come next.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and an [OpenRouter](https://openrouter.ai) key. Put the key in `.env` in a clone of this repo:

```sh
OPENROUTER_API_KEY=...
```

Read one or more screenshots and write the script:

```sh
uv run --env-file .env yukburger script projects/soup screenshot.png
```

It finds every review in the screenshot, with its language, stars and sentiment, and gives the restaurant's reply its own voice. Then it adds audio tags such as `[sighs]` or `[excited]`. It can only add tags, stress and punctuation: if the model changes a word of the review, the line is left as it was.

Edit `projects/soup/project.json` if you like, then record it:

```sh
uv run --env-file .env yukburger speak projects/soup
```

This only records lines that are new or changed. For another take, or another voice:

```sh
uv run --env-file .env yukburger speak projects/soup --line 2 --voice bill
```

## Models

Screenshots and tags go through `anthropic/claude-sonnet-5.6`, and voices through `elevenlabs/eleven-v4`. Change either with `--model`. The screenshots and the text of the reviews are sent to OpenRouter and the model's provider.

`projects/`, `screenshots/` and `.env` are ignored by git, because reviews carry real people's names.

## Development

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
```
