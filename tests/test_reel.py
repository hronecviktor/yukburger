import re
import threading
import time
import zipfile
from contextlib import contextmanager
from io import BytesIO

import httpx
import pytest
import uvicorn
from conftest import PNG, REVIEW, tone
from PIL import Image
from playwright.sync_api import sync_playwright

from yukburger import cli
from yukburger.project import Word
from yukburger.reel import LOUDNESS, ffmpeg, measure
from yukburger.server import create_app


@pytest.fixture
def recorded(web, soup, studio):
    web.post(f"/api/projects/{soup}/script")
    cli.speak(studio, soup, None, None)
    return soup


def only_reel(studio, project):
    return next(iter(studio.reels(studio.load(project))))


def test_speakers_follow_each_other(web, recorded, studio):
    reel = web.get(f"/api/projects/{recorded}/reels/{only_reel(studio, recorded)}").json()
    reviewer, owner = reel["scenes"][0]["lines"]
    assert [reviewer["speaker"], owner["speaker"]] == ["reviewer", "owner"]
    assert reviewer["end"] < owner["start"] < owner["end"] < reel["seconds"]
    assert reviewer["words"][0]["start"] == pytest.approx(reviewer["start"] + 0.1)


def test_reel_needs_recordings(web, soup, studio):
    web.post(f"/api/projects/{soup}/script")
    answer = web.get(f"/api/projects/{soup}/reels/{only_reel(studio, soup)}")
    assert answer.status_code == 400
    assert "no recording" in answer.json()["detail"]


def test_each_review_has_its_own_reel_unless_combined(web, recorded, studio, fake):
    fake.reviews["tea"] = [REVIEW | {"text": "Tea", "reply": None}]
    web.post(f"/api/projects/{recorded}/screenshots", content=PNG + b"tea")
    web.post(f"/api/projects/{recorded}/read")
    web.post(f"/api/projects/{recorded}/script")
    cli.speak(studio, recorded, None, None)
    assert [len(reviews) for reviews in studio.reels(studio.load(recorded)).values()] == [1, 1]
    web.patch(f"/api/projects/{recorded}/look", json={"combined": True})
    scenes = web.get(f"/api/projects/{recorded}/reels/all").json()["scenes"]
    assert [scene["text"] for scene in scenes] == [REVIEW["text"], "Tea"]
    assert scenes[0]["end"] == scenes[1]["start"]


def test_nothing_to_download_before_the_video_is_made(web, recorded, studio):
    path = f"/api/projects/{recorded}/reels/{only_reel(studio, recorded)}/download"
    assert web.get(path).status_code == 400


def test_hidden_names_are_nowhere_in_the_reel(web, recorded, studio):
    path = f"/api/projects/{recorded}/reels/{only_reel(studio, recorded)}"
    assert "Test Eater" in web.get(path).text
    web.patch(f"/api/projects/{recorded}/look", json={"names": False})
    assert "Test Eater" not in web.get(path).text
    assert "Test Kitchen" not in web.get(path).text


def test_a_reel_can_have_its_own_look(web, recorded, studio, fake):
    fake.reviews["tea"] = [REVIEW | {"text": "Tea", "reply": None}]
    web.post(f"/api/projects/{recorded}/screenshots", content=PNG + b"tea")
    web.post(f"/api/projects/{recorded}/read")
    web.post(f"/api/projects/{recorded}/script")
    cli.speak(studio, recorded, None, None)
    path = f"/api/projects/{recorded}"
    soup, tea = studio.reels(studio.load(recorded))

    def looks():
        return [
            (look["background"], look["dark"])
            for look in (web.get(f"{path}/reels/{id}").json()["look"] for id in (soup, tea))
        ]

    web.patch(f"{path}/look", json={"dark": True})
    web.patch(f"{path}/reels/{tea}/look", json={"background": "onion"})
    assert looks() == [("mustard", True), ("onion", True)]
    web.patch(f"{path}/look", json={"dark": False, "background": "bun"})
    assert looks() == [("bun", False), ("onion", True)]
    web.patch(f"{path}/reels/{tea}/look", json={"names": False})
    assert "Test Kitchen" not in web.get(f"{path}/reels/{tea}").text
    assert "Test Kitchen" in web.get(f"{path}/reels/{soup}").text
    web.delete(f"{path}/reels/{tea}/look")
    assert looks() == [("bun", False), ("bun", False)]


