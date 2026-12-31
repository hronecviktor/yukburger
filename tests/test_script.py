from io import BytesIO

import httpx
import pytest
from conftest import picture
from PIL import Image

from yukburger.openrouter import OpenRouter, OpenRouterError
from yukburger.project import Take, Word
from yukburger.reading import image_type, trim
from yukburger.script import only_directed


@pytest.mark.parametrize(
    ("text", "speech", "same"),
    [
        ("Best soup ever 🍜!!", "[excited] BEST soup... ever!", True),
        ("Kuřátko bylo studené", "[sighs] KUŘÁTKO bylo [short pause] studené.", True),
        ("I waited [sic] 2 hours", "[annoyed] I waited (sic) 2 HOURS", True),
        ("Teh soup was cold", "[sad] The soup was cold", False),
        ("Soup was cold", "[sad] Soup was very cold", False),
        ("Soup was cold", "[sad] Soup was", False),
    ],
)
def test_only_tags_stress_and_punctuation_may_change(text, speech, same):
    assert only_directed(text, speech) is same


@pytest.mark.parametrize("status", [200, 402])
def test_openrouter_errors_are_shown(status):
    error = httpx.Response(status, json={"error": {"message": "Insufficient credits"}})
    api = OpenRouter("key", transport=httpx.MockTransport(lambda request: error))
    with pytest.raises(OpenRouterError, match="Insufficient credits"):
        api.speak("voice-model", "liam", "en", "Hi")


def test_images_are_known_by_their_content():
    assert image_type(b"\xff\xd8\xff\xe0") == "jpeg"
    assert image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    with pytest.raises(ValueError, match="Only PNG"):
        image_type(b"<svg onload=alert(1)>")


@pytest.mark.parametrize("kind", ["png", "jpeg", "webp"])
def test_black_bars_are_trimmed(kind):
    screen = Image.new("RGB", (90, 200), "black")
    screen.paste(Image.new("RGB", (90, 60), (32, 33, 36)), (0, 70))  # a card in dark mode
    data = BytesIO()
    screen.save(data, kind, quality=95)
    trimmed = trim(data.getvalue())
    assert image_type(trimmed) == kind
    width, height = Image.open(BytesIO(trimmed)).size
    assert width == 90
    assert 60 <= height <= 64


def test_image_without_bars_is_kept_as_it_is():
    assert trim(picture()) == picture()
    assert trim(picture(color="black")) == picture(color="black")


def test_damaged_image_is_refused():
    with pytest.raises(ValueError, match="damaged"):
        trim(picture()[:20])


def test_tags_are_not_heard():
    texts = ["[icy]", "Don't", "rate", "[long", "pause]", "[sighs]1", "star", "..."]
    words = [Word(text=text, start=number, end=number + 1) for number, text in enumerate(texts)]
    spoken = Take(file="a.mp3", voice="bill", speech=" ".join(texts), words=words).spoken
    assert [(word.text, word.start) for word in spoken] == [
        ("Don't", 1),
        ("rate", 2),
        ("1", 5),
        ("star", 6),
        ("...", 7),
    ]
