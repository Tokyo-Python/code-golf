# Tokyo Python Code Golf

Players register, submit Python programs, and compete to solve three challenges in the fewest UTF-8 bytes.

## Run the meetup

Install [uv](https://docs.astral.sh/uv/) and Docker, then run:

```sh
docker pull python:3.13-slim
uv sync
cp .env.example .env
```

Set `CODE_GOLF_EVENT_PASSCODE` in `.env`, then start the app from the same directory:

```sh
uv run code-golf
```

Share the event passcode with attendees. They enter it before accessing the challenges, leaderboard, or account forms, then register or sign in with their own credentials. The app requires a nonempty passcode at startup, and a process environment variable of the same name takes precedence over `.env`. On a VPS, set the service working directory to the directory containing `.env`. To rotate the passcode, edit `.env` and restart the app. Existing browser sessions will need to unlock the event again.

Open `http://127.0.0.1:8000`. The web app uses the project's Python 3.15 runtime. Submissions run with Python 3.13 in Docker. Run the app on a dedicated Docker host when judging attendee code. Each test gets a fresh container with networking disabled, a read-only filesystem, no host mounts, and limits on runtime, output, CPU, memory, and processes.

For a meetup LAN, start with `uv run code-golf --host 0.0.0.0` and share the host's LAN address and port 8000. Keep direct HTTP on a trusted network. If serving over the internet, put the app behind an HTTPS reverse proxy and start it with `--secure-cookie`.

The app saves accounts and best scores in `instance/contest.sqlite3` by default. Pass `--database path/to/contest.sqlite3` to use another file, for example when starting a fresh event.

## Set the three challenges

Copy [the sample challenge set](src/code_golf/challenges.json) to your own JSON file and start the app with `uv run code-golf --challenges path/to/challenges.json`. Configure exactly three entries. Each needs a unique lowercase slug in `id`, a `title`, a `prompt`, a public `example`, and between one and eight hidden `tests`. The example and each test have string fields named `input` and `output`. Write line breaks as `\n` in JSON. Restart the app after changing the file. Changing a challenge's definition starts a fresh scoreboard for that challenge.

Submissions read from standard input and print to standard output. The judge checks the example and every hidden test. It allows one optional final newline in output and otherwise compares exact bytes, including spaces.

The server normalizes source line endings to LF and counts every UTF-8 byte, including spaces and final newlines. The board keeps each player's lowest accepted score per challenge. Once a player solves all three, the overall board ranks them by the sum of their three best scores. Equal scores share a rank.

## Development checks

Run `uv sync` and then `uv run prek install` once per checkout to enable the Git hook.
Run `uv run prek run --all-files` to check the whole project.

Ruff lints and formats Python, Pyrefly checks the source tree, and djLint formats the Jinja templates. When a formatter changes files during a commit, review and stage the changes before retrying.
