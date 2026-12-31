import pytest
from conftest import MP3, PNG, REPLY, REVIEW
from fastapi.testclient import TestClient

from yukburger import cli
from yukburger.server import create_app


def review_of(web, id, number=0):
    return web.get(f"/api/projects/{id}").json()["reviews"][number]


def test_from_screenshot_to_script(web, soup):
    review = review_of(web, soup)
    assert (review["text"], review["reply"]["text"]) == (REVIEW["text"], REPLY["text"])
    assert review["outdated"] and review["reply"]["outdated"]

    review = web.post(f"/api/projects/{soup}/script").json()["reviews"][0]
    assert review["line"]["speech"] == "[sighs] " + REVIEW["text"]
    assert (review["line"]["voice"], review["reply"]["line"]["voice"]) == ("liam", "daniel")
    assert not review["outdated"] and not review["reply"]["outdated"]


def test_only_missing_or_outdated_lines_are_written_again(web, soup, fake):
    web.post(f"/api/projects/{soup}/script")
    web.post(f"/api/projects/{soup}/script")
    assert len(fake.asked) == 1

    review = review_of(web, soup)
    line = f"/api/projects/{soup}/lines/{review['id']}"
    web.patch(f"{line}/reviewer", json={"speech": "[icy] My own version."})
    edited = web.patch(f"/api/projects/{soup}/reviews/{review['id']}/reply", json={"text": "It was gazpacho!!!"})
    assert edited.json()["reviews"][0]["reply"]["outdated"]

    after = web.post(f"/api/projects/{soup}/script").json()["reviews"][0]
    assert [asked["text"] for asked in fake.asked[1]] == ["It was gazpacho!!!"]
    assert after["line"]["speech"] == "[icy] My own version."
    assert after["reworded"]


def test_model_can_not_change_the_words(web, soup, fake):
    fake.rewrite = lambda text: text.replace("Soup", "The soup")
    review = web.post(f"/api/projects/{soup}/script").json()["reviews"][0]
    assert review["line"]["speech"] == REVIEW["text"]
    assert review["reply"]["line"]["speech"] == "[sighs] " + REPLY["text"]


def test_trying_other_tags_changes_only_that_line(web, soup, fake):
    web.post(f"/api/projects/{soup}/script")
    id = review_of(web, soup)["id"]
    web.patch(f"/api/projects/{soup}/lines/{id}/owner", json={"voice": "bill"})
    fake.tag = "[furious] "
    review = web.post(f"/api/projects/{soup}/lines/{id}/owner/rewrite").json()["reviews"][0]
    assert review["reply"]["line"]["speech"].startswith("[furious]")
    assert review["reply"]["line"]["voice"] == "bill"
    assert review["line"]["speech"].startswith("[sighs]")
    assert [asked["speaker"] for asked in fake.asked[-1]] == ["reviewer", "owner"]


def test_other_voices_are_picked_only_for_what_is_not_posted(web, fake):
    fake.reviews["soup"] = [REVIEW | {"reply": None}, REVIEW | {"text": "Lovely"}]
    id = web.post("/api/projects", json={"name": "Two"}).json()["id"]
    web.post(f"/api/projects/{id}/screenshots", content=PNG + b"soup")
    web.post(f"/api/projects/{id}/read")
    posted = web.post(f"/api/projects/{id}/script").json()["reviews"][0]
    web.patch(f"/api/projects/{id}/posted", json={"reviews": [posted["id"]], "posted": True})
    fake.voices = ["harry", "alice"]
    first, second = web.post(f"/api/projects/{id}/voices").json()["reviews"]
    assert first == posted | {"posted": True}
    assert (second["line"]["voice"], second["reply"]["line"]["voice"]) == ("harry", "alice")
    assert second["line"]["speech"] == "[sighs] Lovely"


def test_left_out_reviews_and_replies_are_not_heard(web, soup, studio):
    id = review_of(web, soup)["id"]
    web.patch(f"/api/projects/{soup}/reviews/{id}/reply", json={"include": False})
    web.post(f"/api/projects/{soup}/script")
    assert [speaker for _, speaker, _ in studio.load(soup).lines()] == ["reviewer"]
    web.patch(f"/api/projects/{soup}/reviews/{id}", json={"include": False})
    assert list(studio.load(soup).lines()) == []