def test_music_plays_under_the_voices_until_it_is_deleted(web, recorded, studio, tmp_path):
    path = f"/api/projects/{recorded}"
    reel_id = only_reel(studio, recorded)

    def end():
        """How loud the reel is in dB while nobody speaks any more, just before the music fades."""
        file = tmp_path / "sound.wav"
        file.write_bytes(web.get(f"{path}/reels/{reel_id}/sound").content)
        reel = web.get(f"{path}/reels/{reel_id}").json()
        assert measure(file)[0] == pytest.approx(reel["seconds"], abs=0.05)
        measure.cache_clear()
        after = reel["scenes"][0]["lines"][-1]["end"] + 0.1
        report = ffmpeg("-ss", str(after), "-t", "0.3", "-i", str(file), "-af", "volumedetect", "-f", "null", "-")
        return float(re.search(r"mean_volume: (-?[\d.]+) dB", report)[1])

    assert end() < -80
    assert web.post(f"{path}/music?name=text.mp3", content=b"no music").status_code == 400
    # Shorter than the reel, so it has to start again.
    assert web.post(f"{path}/music?name=Elevator.mp3", content=tone(1.2)).json()["music"]["name"] == "Elevator.mp3"
    normal = end()
    assert -50 < normal < -25
    web.patch(f"{path}/music", json={"level": "loud"})
    assert end() == pytest.approx(normal + 6, abs=0.5)
    web.post(f"{path}/music?name=Other.mp3", content=tone(2))
    assert len(list(studio.folder(recorded).glob("music-*"))) == 1
    web.delete(f"{path}/music")
    assert end() < -80
    assert not list(studio.folder(recorded).glob("music-*"))


def test_only_other_languages_get_subtitles(web, fake, studio):
    czech = REVIEW | {"text": "Polévka byla studená", "language": "cs"}
    fake.reviews["soup"] = [czech]
    id = web.post("/api/projects", json={"name": "Polévka"}).json()["id"]
    web.post(f"/api/projects/{id}/screenshots", content=PNG + b"soup")
    web.post(f"/api/projects/{id}/read")
    web.post(f"/api/projects/{id}/script")
    review = web.post(f"/api/projects/{id}/subtitles").json()["reviews"][0]
    assert review["line"]["subtitle"]
    assert review["reply"]["line"]["subtitle"] is None

    web.patch(f"/api/projects/{id}/reviews/{review['id']}", json={"text": "Polévka byla horká"})
    review = web.post(f"/api/projects/{id}/script").json()["reviews"][0]
    assert review["line"]["subtitle"] is None


def test_caption_can_be_written_and_edited(web, recorded, studio):
    path = f"/api/projects/{recorded}/reels/{only_reel(studio, recorded)}"
    assert web.post(f"{path}/caption").json()["caption"] == "Cold soup. #soup"
    web.patch(path, json={"caption": "Mine"})
    assert web.get(path).json()["caption"] == "Mine"


def test_quiet_and_loud_recordings_end_up_equally_loud(tmp_path):
    levels = []
    for volume in (0.05, 0.5):
        file = tmp_path / f"{volume}.mp3"
        file.write_bytes(tone(2, volume))
        seconds, gain = measure(file)
        assert seconds == pytest.approx(2, abs=0.1)
        report = ffmpeg("-i", str(file), "-af", f"volume={gain}dB,ebur128", "-f", "null", "-")
        levels.append(float(re.findall(r"I:\s+(-?[\d.]+) LUFS", report)[-1]))
    assert levels == pytest.approx([LOUDNESS, LOUDNESS], abs=0.5)


@contextmanager
def serving(app):
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()


@pytest.fixture
def site(studio):
    """The address of a real server, for the browser that draws."""
    with serving(create_app(studio)) as address:
        yield address


@pytest.mark.parametrize("at_once", [False, True])
def test_reply_waits_for_the_owner_unless_shown_at_once(web, recorded, studio, site, at_once):
    web.patch(f"/api/projects/{recorded}/look", json={"reply_at_once": at_once})
    reel_id = only_reel(studio, recorded)
    owner = studio.reel(recorded, reel_id)["scenes"][0]["lines"][1]
    with sync_playwright() as playwright:
        page = playwright.chromium.launch().new_page()
        page.goto(f"{site}/reel.html?project={recorded}&reel={reel_id}")
        page.wait_for_function("window.ready")
        shown = []
        for moment in (0, owner["start"] + 0.5):
            page.evaluate("time => window.seek(time)", moment)
            shown.append(page.evaluate("Number(document.querySelector('.reply').style.opacity)"))
    assert shown == [1 if at_once else 0, 1]


