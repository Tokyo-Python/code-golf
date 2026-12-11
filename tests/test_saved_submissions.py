import json
import re
import sqlite3
from contextlib import closing
from html import unescape

import pytest

from code_golf import create_app
from code_golf.judge import CaseFailure

PASSWORD = "test-password"
PASSCODE = "meetup-test"


@pytest.fixture
def app_factory(tmp_path, monkeypatch):
    database = tmp_path / "contest.db"
    monkeypatch.setenv("CODE_GOLF_EVENT_PASSCODE", PASSCODE)
    monkeypatch.setattr(
        "code_golf.judge",
        lambda source, cases: (
            CaseFailure("Wrong answer on hidden test 1.", [-13], -26, "0")
            if "# wrong" in source
            else None
        ),
    )
    return database, lambda: create_app(database=database)


def post(client, path, **data):
    with client.session_transaction() as session:
        data["csrf"] = session["csrf"]
    return client.post(path, data=data, follow_redirects=True)


def guest_client(app):
    client = app.test_client()
    client.get("/event-access")
    post(client, "/event-access", passcode=PASSCODE)
    return client


def sign_in(app, name, action):
    client = guest_client(app)
    response = post(client, f"/account/{action}", name=name, password=PASSWORD)
    assert b"Sign out" in response.data
    return client


def editor_values(response):
    body = response.get_data(as_text=True)
    source = re.search(r"<textarea\b[^>]*>\n(.*?)</textarea>", body, re.S)
    restore = re.search(r'data-restore-best="([^"]*)"', body)
    return unescape(source[1]), json.loads(unescape(restore[1])) if restore else None


@pytest.mark.parametrize("action", ["register", "login"])
def test_account_returns_to_the_selected_challenge(app_factory, action):
    _, create = app_factory
    app = create()
    if action == "login":
        sign_in(app, "Team One", "register")
    client = guest_client(app)
    path = "/challenge/reverse"
    login_url = b"/account/login?challenge=reverse"
    register_url = b"/account/register?challenge=reverse"
    page = client.get(path)
    assert b'href="' + login_url + b'"' in page.data
    assert b'href="' + register_url + b'"' in page.data
    account_path = f"/account/{action}?challenge=reverse"
    invalid = post(client, account_path, name="?", password="wrong")
    assert b'role="alert"' in invalid.data
    assert b'href="/challenge/reverse"' in invalid.data
    assert b'href="' + (login_url if action == "register" else register_url) + b'"' in (
        invalid.data
    )
    assert f'action="{account_path}"'.encode() in invalid.data

    success = post(client, account_path, name="Team One", password=PASSWORD)
    assert success.request.path == path
    assert b"data-resume-draft" in success.data
    assert b"Sign out" in success.data


def test_account_ignores_unknown_return_challenge(app_factory):
    _, create = app_factory
    client = guest_client(create())
    response = post(
        client,
        "/account/register?challenge=//example.org",
        name="Team One",
        password=PASSWORD,
    )
    assert response.request.path == "/"
    assert b"data-resume-draft" not in response.data


def test_latest_and_best_survive_restarts_and_stay_private(app_factory):
    _, create = app_factory
    client = sign_in(create(), "Team One", "register")
    path = "/challenge/double"
    best = '\nf=lambda n:n*2 # 東京 "</textarea>"\n'
    later = "f=lambda n:n*2 # a longer accepted solution for this challenge"
    failed = "f=lambda n:0 # wrong"

    accepted = post(client, path + "/submit", source=best)
    assert editor_values(accepted) == (best, best)
    assert b"<dialog" not in accepted.data
    assert editor_values(post(client, path + "/submit", source=later)) == (later, best)
    failure = post(client, path + "/submit", source=failed)
    assert failure.status_code == 422
    assert editor_values(failure) == (failed, best)
    dialog = failure.data.split(b"<dialog", 1)[1].split(b"</dialog>", 1)[0]
    assert b"Wrong answer on hidden test 1." in dialog
    assert b"<pre>f(-13)</pre>" in dialog
    assert b"<pre>-26</pre>" in dialog
    assert b"<pre>0</pre>" in dialog
    assert editor_values(client.get("/challenge/reverse")) == ("", None)

    app = create()
    client = sign_in(app, "Team One", "login")
    page = client.get(path)
    assert page.cache_control.no_store
    assert editor_values(page) == (failed, best)
    assert f"Personal best · {len(best.encode())} bytes" in page.get_data(as_text=True)
    other = sign_in(app, "Team Two", "register")
    assert editor_values(other.get(path)) == ("", None)


def test_legacy_score_can_recover_matching_source(app_factory):
    database, create = app_factory
    path = "/challenge/double"
    best = "f=lambda n:n*2"
    client = sign_in(create(), "Team One", "register")
    post(client, path + "/submit", source=best)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("ALTER TABLE scores DROP COLUMN source")
        connection.execute("DELETE FROM latest_submissions")

    client = sign_in(create(), "Team One", "login")
    page = client.get(path)
    assert editor_values(page) == ("", None)
    assert f"Personal best · {len(best.encode())} bytes" in page.get_data(as_text=True)
    longer = best + " # longer"
    assert editor_values(post(client, path + "/submit", source=longer)) == (
        longer,
        None,
    )
    assert editor_values(post(client, path + "/submit", source=best)) == (best, best)


def test_round_standings_include_unsolved_holes_and_ties(app_factory):
    _, create = app_factory
    app = create()
    first = sign_in(app, "Team One", "register")
    second = sign_in(app, "Team Two", "register")
    page = first.get("/").get_data(as_text=True)
    assert "9 Python holes" in page
    assert page.count('class="challenge-index"') == 9
    assert page.count("<td>0/9</td>") == 2
    assert page.count('class="score">9000</td>') == 2
    leaderboard = page.split("<h2>Leaderboard</h2>")[1].split("</table>")[0]
    assert leaderboard.count("<td>1</td>") == 2

    path = "/challenge/double/submit"
    source = "f=lambda n:n*2"
    accepted = post(second, path, source=source).get_data(as_text=True)
    leaderboard = accepted.split("<h2>Leaderboard</h2>")[1].split("</table>")[0]
    assert leaderboard.index("Team Two") < leaderboard.index("Team One")
    assert "<td>1/9</td>" in leaderboard
    assert f'class="score">{8000 + len(source.encode())}</td>' in leaderboard

    over_limit = post(second, path, source="é" * 500)
    assert over_limit.status_code == 400
    assert "999 bytes" in over_limit.get_data(as_text=True)