def test_narrator_is_off_until_asked_for(web, soup, studio):
    web.post(f"/api/projects/{soup}/script")
    assert "narrator" not in [speaker for _, speaker, _ in studio.load(soup).lines()]
    web.patch(f"/api/projects/{soup}", json={"narrator": True})
    web.post(f"/api/projects/{soup}/script")
    assert [speaker for _, speaker, _ in studio.load(soup).lines()] == ["narrator", "reviewer", "owner"]


def test_unreadable_screenshot_does_not_lose_the_others(web, fake):
    fake.reviews["tea"] = [REVIEW | {"text": "Tea was fine", "reply": None}]
    id = web.post("/api/projects", json={"name": "Mixed"}).json()["id"]
    for image in ("soup", "blurry", "tea"):
        web.post(f"/api/projects/{id}/screenshots", content=PNG + image.encode())
    answer = web.post(f"/api/projects/{id}/read")
    assert answer.status_code == 502
    assert "Can't read blurry" in answer.json()["detail"]

    fake.reviews["blurry"] = [REVIEW | {"text": "Readable after all", "reply": None}]
    project = web.post(f"/api/projects/{id}/read").json()
    assert [review["text"] for review in project["reviews"]] == [REVIEW["text"], "Readable after all", "Tea was fine"]


def test_moving_a_review_takes_its_line_along(web, fake):
    fake.reviews["soup"] = [REVIEW, REVIEW | {"text": "Lovely", "reply": None}]
    id = web.post("/api/projects", json={"name": "Two"}).json()["id"]
    web.post(f"/api/projects/{id}/screenshots", content=PNG + b"soup")
    web.post(f"/api/projects/{id}/read")
    second = web.post(f"/api/projects/{id}/script").json()["reviews"][1]
    moved = web.post(f"/api/projects/{id}/reviews/{second['id']}/move", json={"to": 0}).json()["reviews"]
    assert moved[0]["text"] == "Lovely"
    assert moved[0]["line"] == second["line"]


def test_deleting_a_screenshot_takes_its_reviews_and_recordings(web, soup, studio, fake):
    fake.reviews["tea"] = [REVIEW | {"text": "Tea was fine"}]
    web.post(f"/api/projects/{soup}/screenshots", content=PNG + b"tea")
    web.post(f"/api/projects/{soup}/read")
    web.post(f"/api/projects/{soup}/script")
    cli.speak(studio, soup, None, None)
    first, second = studio.load(soup).screenshots
    assert web.get(f"/api/projects/{soup}/screenshots/{first.file}").content == PNG + b"soup"

    project = web.delete(f"/api/projects/{soup}/screenshots/{first.file}").json()
    assert [review["text"] for review in project["reviews"]] == ["Tea was fine"]
    kept = [take.file for line in studio.load(soup).reviews[0].lines() for take in line.takes]
    left = {file.name for file in studio.folder(soup).iterdir()}
    assert left == {"project.json", second.file, *kept}


def test_posted_reviews_are_remembered_and_done_projects_go_last(web, fake):
    fake.reviews["soup"] = [REVIEW, REVIEW | {"text": "Lovely"}, REVIEW | {"text": "Left out"}]
    ids = []
    for name in ("Older", "Newer"):
        ids.append(web.post("/api/projects", json={"name": name}).json()["id"])
        web.post(f"/api/projects/{ids[-1]}/screenshots", content=PNG + b"soup")
        web.post(f"/api/projects/{ids[-1]}/read")
    newer = ids[1]
    first, second, unused = [review["id"] for review in web.get(f"/api/projects/{newer}").json()["reviews"]]
    web.patch(f"/api/projects/{newer}/reviews/{unused}", json={"include": False})

    def mark(reviews, posted):
        assert web.patch(f"/api/projects/{newer}/posted", json={"reviews": reviews, "posted": posted}).is_success
        projects = web.get("/api/projects").json()
        posts = next(project["posts"] for project in projects if project["id"] == newer)
        return [project["name"] for project in projects], [post["posted"] for post in posts]

    assert mark([first], True) == (["Newer", "Older"], [True, False])
    assert mark([first, second], True) == (["Older", "Newer"], [True, True])
    assert mark([second], False) == (["Newer", "Older"], [True, False])
    assert web.patch(f"/api/projects/{newer}/posted", json={"reviews": ["nope"], "posted": True}).status_code == 404