@pytest.mark.parametrize("as_read", [False, True])
def test_words_wait_until_they_are_read_only_if_asked(web, recorded, studio, site, as_read):
    with studio.edit(recorded) as project:
        said = REVIEW["text"].split()[:-1]  # the emoji isn't
        words = [Word(text=word, start=number / 10, end=number / 10 + 0.1) for number, word in enumerate(said)]
        project.reviews[0].line.takes[0].words = words
    web.patch(f"/api/projects/{recorded}/look", json={"as_read": as_read})
    reel_id = only_reel(studio, recorded)
    start = studio.reel(recorded, reel_id)["scenes"][0]["lines"][0]["start"]
    with sync_playwright() as playwright:
        page = playwright.chromium.launch().new_page()

        def visible(time, format="reel"):
            page.goto(f"{site}/reel.html?project={recorded}&reel={reel_id}&format={format}")
            page.wait_for_function("window.ready")
            page.evaluate("time => window.seek(time)", time)
            words = "[...document.querySelectorAll('.text span')].filter(word => word.style.opacity !== '0')"
            return page.evaluate(f"{words}.map(word => word.textContent)")

        whole = REVIEW["text"].split()
        assert visible(0) == ([] if as_read else whole)
        assert visible(start + 0.21) == (whole[:3] if as_read else whole)
        assert visible(start + 0.95) == whole
        assert visible(0, "post") == visible(0, "cover") == whole


def test_cover_shows_the_stars_but_not_the_reply(recorded, studio, site):
    with sync_playwright() as playwright:
        page = playwright.chromium.launch().new_page()
        page.goto(f"{site}/reel.html?project={recorded}&reel={only_reel(studio, recorded)}&format=cover")
        page.wait_for_function("window.ready")
        stars = "[...document.querySelectorAll('.star .full')].map(star => Number(star.style.opacity))"
        assert page.evaluate(stars) == [1, 0, 0, 0, 0]
        assert page.evaluate("document.querySelector('.reply').style.opacity") == "0"
        assert page.evaluate("document.querySelector('.text').style.opacity") == "1"


def test_export_makes_a_video_and_a_picture_behind_a_password(recorded, studio, web):
    reel_id = only_reel(studio, recorded)
    with serving(create_app(studio, "gherkin")) as site, httpx.Client(base_url=site, timeout=60) as client:
        client.post("/login", data={"password": "gherkin"})
        assert client.post(f"/api/projects/{recorded}/reels/{reel_id}/export").is_success
    reel = studio.reel(recorded, reel_id)
    video, cover, picture = (studio.exported(recorded, file) for file in reel["files"])
    assert reel["current"]
    assert Image.open(cover).size == (1080, 1920)
    assert Image.open(picture).size == (1080, 1350)
    report = ffmpeg("-i", str(video), "-f", "null", "-")
    assert "1080x1920" in report and "h264" in report and "aac" in report
    assert measure(video)[0] == pytest.approx(reel["seconds"], abs=0.1)

    path = f"/api/projects/{recorded}/reels/{reel_id}"
    web.patch(path, json={"caption": "Studená polievka"})
    bundle = zipfile.ZipFile(BytesIO(web.get(f"{path}/download").content))
    assert bundle.namelist() == [*reel["files"], "caption.txt", "alt-text.txt"]
    assert bundle.read("caption.txt").decode() == "Studená polievka"
    assert bundle.read(reel["files"][0]) == video.read_bytes()

    web.patch(f"/api/projects/{recorded}/posted", json={"reviews": [reel_id], "posted": True})
    assert studio.reel(recorded, reel_id)["current"]
    web.patch(f"/api/projects/{recorded}/look", json={"background": "onion"})
    assert not studio.reel(recorded, reel_id)["current"]
    web.delete(f"/api/projects/{recorded}/screenshots/{studio.load(recorded).screenshots[0].file}")
    assert not video.exists() and not cover.exists() and not picture.exists()


@pytest.mark.parametrize("file", ["..%2fproject.json", "project.json", "nothing.mp4"])
def test_only_exported_files_can_be_downloaded(web, recorded, file):
    assert web.get(f"/api/projects/{recorded}/exports/{file}").status_code == 404
