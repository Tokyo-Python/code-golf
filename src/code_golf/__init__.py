import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import tomllib
from pathlib import Path
from threading import BoundedSemaphore

from dotenv import dotenv_values
from flask import (
    Flask,
    abort,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from waitress.server import MultiSocketServer, create_server
from werkzeug.security import check_password_hash, generate_password_hash

from .judge import MAX_ARGS, MAX_OUTPUT, JudgeUnavailable, judge
from .submission_runner import encode_value, is_supported_value

UNSOLVED_SCORE = 1000
MAX_SOURCE = UNSOLVED_SCORE - 1

STYLING_KEYS = {
    "branding": {"organiser", "title", "logo"},
    "theme": {
        "text",
        "background",
        "panel",
        "surface",
        "line",
        "field-line",
        "muted",
        "accent",
        "accent-hover",
        "accent-soft",
        "button-text",
        "success",
    },
}


class EventPasscodeMissing(Exception):
    pass


class StylingError(ValueError):
    pass


def read_styling(path):
    try:
        with path.open("rb") as file:
            styling = tomllib.load(file)
    except (OSError, ValueError) as error:
        raise StylingError(f"Could not read styling file {path}: {error}") from error

    for section, values in styling.items():
        if section not in STYLING_KEYS or not isinstance(values, dict):
            raise StylingError(f"{path}: invalid styling table {section}")
        for name, value in values.items():
            setting = f"{path}: {section}.{name}"
            if name not in STYLING_KEYS[section]:
                raise StylingError(f"{setting} is unknown")
            if not isinstance(value, str) or not value.strip():
                raise StylingError(f"{setting} must be a nonempty string")
            if section == "theme" and not re.fullmatch(
                r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", value
            ):
                raise StylingError(f"{setting} must be a hex colour like #c61209")
    return styling


def load_styling(styling_file):
    default_path = Path(__file__).with_name("styling.toml")
    styling = read_styling(default_path)
    for section, keys in STYLING_KEYS.items():
        if missing := keys - styling.get(section, {}).keys():
            names = ", ".join(sorted(missing))
            raise StylingError(
                f"{default_path}: missing settings in [{section}]: {names}"
            )

    if styling_file is not None:
        for section, values in read_styling(Path(styling_file)).items():
            styling[section].update(values)
    return styling


def load_challenges(path):
    challenges = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(challenges, list) or not challenges:
        raise ValueError("Supply at least one challenge.")
    ids = set()
    for challenge in challenges:
        identifier = challenge["id"]
        if not re.fullmatch(r"[a-z0-9-]+", identifier) or identifier in ids:
            raise ValueError("Challenge IDs must be unique lowercase slugs.")
        ids.add(identifier)
        for key in ("title", "prompt"):
            if not isinstance(challenge[key], str) or not challenge[key].strip():
                raise ValueError(f"{identifier} needs a {key}.")
        tests = challenge["tests"]
        if not isinstance(tests, list) or not 1 <= len(tests) <= 8:
            raise ValueError(f"{identifier} needs one to eight hidden tests.")
        for case in [challenge["example"], *tests]:
            if not isinstance(case, dict) or not {"args", "expected"} <= case.keys():
                raise ValueError(f"{identifier} cases need args and expected fields.")
            args, expected = case["args"], case["expected"]
            if not isinstance(args, list) or not all(
                is_supported_value(value) for value in [args, expected]
            ):
                raise ValueError(
                    f"{identifier} needs an args list and supported argument and return values."
                )
            if (
                len(encode_value(args)) > MAX_ARGS
                or len(encode_value(expected)) > MAX_OUTPUT
            ):
                raise ValueError(f"{identifier} has an oversized test case.")
        canonical = json.dumps(challenge, sort_keys=True).encode()
        challenge["revision"] = hashlib.sha256(canonical).hexdigest()
    return {challenge["id"]: challenge for challenge in challenges}


def create_app(
    challenge_file=None, database=None, secure_cookie=False, *, styling_file=None
):
    passcode = os.environ.get("CODE_GOLF_EVENT_PASSCODE")
    if passcode is None:
        passcode = dotenv_values(Path.cwd() / ".env", interpolate=False).get(
            "CODE_GOLF_EVENT_PASSCODE"
        )
    if not passcode or not passcode.strip():
        raise EventPasscodeMissing(
            "Set CODE_GOLF_EVENT_PASSCODE in .env or the process environment."
        )
    passcode_bytes = passcode.encode("utf-8")

    app = Flask(__name__)
    app.add_template_filter(repr, "python_repr")
    styling = load_styling(styling_file)
    app.config.update(
        MAX_CONTENT_LENGTH=65_536,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=secure_cookie,
    )
    challenges = load_challenges(
        Path(challenge_file)
        if challenge_file
        else Path(__file__).with_name("challenges.json")
    )
    database = (
        Path(database) if database else Path.cwd() / "instance" / "contest.sqlite3"
    )
    database.parent.mkdir(parents=True, exist_ok=True)
    judge_slots = BoundedSemaphore(3)

    @app.context_processor
    def styling_context():
        return {"styling": styling}

    @app.before_request
    def prepare_request():
        if request.endpoint not in {"event_access", "static"} and (
            session.get("event_access") != event_access_token
        ):
            return redirect(url_for("event_access"), code=303)
        if request.method == "POST":
            token = session.get("csrf", "")
            submitted = request.form.get("csrf", "")
            if not token or not hmac.compare_digest(token.encode(), submitted.encode()):
                abort(400)
        else:
            session.setdefault("csrf", secrets.token_urlsafe(32))

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(database)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context(), db() as connection:
        connection.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS players (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scores (
                player_id INTEGER NOT NULL REFERENCES players(id),
                revision TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                source TEXT,
                PRIMARY KEY (player_id, revision)
            );
            CREATE TABLE IF NOT EXISTS latest_submissions (
                player_id INTEGER NOT NULL REFERENCES players(id),
                revision TEXT NOT NULL,
                source TEXT NOT NULL,
                PRIMARY KEY (player_id, revision)
            );
        """)
        if "source" not in {
            row["name"] for row in connection.execute("PRAGMA table_info(scores)")
        }:
            connection.execute("ALTER TABLE scores ADD COLUMN source TEXT")
        connection.execute(
            "INSERT OR IGNORE INTO settings VALUES ('session_secret', ?)",
            (secrets.token_hex(32),),
        )
        session_secret: str = connection.execute(
            "SELECT value FROM settings WHERE name = 'session_secret'"
        ).fetchone()[0]
        app.secret_key = session_secret

    event_access_token = hmac.digest(
        session_secret.encode("utf-8"), b"event-access\0" + passcode_bytes, "sha256"
    ).hex()

    @app.route("/event-access", methods=["GET", "POST"])
    def event_access():
        if session.get("event_access") == event_access_token:
            return redirect(url_for("index"))
        if request.method == "POST":
            supplied = request.form.get("passcode", "").encode("utf-8")
            if hmac.compare_digest(supplied, passcode_bytes):
                session.clear()
                session["event_access"] = event_access_token
                return redirect(url_for("index"), code=303)
            return render_template("event_access.html", error=True), 403
        return render_template("event_access.html")

    revisions = [challenge["revision"] for challenge in challenges.values()]
    hole_count = len(revisions)
    revision_parameters = ", ".join("?" for _ in revisions)

    def dashboard(challenge, source=None, **kwargs):
        scores = db().execute(
            f"""
            SELECT players.name, s.revision, s.bytes FROM players
            LEFT JOIN scores AS s ON s.player_id = players.id
                AND s.revision IN ({revision_parameters})
        """,
            revisions,
        )
        players = {}
        for row in scores:
            player_scores = players.setdefault(row["name"], {})
            if row["revision"] is not None:
                player_scores[row["revision"]] = row["bytes"]
        standings = sorted(
            (
                (
                    name,
                    sum(scores.values()) + (hole_count - len(scores)) * UNSOLVED_SCORE,
                    len(scores),
                )
                for name, scores in players.items()
            ),
            key=lambda entry: (entry[1], entry[0].casefold()),
        )
        single = sorted(
            (
                (name, scores[challenge["revision"]], None)
                for name, scores in players.items()
                if challenge["revision"] in scores
            ),
            key=lambda entry: (entry[1], entry[0].casefold()),
        )
        personal = players.get(session.get("name"), {})
        best_source = None
        if player_id := session.get("player_id"):
            params = (player_id, challenge["revision"])
            latest = (
                db()
                .execute(
                    "SELECT source FROM latest_submissions WHERE player_id = ? AND revision = ?",
                    params,
                )
                .fetchone()
            )
            best = (
                db()
                .execute(
                    "SELECT source FROM scores WHERE player_id = ? AND revision = ?",
                    params,
                )
                .fetchone()
            )
            if source is None and latest is not None:
                source = latest["source"]
            if best is not None:
                best_source = best["source"]
        response = make_response(
            render_template(
                "index.html",
                challenges=challenges.values(),
                challenge=challenge,
                account_challenge=challenge["id"],
                source=source or "",
                best_source=best_source,
                standings=standings,
                hole_count=hole_count,
                unsolved_score=UNSOLVED_SCORE,
                max_source=MAX_SOURCE,
                single=single,
                personal=personal,
                **kwargs,
            )
        )
        response.cache_control.no_store = True
        return response

    @app.get("/")
    @app.get("/challenge/<identifier>")
    def index(identifier=None):
        challenge = challenges.get(identifier or next(iter(challenges)))
        if challenge is None:
            abort(404)
        return dashboard(
            challenge,
            resume_draft="player_id" in session and request.args.get("resume") == "1",
        )

    @app.route("/account/<action>", methods=["GET", "POST"])
    def account(action):
        if action not in ("register", "login"):
            abort(404)
        account_challenge = request.args.get("challenge")
        if account_challenge not in challenges:
            account_challenge = None
        error = None
        name = ""
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            password = request.form.get("password", "")
            if action == "register":
                if not re.fullmatch(r"[A-Za-z0-9_ -]{2,24}", name):
                    error = "Use 2–24 letters, digits, spaces, hyphens or underscores."
                elif not 8 <= len(password) <= 128:
                    error = "Use a password of 8–128 characters."
                else:
                    try:
                        with db() as connection:
                            connection.execute(
                                "INSERT INTO players (name, password) VALUES (?, ?)",
                                (name, generate_password_hash(password)),
                            )
                    except sqlite3.IntegrityError:
                        error = "That name is already registered."
            if not error:
                player = (
                    db()
                    .execute("SELECT * FROM players WHERE name = ?", (name,))
                    .fetchone()
                )
                if (
                    player
                    and len(password) <= 128
                    and check_password_hash(player["password"], password)
                ):
                    session.clear()
                    session.update(
                        event_access=event_access_token,
                        player_id=player["id"],
                        name=player["name"],
                    )
                    if account_challenge is not None:
                        return redirect(
                            url_for("index", identifier=account_challenge, resume=1)
                        )
                    return redirect(url_for("index"))
                error = "Name or password is incorrect."
        return render_template(
            "account.html",
            action=action,
            name=name,
            error=error,
            account_challenge=account_challenge,
        )

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.post("/challenge/<identifier>/submit")
    def submit(identifier):
        challenge = challenges.get(identifier)
        if challenge is None:
            abort(404)
        if "player_id" not in session:
            return redirect(url_for("account", action="login", challenge=identifier))
        source = (
            request.form.get("source", "").replace("\r\n", "\n").replace("\r", "\n")
        )
        size = len(source.encode("utf-8"))
        if not source.strip() or "\0" in source or size > MAX_SOURCE:
            return dashboard(
                challenge,
                source,
                error=f"Enter valid Python source up to {MAX_SOURCE} bytes.",
            ), 400
        player_id, revision = session["player_id"], challenge["revision"]
        with db() as connection:
            connection.execute(
                """
                INSERT INTO latest_submissions (player_id, revision, source) VALUES (?, ?, ?)
                ON CONFLICT (player_id, revision) DO UPDATE SET source = excluded.source
                """,
                (player_id, revision, source),
            )
        if not judge_slots.acquire(blocking=False):
            return dashboard(
                challenge, source, error="Judge is busy. Please retry."
            ), 503
        try:
            failure = judge(source, [challenge["example"], *challenge["tests"]])
        except JudgeUnavailable:
            return dashboard(
                challenge,
                source,
                error="The judge is unavailable. Please tell the organizer.",
            ), 503
        finally:
            judge_slots.release()
        if failure:
            return dashboard(
                challenge, source, error=failure.message, failure=failure
            ), 422
        with db() as connection:
            result = connection.execute(
                """
                INSERT INTO scores (player_id, revision, bytes, source) VALUES (?, ?, ?, ?)
                ON CONFLICT (player_id, revision) DO UPDATE
                SET bytes = excluded.bytes, source = excluded.source
                WHERE excluded.bytes < scores.bytes
                   OR (excluded.bytes = scores.bytes AND scores.source IS NULL)
            """,
                (player_id, revision, size, source),
            )
        message = (
            "Personal best recorded."
            if result.rowcount
            else "Your personal best stands."
        )
        flash(f"Accepted · {size} bytes. {message}")
        return redirect(url_for("index", identifier=identifier))

    return app


def main():
    parser = argparse.ArgumentParser(description="Run the meetup code-golf app.")
    parser.add_argument("--challenges", help="Path to a JSON challenge set")
    parser.add_argument("--styling", help="Path to a TOML styling file")
    parser.add_argument("--database", help="Path to the SQLite contest database")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--secure-cookie", action="store_true", help="Require HTTPS for session cookies"
    )
    options = parser.parse_args()
    try:
        app = create_app(
            options.challenges,
            options.database,
            options.secure_cookie,
            styling_file=options.styling,
        )
    except (EventPasscodeMissing, StylingError) as error:
        parser.error(str(error))
    logging.basicConfig()
    server = create_server(
        app, host=options.host, port=options.port, max_request_body_size=65_536
    )
    if isinstance(server, MultiSocketServer):
        listeners = server.effective_listen
    else:
        listeners = [server.getsockname()]
    for host, port in listeners:
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        if ":" in host:
            host = f"[{host}]"
        print(f"Code Golf is running at http://{host}:{port}", flush=True)
    server.run()