def test_reviews_that_are_already_there_are_found(web, soup, fake):
    long = "The soup was cold and the waiter was even colder than that"
    fake.reviews["soup"] = [
        REVIEW,  # the same again
        REVIEW | {"text": "Lovely", "author": "Someone Else"},  # few words, by another person
        REVIEW | {"text": long, "author": None},
        REVIEW | {"text": "The soup was cold and the waiter was ev", "cut_off": True, "author": None},
        REVIEW | {"text": "The soup was hot and the waiter was very friendly to us", "author": None},
    ]
    first = review_of(web, soup)["id"]
    web.patch(f"/api/projects/{soup}/posted", json={"reviews": [first], "posted": True})
    id = web.post("/api/projects", json={"name": "Later"}).json()["id"]
    web.post(f"/api/projects/{id}/screenshots", content=PNG + b"soup")
    same, other, whole, cut, hot = web.post(f"/api/projects/{id}/read").json()["reviews"]
    found = web.get(f"/api/projects/{id}/duplicates").json()
    assert found.keys() == {same["id"], whole["id"], cut["id"]}
    assert found[same["id"]] == [{"project": soup, "name": "Soup", "number": 1, "posted": True}]
    assert [place["number"] for place in found[whole["id"]]] == [4]


def test_deleting_a_project_leaves_the_others(web, soup, studio):
    other = web.post("/api/projects", json={"name": "Other"}).json()["id"]
    assert web.delete(f"/api/projects/{soup}").is_success
    assert [project["id"] for project in web.get("/api/projects").json()] == [other]
    assert [folder.name for folder in studio.root.iterdir()] == [other]
    assert web.delete(f"/api/projects/{soup}").status_code == 404
    with studio.rendering:
        assert web.delete(f"/api/projects/{other}").status_code == 400
    assert web.get(f"/api/projects/{other}").is_success


def test_another_language_needs_only_a_new_recording(web, soup, studio, fake):
    web.patch(f"/api/projects/{soup}", json={"narrator": True})
    web.post(f"/api/projects/{soup}/script")
    cli.speak(studio, soup, None, None)
    with studio.edit(soup) as project:
        project.reviews[0].line.takes[0].language = None  # as in projects from before this was kept
    asked = len(fake.asked)
    path = f"/api/projects/{soup}/reviews/{review_of(web, soup)['id']}"
    assert web.patch(path, json={"language": "Slovak"}).status_code == 422
    review = web.patch(path, json={"language": "sk"}).json()["reviews"][0]
    assert not review["outdated"] and not review["line"]["recorded"]
    assert review["reply"]["line"]["recorded"]
    assert review["unintroduced"]

    review = web.post(f"/api/projects/{soup}/lines/{review['id']}/reviewer/record").json()["reviews"][0]
    assert fake.spoken[-1]["provider"] == {"options": {"elevenlabs": {"language_code": "sk"}}}
    assert review["line"]["recorded"]
    assert [take["language"] for take in review["line"]["takes"]] == ["en", "sk"]

    review = web.post(f"/api/projects/{soup}/script").json()["reviews"][0]
    assert len(fake.asked) == asked + 1  # only the intro
    assert review["intro"]["language"] == "sk" and not review["intro"]["recorded"]
    assert len(review["intro"]["takes"]) == 1


