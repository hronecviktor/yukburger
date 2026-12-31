# yukburger

Turns screenshots of funny Google Maps reviews into narrated Instagram posts and reels.

**Early days:** for now you can go from screenshots to finished recordings. The post and the reel come next.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and an [OpenRouter](https://openrouter.ai) key. Put the key in `.env` in a clone of this repo:

```sh
OPENROUTER_API_KEY=...
```

Then start the editor and open http://localhost:8017:

```sh
uv run --env-file .env yukburger serve
```

1. **Screenshots:** add one or more. Black borders are trimmed.
2. **Reviews:** every review that was found, with its stars, language and sentiment, and the owner's reply if there is one. Fix them, reorder them or leave some out.
3. **Script:** who says what, in which voice, with audio tags such as `[sighs]` or `[icy]`. The model may only add tags, stress and punctuation: if it changes a word of the review, the line stays without tags. You can change anything yourself. A narrator who introduces each review is optional.
4. **Voice:** record every line that is new or changed, listen to them one by one or in a row, and record more takes until one is right. All takes are kept until you delete them.

Reviews are read in the language of the screenshot. Nothing is translated.

Recording also works on the command line, with the name of the project's folder in `projects/`:

```sh
uv run --env-file .env yukburger speak soup
uv run --env-file .env yukburger speak soup --line 2 --voice bill   # another take of one line
```

## Good to know

- Screenshots and tags go through `anthropic/claude-sonnet-5.6`, and voices through `elevenlabs/eleven-v4`. Change them with `--reader` and `--voice-model`, before the command. The screenshots and the text of the reviews are sent to OpenRouter and the model's provider.
- Only the buttons that read, write, record or try other tags cost money. Nothing paid runs by itself.
- The editor has no login, so it only answers on your own computer.
- `projects/`, `screenshots/` and `.env` are ignored by git, because reviews carry real people's names.

## Development

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
```
