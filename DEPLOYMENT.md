# Deploy on a VPS

Run one instance on a dedicated Debian 13 VPS. Caddy serves HTTPS and forwards requests to the app's bundled Waitress server on localhost. Rootless Docker runs the judge, and SQLite stores accounts, scores, and saved submissions on the VPS.

## VPS requirements

- Start with **2 vCPUs, 4 GB RAM, and 20 GB SSD storage** on an x86-64 VM. This is a sizing estimate for up to 40 attendees at a short event. Rehearse on the actual VPS before sharing the URL.
- Use a fresh, patched VM with unprivileged user namespaces and cgroup v2. The judge runs attendee-supplied Python, so keep unrelated services and credentials off this VPS.
- Set a public DNS A record for a hostname such as `golf.example.org`. Add an AAAA record only if the VPS also serves working public IPv6.
- Allow inbound TCP 80 and 443 for Caddy. Restrict SSH to organizers using SSH keys and limit source IPs where practical. Leave TCP 8000 closed to the public. Allow outbound DNS and HTTPS for certificate issuance and downloads.

The app judges **three submissions at a time**. Each submission starts a fresh container for the example and each hidden test, in sequence. Each container is capped at 0.5 vCPU, so three active judges can use up to 1.5 vCPUs in total. If all three slots are occupied, the app returns **Judge is busy. Please retry.** Ask attendees to wait a few seconds before retrying.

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

## Set up rootless Docker

Run these commands on the VPS as an administrator with sudo access.

```sh
sudo apt update
sudo apt upgrade
sudo apt install ca-certificates curl git docker.io docker-cli caddy sqlite3 \
  uidmap rootlesskit slirp4netns dbus-user-session systemd-container
sudo systemctl disable --now docker.socket docker.service
sudo useradd --create-home --home-dir /opt/code-golf --user-group --shell /bin/bash codegolf
```

The regular `codegolf` account gets subordinate UID and GID ranges for rootless Docker and starts with a locked password. Delegate the judge's cgroup controllers to that account's systemd user manager. Lingering starts the user manager at boot and keeps it running between logins. [Docker rootless resource limits](https://docs.docker.com/engine/security/rootless/tips/#limiting-resources)

```sh
codegolf_dropin="/etc/systemd/system/user@$(id -u codegolf).service.d"
sudo install -d "$codegolf_dropin"
printf '[Service]\nDelegate=cpu memory pids\n' | sudo tee "$codegolf_dropin/delegate.conf" >/dev/null
sudo systemctl daemon-reload
sudo loginctl enable-linger codegolf
sudo machinectl shell codegolf@
```

Run the following commands inside the `codegolf` shell. The setup script expects the Docker CLI and rootless launcher in the same directory. Link both into the account's local bin directory because Debian packages them separately. [Debian Docker package files](https://packages.debian.org/trixie/amd64/docker.io/filelist)

```sh
mkdir -p "$HOME/.local/bin"
ln -s /usr/bin/docker "$HOME/.local/bin/docker"
ln -s /usr/share/docker.io/contrib/dockerd-rootless.sh "$HOME/.local/bin/dockerd-rootless.sh"
PATH="$HOME/.local/bin:$PATH" /usr/share/docker.io/contrib/dockerd-rootless-setuptool.sh install
```

Check that Docker reports `name=rootless` and `systemd v2`, then pull the judge image into that daemon's image store.

```sh
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/docker.sock"
docker info --format '{{json .SecurityOptions}} {{.CgroupDriver}} v{{.CgroupVersion}}'
docker pull python:3.13-slim
```

Check the limits from inside a container started with the judge's options.

```sh
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --user=65534:65534 --pids-limit=16 \
  --memory=64m --memory-swap=64m --cpus=0.5 --ulimit=cpu=2:2 \
  --ulimit=nofile=64:64 --log-driver=none python:3.13-slim sh -eu -c '
    id
    for limit in cpu.max memory.max memory.swap.max pids.max; do
      printf "%s = " "$limit"
      cat "/sys/fs/cgroup/$limit"
    done
  '
```

Expect UID and GID `65534`, followed by these limits. Resolve any differences before judging attendee code.

```text
cpu.max = 50000 100000
memory.max = 67108864
memory.swap.max = 0
pids.max = 16
```

## Install the app

Continue in the `codegolf` shell. If the VPS cannot access the GitHub repository, transfer a checkout to `/opt/code-golf/app` owned by `codegolf` and skip the clone command.

```sh
git clone https://github.com/Tokyo-Python/code-golf.git /opt/code-golf/app
curl -fsSL https://astral.sh/uv/install.sh -o "$HOME/uv-install.sh"
sh "$HOME/uv-install.sh"
rm "$HOME/uv-install.sh"
cd /opt/code-golf/app
/opt/code-golf/.local/bin/uv sync --locked --no-dev
(umask 077 && cp .env.example .env)
```

In the `codegolf` shell, edit `.env` and set `CODE_GOLF_EVENT_PASSCODE` to a unique event passcode. Share it privately with attendees. They still register with their own account credentials. To rotate the event passcode, edit `.env` and run `systemctl --user restart code-golf.service`. Attendees will need to unlock the event again.

## Run the app with systemd

In the `codegolf` shell, create `~/.config/systemd/user/code-golf.service` alongside the rootless Docker unit. Systemd expands `%t` to the user's runtime directory.

```ini
[Unit]
Description=Tokyo Python Code Golf
Requires=docker.service
After=docker.service

[Service]
Environment=DOCKER_HOST=unix://%t/docker.sock
WorkingDirectory=/opt/code-golf/app
ExecStart=/opt/code-golf/app/.venv/bin/code-golf --host 127.0.0.1 --port 8000 --secure-cookie
Restart=on-failure
RestartSec=3
UMask=0077

[Install]
WantedBy=default.target
```

The working directory determines where the app reads `.env` and creates `instance/contest.sqlite3`. For a custom round, add `--challenges /absolute/path/to/challenges.json` to `ExecStart` and make the file readable by `codegolf`.

```sh
systemctl --user daemon-reload
systemctl --user enable --now code-golf.service
systemctl --user --no-pager status code-golf.service
exit
```

## Enable HTTPS

If your VPS uses UFW, run these commands on the VPS to allow HTTP and HTTPS traffic to Caddy.

```sh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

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
sudo journalctl -f _UID="$(id -u codegolf)" \
  _SYSTEMD_USER_UNIT=code-golf.service _SYSTEMD_USER_UNIT=docker.service \
  + _SYSTEMD_UNIT=caddy.service
```

If the judge is unavailable, check that Docker is running and the service account can see the pre-pulled image.

```sh
sudo machinectl shell codegolf@
```

Inside the `codegolf` shell, check the daemon and image.

```sh
systemctl --user --no-pager status docker.service
docker --host "unix://$XDG_RUNTIME_DIR/docker.sock" image inspect python:3.13-slim
exit
```

## Shut down after the event

Stop the app, judge, and proxy once play is over. To keep the results, create a SQLite backup and copy it off the VPS before deleting the server. The backup contains account records and private submissions as well as scores, so store it privately.

```sh
sudo systemctl --user --machine=codegolf@.host disable --now code-golf.service docker.service
sudo systemctl disable --now caddy.service
umask 077
sudo sqlite3 /opt/code-golf/app/instance/contest.sqlite3 '.dump' > contest-backup.sql
```

Use the configured path if you changed the database location. To restore the export, run `sqlite3 restored-contest.sqlite3 < contest-backup.sql` in a private directory.