def test_costs_add_up_also_for_what_went_wrong(web, soup, fake):
    fake.rewrite = lambda text: "Something else"  # so tags are asked for twice, and both are paid for
    web.post(f"/api/projects/{soup}/script")
    line = f"/api/projects/{soup}/lines/{review_of(web, soup)['id']}/reviewer"
    web.patch(line, json={"speech": "Ten chars."})
    web.post(f"{line}/record")
    web.post(f"{line}/record")
    spent = web.get("/api/projects").json()[0]["spent"]
    assert spent == pytest.approx({"reading": 0.01, "writing": 0.03, "recording": 0.0016})


def test_projects_with_the_same_name_stay_apart(web):
    ids = {web.post("/api/projects", json={"name": "Šialená polievka"}).json()["id"] for _ in range(2)}
    assert ids == {"sialena-polievka", "sialena-polievka-2"}


@pytest.mark.parametrize("path", ["..", "%2e%2e", "..%2f..%2fetc", "nothing"])
def test_only_projects_can_be_opened(web, path):
    assert web.get(f"/api/projects/{path}").status_code == 404


def test_other_websites_can_not_use_the_server(web, soup):
    path = f"/api/projects/{soup}/script"
    assert web.post(path, headers={"Origin": "https://evil.example"}).status_code == 403
    assert web.post(path, headers={"Host": "evil.example"}).status_code == 400
    assert web.post(path, headers={"Origin": "http://localhost"}).status_code == 200


def test_nothing_is_shown_before_the_password(studio, soup):
    def visit(password):
        return TestClient(create_app(studio, password), base_url="http://localhost")

    visitor = visit("kyslá uhorka & 1+1")
    file = studio.load(soup).screenshots[0].file
    hidden = ["/", "/app.js", "/docs", "/openapi.json", "/api/projects", f"/api/projects/{soup}/screenshots/{file}"]
    for path in hidden:
        answer = visitor.get(path)
        assert answer.status_code == 401
        assert "Soup" not in answer.text
    assert visitor.delete(f"/api/projects/{soup}/screenshots/{file}").status_code == 401

    for wrong in ({"password": "wrong"}, {}):
        visitor.post("/login", data=wrong)
        assert visitor.get("/api/projects").status_code == 401
    assert 'action="/login"' not in visitor.post("/login", data={"password": "kyslá uhorka & 1+1"}).text
    assert [visitor.get(path).status_code for path in hidden] == [200] * len(hidden)

    # The browser stays logged in when the server restarts, but not when the password changes.
    for password, status in (("kyslá uhorka & 1+1", 200), ("another", 401)):
        later = visit(password)
        later.cookies = visitor.cookies
        assert later.get("/api/projects").status_code == status


def test_a_public_address_works_behind_a_proxy(studio, soup):
    address = "https://yuk.example"
    app = create_app(studio, "gherkin", address)
    inside = {"base_url": "http://yuk.example"}  # the proxy passes the name on, but not the encryption
    client = TestClient(app, **inside)
    answer = client.post("/login", data={"password": "gherkin"}, headers={"Origin": address}, follow_redirects=False)
    assert "Secure" in answer.headers["set-cookie"]
    ticket = {"Cookie": answer.headers["set-cookie"].partition(";")[0]}
    path = f"/api/projects/{soup}"
    for origin, status in ((address, 200), ("http://yuk.example", 403), ("https://evil.example", 403)):
        given = client.patch(path, json={"name": "New"}, headers=ticket | {"Origin": origin})
        assert given.status_code == status
    assert client.get(path, headers=ticket | {"Host": "evil.example"}).status_code == 400
    assert client.get(path, headers=ticket | {"Host": "localhost:8017"}).status_code == 200
    assert client.get(path).status_code == 401


@pytest.mark.parametrize(
    ("password", "address"),
    [(None, "https://yuk.example"), ("gherkin", "yuk.example"), ("gherkin", "https://yuk.example/burger")],
)
def test_bad_public_addresses_are_refused(studio, password, address):
    with pytest.raises(ValueError):
        create_app(studio, password, address)


