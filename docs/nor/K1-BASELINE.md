# K1 Tandoor baseline and recovery

The stock Tandoor tag is `2.7.9`, commit
`0a5756b9e3eb01ac2d17000caa4a815802da9067`. The official OCI image
`ghcr.io/tandoorrecipes/recipes` is pinned by digest in
`scripts/nor/k1-prepare`. Its revision label matches that commit.
The image supplies the built Vue assets and Python dependencies.

## Private access

The managed service runs on `kitchen` (CT 3041) and listens on
`127.0.0.1:19429`. On an authorized test device with SSH access to
`kitchen`, forward a local loopback port and open
`http://127.0.0.1:19429/` in the browser or kitshn.

```bash
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:19429:127.0.0.1:19429 kitchen
```

On a phone, use an SSH client capable of local forwarding and leave the
forward active while testing. Device access and stock kitshn are checked in
NORA-3 and NORA-4.

For an authorized operator, the disposable account's password is held in a
mode-0600 file at `/home/agent/nor-k1/test-password`. Copy the file over SSH
into a private directory, use it directly on the test device, and remove the
local copy after sign-in. Keep its contents out of terminal output, issue
comments, and Git. The account is limited to the isolated K1 instance.

## Prepare and start

Use Linux amd64, Bash, GNU tar, util-linux, OpenSSL, curl, Python 3, and
`crane` v0.20.6 on PATH. The runner and `kitchen` must allow unprivileged
user and mount namespaces. The launcher uses a private PID and mount namespace,
runs as the invoking host user, and binds nginx to loopback. It configures
the packaged nginx at runtime. Tandoor and its REST API are stock.

For the local startup, restart, and restore drill, run
`TMPDIR=/home/paperclip/agent-tmp scripts/nor/k1-drill`. It creates a unique
scratch directory, uses local ports 19429 and 19430, and cleans up after itself.

To prepare a fresh managed installation, from the issue branch run:

```bash
ssh kitchen 'mkdir -m 700 /home/agent/nor-k1 && mkdir -m 700 /home/agent/nor-k1/bin'
scp scripts/nor/k1-{prepare,start,smoke.py} scripts/nor/nor-k1.service \
  "$(command -v crane)" kitchen:/home/agent/nor-k1/bin/
ssh kitchen
```

On `kitchen`:

```bash
base=/home/agent/nor-k1
export PATH="$base/bin:$PATH"
k1-prepare "$base/live"
sudo install -m 644 "$base/bin/nor-k1.service" /etc/systemd/system/nor-k1.service
sudo systemctl daemon-reload
sudo systemctl enable --now nor-k1.service
curl --fail http://127.0.0.1:19429/setup/ -o /dev/null
```

Wait for HTTP 200 on a fresh setup before creating the account. Run the
following once from the authorized SSH session.

```bash
umask 077
test ! -e "$base/test-password" &&
  openssl rand -hex 24 > "$base/test-password" &&
  python3 "$base/bin/k1-smoke.py" enroll http://127.0.0.1:19429 "$base/test-password"
```

After bootstrap, check `/accounts/login/`. The upstream setup view returns
HTTP 500 when revisited after enrollment due to a missing `account_login`
URL name. Normal browser sign-in uses the stock allauth login endpoint.

The service stores its SQLite database, media, and Django signing key under
`$base/live/state`. The systemd unit starts after host reboot. Inspect only
this unit with `sudo journalctl -u nor-k1.service`.

## Coordinated restart and backup

Agree a quiet window with Picasso in NORA-3 or NORA-4. Finish recipe edits
before the window and record the IDs or titles to reopen afterward.
`sudo systemctl restart nor-k1.service` reuses the same state directory.
Wait for `/accounts/login/` to return 200, sign in again, reopen the recipes
and their images, then notify Picasso that the window is over.

Take a cold backup before a change that might affect data. Use this Bash
subshell on `kitchen` during the agreed window. The EXIT trap restarts the
service if the backup fails. Archives contain the signing key and recipe
data and belong in the private directory created below.

```bash
(
  set -euo pipefail
  umask 077
  base=/home/agent/nor-k1
  mkdir -p "$base/backups"
  pending=$(mktemp "$base/backups/k1.XXXXXXXX")
  trap 'rm -f -- "$pending"; sudo systemctl start nor-k1.service' EXIT
  sudo systemctl stop nor-k1.service
  tar -czf "$pending" -C "$base/live/state" db.sqlite3 media secret-key
  tar -tzf "$pending" >/dev/null
  mv -- "$pending" "$pending.tar.gz"
)
```

## Restore and clean up

Use a second prepared directory and a free port. For a managed archive,
copy it over SSH into mode-0700 scratch before using it locally. Restore only
from the trusted cold backup into the fresh directory.

```bash
scripts/nor/k1-prepare "$restore"
tar -xzf "$archive" -C "$restore/state"
scripts/nor/k1-start "$restore" 19430
```

In a second terminal, sign in with the source test account and confirm that
the saved recipe opens and its image loads. For the drill fixture,
`scripts/nor/k1-smoke.py verify` compares the recipe ID, yield, and image
SHA-256 with the evidence captured on the source. Stop the disposable
launcher with Ctrl-C and remove its scratch directory and backup copy.

After both dependent checks finish, retire the managed service with
`sudo systemctl disable --now nor-k1.service`, remove only
`/etc/systemd/system/nor-k1.service`, and run `sudo systemctl daemon-reload`.
Retain the agreed backup privately, then remove the retired
`/home/agent/nor-k1` instance directory when its test data is no longer needed.

## Check results

- Fresh local database migrations, stock browser login, recipe creation,
  and image upload succeeded on December 16, 2026.
- Restoring the cold archive into a second local root and state directory
  recovered the recipe and the exact image bytes. The image SHA-256 was
  `1d60801ef40f6dbaf512e0a6b66238170fda08305afecd1cf9df0aa30ba4c419`.
- The managed instance uses a distinct test account and state directory.
  Recipe 1 is the recovery fixture.
  After a systemd restart, a fresh sign-in returned the same recipe and image
  hash. Sign-in and fixture retrieval also worked through the SSH forward. The service was active
  and enabled, and the original listener on 10.0.30.141:3001 was still present.
