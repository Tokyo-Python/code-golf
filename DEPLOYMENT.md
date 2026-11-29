# Deploy on a VPS

Run one instance on a dedicated Debian 13 VPS. Caddy serves HTTPS and forwards requests to the app's bundled Waitress server on localhost. Docker runs the judge, and SQLite stores accounts, scores, and saved submissions on the VPS.

## VPS requirements

- Start with **2 vCPUs, 4 GB RAM, and 20 GB SSD storage** on an x86-64 VM. This is a sizing estimate for up to 40 attendees at a short event. Rehearse on the actual VPS before sharing the URL.
- Use a VM with Docker support and cgroup CPU, memory, and process limits. Use a fresh, patched host dedicated to the event. The judge runs attendee-supplied Python, so keep unrelated services and credentials off this VPS.
- Set a public DNS A record for a hostname such as `golf.example.org`. Add an AAAA record only if the VPS also serves working public IPv6.
- Allow inbound TCP 80 and 443 for Caddy. Restrict SSH to organizers using SSH keys and limit source IPs where practical. Leave TCP 8000 closed to the public. Allow outbound DNS and HTTPS for certificate issuance and downloads.

The app judges **two submissions at a time**. Each submission starts a fresh container for the example and each hidden test, in sequence. If both slots are occupied, the app can return **Judge is busy. Please retry.** Ask attendees to wait a few seconds before retrying. More VPS hardware can reduce contention but does not change the two-slot limit.

## Check for Nginx before installing Caddy

Your VPS image may already be running Nginx. Before installing Caddy, check which processes are listening on the HTTP and HTTPS ports.

```sh
sudo ss -ltnp '( sport = :80 or sport = :443 )'
```

If the output shows `nginx` and this VPS is dedicated to the event, confirm that no existing site depends on it, then stop Nginx and disable it at boot.

```sh
sudo systemctl disable --now nginx.service
sudo ss -ltnp '( sport = :80 or sport = :443 )'
```

If the ports are free, continue with the installation. If another process still owns either port, identify the service before stopping it.

## Install the app and judge

Run these commands on the VPS as an administrator with sudo access.

```sh
sudo apt update
sudo apt upgrade
sudo apt install ca-certificates curl git docker.io docker-cli caddy sqlite3
sudo systemctl enable --now docker

sudo adduser --system --group --home /opt/code-golf codegolf
sudo adduser codegolf docker
sudo -u codegolf -H git clone https://github.com/Tokyo-Python/code-golf.git /opt/code-golf/app

sudo -u codegolf -H sh -c 'curl -fsSL https://astral.sh/uv/install.sh -o "$HOME/uv-install.sh" && sh "$HOME/uv-install.sh" && rm "$HOME/uv-install.sh"'
cd /opt/code-golf/app
sudo -u codegolf -H /opt/code-golf/.local/bin/uv sync --locked --no-dev
sudo -u codegolf -H docker pull python:3.13-slim
sudo -u codegolf -H sh -c 'umask 077; cp .env.example .env'
sudoedit /opt/code-golf/app/.env
```

Set `CODE_GOLF_EVENT_PASSCODE` in `.env` to a unique event passcode. Share it privately with attendees. They still register with their own account credentials. To rotate the event passcode, edit `.env` and restart the service. Attendees will need to unlock the event again.

