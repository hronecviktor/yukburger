import re
import threading
import time

import pytest
import uvicorn
from conftest import PNG, REVIEW, tone

from yukburger import cli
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


def test_hidden_names_are_nowhere_in_the_reel(web, recorded, studio):
    path = f"/api/projects/{recorded}/reels/{only_reel(studio, recorded)}"
    assert "Test Eater" in web.get(path).text
    web.patch(f"/api/projects/{recorded}/look", json={"names": False})
    assert "Test Eater" not in web.get(path).text
    assert "Test Kitchen" not in web.get(path).text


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


def test_export_makes_a_video_and_a_picture(recorded, studio, web):
    server = uvicorn.Server(uvicorn.Config(create_app(studio), port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        reel_id = only_reel(studio, recorded)
        studio.export(recorded, reel_id, f"http://127.0.0.1:{port}")
    finally:
        server.should_exit = True
        thread.join()

    reel = studio.reel(recorded, reel_id)
    video, picture = (studio.exported(recorded, file) for file in reel["files"])
    assert reel["current"]
    assert picture.read_bytes().startswith(b"\xff\xd8")
    report = ffmpeg("-i", str(video), "-f", "null", "-")
    assert "1080x1920" in report and "h264" in report and "aac" in report
    assert measure(video)[0] == pytest.approx(reel["seconds"], abs=0.1)

    web.patch(f"/api/projects/{recorded}/look", json={"background": "onion"})
    assert not studio.reel(recorded, reel_id)["current"]
    web.delete(f"/api/projects/{recorded}/screenshots/{studio.load(recorded).screenshots[0].file}")
    assert not video.exists() and not picture.exists()


@pytest.mark.parametrize("file", ["..%2fproject.json", "project.json", "nothing.mp4"])
def test_only_exported_files_can_be_downloaded(web, recorded, file):
    assert web.get(f"/api/projects/{recorded}/exports/{file}").status_code == 404
