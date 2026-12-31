# yukburger

Turns screenshots of funny Google Maps reviews into narrated Instagram posts and reels.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and an [OpenRouter](https://openrouter.ai) key. Put the key in `.env` in a clone of this repo:

```sh
OPENROUTER_API_KEY=...
YUKBURGER_PASSWORD='...'  # optional: the editor asks for it before it shows anything
```

Install the browser that draws the videos, once. Then start the editor and open http://localhost:8017:

```sh
uv run playwright install chromium-headless-shell
uv run --env-file .env yukburger serve
```

1. **Screenshots:** add one or more. Black borders are trimmed.
2. **Reviews:** every review that was found, with its stars, language and sentiment, and the owner's reply if there is one. Fix them, reorder them or leave some out. If the language is wrong, choose the right one here, in the script or with the voices. It tells you when you already have a review in any project, and whether it has been posted.
3. **Script:** who says what, in which voice, with audio tags such as `[sighs]` or `[icy]`. The model picks a voice that fits each review, and **Pick other voices** asks it again for all that aren't posted. It may only add tags, stress and punctuation: if it changes a word of the review, the line stays without tags. You can change anything yourself. A narrator who introduces each review is optional.
4. **Voice:** record every line that is new or changed, listen to them one by one or in a row, and record more takes until one is right. All takes are kept until you delete them.
5. **Reel:** preview the reel and the post, and make the files: an MP4 for the reel, and JPEGs for its cover and the post. Each review gets its own, or all of them share one reel and a carousel. Switches for the original screenshot, names, showing the owner's reply right away, showing the text word by word as it is read, a dark card, captions and English subtitles. They apply to the whole project, unless you give a reel its own look. Quiet music from a file of yours can play under the voices. It can also write the text to post, and gives you alt text. **Download all** puts the files and texts of a reel in one ZIP file.

When a reel is on Instagram, tick **Posted** next to its files or in the list of projects. Posted projects move to the end of the list, and "Make all" leaves out posted reels.

Reviews are read in the language of the screenshot. Nothing is translated.

Recording also works on the command line, with the name of the project's folder in `projects/`:

```sh
uv run --env-file .env yukburger speak soup
uv run --env-file .env yukburger speak soup --line 2 --voice bill   # another take of one line
```

## Good to know

- Screenshots and tags go through `anthropic/claude-sonnet-5.6`, and voices through `elevenlabs/eleven-v4`. Change them with `--reader` and `--voice-model`, before the command. The screenshots and the text of the reviews are sent to OpenRouter and the model's provider.
- Only the buttons that read, write, record, translate or try other tags cost money. Making videos is free: it happens on your computer. Nothing paid runs by itself. The list of projects shows what each one has cost so far. Recordings are counted by the price per character, so the figure is wrong for a voice model that charges by the second.
- The editor only answers on your own computer, unless you [put it on a server](#on-a-server). It asks for the password once in each browser. Changing it, which takes a restart, logs every browser out.
- Everything is kept in `projects/`, one folder for each project, with the finished files in `export/`.
- Texts in scripts other than Latin, Greek and Cyrillic, and emoji, are drawn with the fonts of your computer.
- `projects/`, `screenshots/` and `.env` are ignored by git, because reviews carry real people's names.

## On a server

Linux on x86-64 or arm64 with about 2 GB of memory will do. Install the browser together with what it needs from the system:

```sh
uv run playwright install --with-deps chromium-headless-shell
```

yukburger only listens on the server itself, so put a proxy with HTTPS in front of it. With [Caddy](https://caddyserver.com):

```
yukburger.example.com {
	reverse_proxy 127.0.0.1:8017
}
```

Tell yukburger its address in `.env`, and restart it. It then needs a password too, so choose a long one:

```sh
YUKBURGER_ADDRESS=https://yukburger.example.com
YUKBURGER_PASSWORD='...'
```

To keep it running, save this as `~/.config/systemd/user/yukburger.service`, with the folder of your clone:

```ini
[Service]
WorkingDirectory=%h/yukburger
ExecStart=%h/.local/bin/uv run --no-dev --env-file .env yukburger serve
Restart=on-failure

[Install]
WantedBy=default.target
```

```sh
systemctl --user enable --now yukburger
sudo loginctl enable-linger $USER  # also while you are logged out
```

Back up `projects/`: everything you make is in there.

## License of the font

The videos use [Roboto](https://github.com/googlefonts/roboto-classic), which is included under the SIL Open Font License.

## Development

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
```
