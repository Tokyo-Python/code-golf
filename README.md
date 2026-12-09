# Tokyo Python Code Golf

Players register, submit Python programs, and compete for the lowest score in a nine-hole Python round.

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

Open `http://127.0.0.1:8000`. Both the web app and the Docker judge use Python 3.13 by default. Run the app on a dedicated Docker host when judging attendee code. Each test gets a fresh container with networking disabled, a read-only filesystem, no host mounts, and limits on runtime, output, CPU, memory, and processes.

For a meetup LAN, start with `uv run code-golf --host 0.0.0.0` and share the host's LAN address and port 8000. Keep direct HTTP on a trusted network. If serving over the internet, put the app behind an HTTPS reverse proxy and start it with `--secure-cookie`.

The app saves accounts and best scores in `instance/contest.sqlite3` by default. Pass `--database path/to/contest.sqlite3` to use another file, for example when starting a fresh event.

## Set the branding and colours

The bundled [styling.toml](src/code_golf/styling.toml) defines the Tokyo Python branding and palette. Edit it in your checkout or pass `uv run code-golf --styling path/to/styling.toml` to override specific values. The app uses the bundled values for omitted settings. Restart the app after editing the file.

The [Tokyo Python preset](styles/tokyo-python.toml) matches the bundled theme. To try the [Python New Zealand preset](styles/python-nz.toml), run `uv run code-golf --styling styles/python-nz.toml`. Its palette is adapted from the organisation’s website, and its logo comes from the site’s favicon. [Python New Zealand](https://python.nz/) · [Favicon source](https://python.nz/wp-content/uploads/2024/01/2018-5-15-4-44-nzpug_logo-1.png)

Set `organiser` for the header and browser titles, `title` for the home page heading and browser title, and `logo` for the header image and favicon. The logo path is relative to `src/code_golf/static/`. Use quoted three- or six-digit hex colours in `[theme]`.

## Set the holes

Copy [the sample challenge set](src/code_golf/challenges.json) to your own JSON file and start the app with `uv run code-golf --challenges path/to/challenges.json`. The sample round has nine holes. Custom rounds can use any nonempty list of challenges. Each needs a unique lowercase slug in `id`, a `title`, a `prompt`, a public `example`, and between one and eight hidden `tests`. Restart the app after changing the file. Changing a challenge's definition starts a fresh scoreboard for that challenge.

Write each prompt as a request to define `f` and state its argument constraints and return type. Each example or test has an `args` array and an `expected` return value. For example, `{"args": [7], "expected": 14}` checks that `f(7)` returns the integer `14`. Use `[2, 3]` for two arguments, `[[2, 3]]` for one list argument, or `[]` for no arguments. Supported values are integers, strings, booleans, lists of supported values, and JSON `null` for Python `None`.

Both `def f(...):` and `f = lambda ...` work. The judge calls the function separately for the example and each hidden case. It checks the return value and its type, including the type and order of list entries. Printed output is ignored. Expected answers stay on the host while the tests run. Convert any old challenge file from `input` and `output` to `args` and `expected` before using it.

After a failed submission, the dialog shows the first failing case's function call and expected return value, along with the returned value or the error. This includes a hidden case when it is the first to fail.

The server normalizes source line endings to LF and counts every UTF-8 byte, including the function definition, imports, type hints, spaces, and final newlines. The submission limit is 999 bytes. An unsolved hole costs 1,000 points, so a team starts a nine-hole round with 9,000 points. Solved holes contribute the team's shortest accepted byte count. The leaderboard includes every registered team, orders by total score from lowest to highest, and gives equal scores the same rank. Scores recorded before the 999-byte limit keep their original byte count.

The editor reopens the team's latest submission for each challenge, even if judging failed. **Restore best code** loads the team's shortest accepted code into the editor without submitting it. Both versions are private to the signed-in team and stored in the contest database. Existing scores from before code was saved stay on the leaderboard. To attach code to one of those scores, submit a solution that matches or improves it.

## Development checks

Run `uv sync` and then `uv run prek install` once per checkout to enable the Git hook.
Run `uv run prek run --all-files` to check the whole project.
Run `uv run pytest` for the judge tests. The container tests run when Docker and the judge image are available.

Ruff lints and formats Python, Pyrefly checks the source tree, and djLint formats the Jinja templates. When a formatter changes files during a commit, review and stage the changes before retrying.