def test_guessing_passwords_is_stopped_for_a_minute(studio, monkeypatch):
    now = 1000.0
    monkeypatch.setattr("yukburger.login.time.monotonic", lambda: now)
    visitor = TestClient(create_app(studio, "gherkin"), base_url="http://localhost")
    friend = TestClient(visitor.app, base_url="http://localhost")
    friend.post("/login", data={"password": "gherkin"})
    for _ in range(10):
        assert visitor.post("/login", data={"password": "guess"}).url.fragment == "wrong"
    assert visitor.post("/login", data={"password": "gherkin"}).url.fragment == "wait"
    assert visitor.get("/api/projects").status_code == 401
    assert friend.get("/api/projects").status_code == 200
    now += 61
    visitor.post("/login", data={"password": "gherkin"})
    assert visitor.get("/api/projects").status_code == 200


def test_speak_records_only_what_is_new_or_changed(web, soup, studio, fake):
    web.post(f"/api/projects/{soup}/script")
    cli.speak(studio, soup, None, None)
    cli.speak(studio, soup, None, None)
    assert [body["input"] for body in fake.spoken] == ["[sighs] " + REVIEW["text"], "[sighs] " + REPLY["text"]]
    assert fake.spoken[0]["provider"] == {"options": {"elevenlabs": {"language_code": "en"}}}

    cli.speak(studio, soup, 2, "bill")
    takes = studio.load(soup).reviews[0].reply.line.takes
    assert [take.voice for take in takes] == ["daniel", "bill"]
    assert all((studio.folder(soup) / take.file).read_bytes() == MP3 for take in takes)


def test_new_take_is_used_until_another_is_picked(web, soup):
    web.post(f"/api/projects/{soup}/script")
    line = f"/api/projects/{soup}/lines/{review_of(web, soup)['id']}/reviewer"
    first = web.post(f"{line}/record").json()["reviews"][0]["line"]
    second = web.post(f"{line}/record").json()["reviews"][0]["line"]
    assert second["take"] != first["take"]
    assert web.patch(line, json={"take": first["take"]}).json()["reviews"][0]["line"]["take"] == first["take"]
    assert web.patch(line, json={"take": "../project.json"}).status_code == 400


def test_line_needs_recording_again_after_a_change(web, soup):
    web.post(f"/api/projects/{soup}/script")
    line = f"/api/projects/{soup}/lines/{review_of(web, soup)['id']}/reviewer"
    assert web.post(f"{line}/record").json()["reviews"][0]["line"]["recorded"]
    assert not web.patch(line, json={"voice": "bill"}).json()["reviews"][0]["line"]["recorded"]
    assert web.patch(line, json={"voice": "liam"}).json()["reviews"][0]["line"]["recorded"]


def test_recordings_can_be_heard_and_deleted(web, soup, studio):
    web.post(f"/api/projects/{soup}/script")
    line = f"/api/projects/{soup}/lines/{review_of(web, soup)['id']}/owner"
    first = web.post(f"{line}/record").json()["reviews"][0]["reply"]["line"]["take"]
    second = web.post(f"{line}/record").json()["reviews"][0]["reply"]["line"]["take"]
    takes = f"/api/projects/{soup}/takes"
    assert web.get(f"{takes}/{second}").content == MP3
    after = web.delete(f"{takes}/{second}").json()["reviews"][0]["reply"]["line"]
    assert after["take"] == first
    assert not (studio.folder(soup) / second).exists()
    assert web.get(f"{takes}/{second}").status_code == 404
    assert web.get(f"{takes}/project.json").status_code == 404


def test_picking_a_recording_also_picks_its_voice(web, soup):
    web.post(f"/api/projects/{soup}/script")
    line = f"/api/projects/{soup}/lines/{review_of(web, soup)['id']}/reviewer"
    first = web.post(f"{line}/record").json()["reviews"][0]["line"]
    web.patch(line, json={"voice": "bill"})
    second = web.post(f"{line}/record").json()["reviews"][0]["line"]["take"]
    assert web.patch(line, json={"take": first["take"]}).json()["reviews"][0]["line"]["voice"] == first["voice"]
    assert web.delete(f"/api/projects/{soup}/takes/{second}").json()["reviews"][0]["line"]["recorded"]