The `codegolf` service account needs access to the Docker socket. Membership in the `docker` group grants root-equivalent access to the host, so limit it to the service account for this setup and keep the socket private. The judge runs submissions in separate containers with networking disabled, a read-only filesystem, no host mounts, and resource limits. See [Docker's Linux post-installation guidance](https://docs.docker.com/engine/install/linux-postinstall/).

## Run the app with systemd

Create `/etc/systemd/system/code-golf.service` with the following contents.

```ini
[Unit]
Description=Tokyo Python Code Golf
Requires=docker.service
After=docker.service

[Service]
User=codegolf
Group=codegolf
SupplementaryGroups=docker
WorkingDirectory=/opt/code-golf/app
ExecStart=/opt/code-golf/app/.venv/bin/code-golf --host 127.0.0.1 --port 8000 --secure-cookie
Restart=on-failure
RestartSec=3
UMask=0077

[Install]
WantedBy=multi-user.target
```

The working directory determines where the app reads `.env` and creates `instance/contest.sqlite3`. For a custom round, add `--challenges /absolute/path/to/challenges.json` to `ExecStart` and make the file readable by `codegolf`.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now code-golf
sudo systemctl status code-golf
```

## Enable HTTPS

Replace `/etc/caddy/Caddyfile` with the following, using your actual DNS hostname.

```caddyfile
golf.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

Once DNS points to the VPS and the public ports are reachable, Caddy obtains a certificate and redirects HTTP to HTTPS. Share the HTTPS URL with attendees. See [Caddy's automatic HTTPS requirements](https://caddyserver.com/docs/automatic-https#hostname-requirements).

If Caddy fails to start, check `sudo journalctl -u caddy -n 50 --no-pager` for an `address already in use` error. If Nginx is holding the port, follow the steps above to free it, then rerun the Caddy commands in this section.

## Rehearse and operate the event

From outside the VPS, open the HTTPS site, enter the event passcode, register, and submit a known correct solution. Confirm the leaderboard updates and the submission is still available after signing back in. Have several people submit at once and check that a submission rejected as busy succeeds on retry. Use a separate rehearsal database by adding `--database /opt/code-golf/app/instance/rehearsal.sqlite3` to `ExecStart`. Remove that argument before the event, reload systemd, and restart the service to start on the default database.

### Repeat the rehearsal with k6

Install [k6](https://grafana.com/docs/k6/latest/set-up/install-k6/) on your workstation. Point it at the HTTPS app while it uses the rehearsal database. Each run creates new `k6-` accounts and stores their accepted submissions on the target.

From the repository root, in Bash, replace `https://golf.example.org` with the rehearsal URL and enter its event passcode when prompted.

```bash
read -rsp 'Rehearsal event passcode: ' CODE_GOLF_EVENT_PASSCODE
printf '\n'
export CODE_GOLF_EVENT_PASSCODE
BASE_URL=https://golf.example.org PLAYERS=6 k6 run load-tests/rehearsal.js
unset CODE_GOLF_EVENT_PASSCODE
```

Start with six players. Increase `PLAYERS` to your expected attendance for the kickoff rehearsal. Four players submit together while the others load the challenge and leaderboard. The script uses the bundled Double Take hole by default. For a custom round, set `CHALLENGE_ID` to a hole slug and `SOLUTION` to a known correct Python solution.

Compare the p95 values for `browse_during_burst_ms` and `accepted_submission_ms` across rehearsals. `judge_busy_responses` counts temporary rejections, which also appear in k6's HTTP failure rate. The run fails its checks if any player cannot register or browse, a submission is rejected for another reason, or a busy submission fails to succeed within two retries.

### Check app and judge logs

```sh
sudo journalctl -u code-golf -u caddy -f
```

If the judge is unavailable, check that Docker is running and the service account can see the pre-pulled image.

```sh
sudo systemctl status docker
sudo -u codegolf -H docker image inspect python:3.13-slim
```

## Shut down after the event

Stop the app and proxy once play is over. To keep the results, create a SQLite backup and copy it off the VPS before deleting the server. The backup contains account records and private submissions as well as scores, so store it privately.

```sh
sudo systemctl disable --now code-golf caddy
umask 077
sudo sqlite3 /opt/code-golf/app/instance/contest.sqlite3 '.dump' > contest-backup.sql
```

Use the configured path if you changed the database location. To restore the export, run `sqlite3 restored-contest.sqlite3 < contest-backup.sql` in a private directory.
