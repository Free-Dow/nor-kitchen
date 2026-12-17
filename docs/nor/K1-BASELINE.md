# K1 Tandoor baseline and recovery

The stock Tandoor tag is `2.7.9`, commit
`0a5756b9e3eb01ac2d17000caa4a815802da9067`. The official OCI image
`ghcr.io/tandoorrecipes/recipes` is pinned by digest in
`scripts/nor/k1-prepare`. Its revision label matches that commit.
The image supplies the built Vue assets and Python dependencies.

## Phone and HTTPS access

Connect the phone to Tailscale and open <https://kitchen.northowned.no/>.
Use this URL for the browser checks in NORA-3 and the stock kitshn check
in NORA-4.

- Caddy (CT 4030, `10.1.1.130`) proxies this site to
  `10.0.30.141:19429` inside the existing `*.northowned.no` block.
  The block binds to Tailscale at `100.93.57.96` and uses the GoDaddy DNS
  certificate configuration. The pre-change Caddyfile backup is
  `/etc/caddy/Caddyfile.bak-20261217-kitchen`.
- On kitchen (CT 3041), nginx listens on loopback and on
  `10.0.30.141:19429` for the managed service. The launcher allows
  `kitchen.northowned.no` in `ALLOWED_HOSTS` and trusts
  `https://kitchen.northowned.no` in `CSRF_TRUSTED_ORIGINS`. Both host
  launchers, `k1-start` and `k1-start.pg`, are under
  `/home/agent/nor-k1/bin`. Their backups use the suffix `.bak-20261217`.
- On kitchen, `/etc/nftables.d/nor-k1.nft` is included by
  `/etc/nftables.conf`. It permits TCP 19429 from loopback and Caddy
  (`10.1.1.130`) and drops other traffic to that port. The pre-change
  firewall backup is `/etc/nftables.conf.bak-20261217`.

Thomas's operator verified that the login page loaded and its form POST
passed CSRF validation over Tailscale on December 17, 2026. Port 19429
and Caddy's LAN address were unreachable from 3030. Route Caddy and
firewall changes through Thomas.

## SSH access

The managed service runs on `kitchen` (CT 3041) and also listens on
`127.0.0.1:19429`. On an authorized test device with SSH access to
`kitchen`, forward a local loopback port and open
`http://127.0.0.1:19429/` in the browser or kitshn.

```bash
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:19429:127.0.0.1:19429 kitchen
```

For an authorized operator, the disposable account's password is held in a
mode-0600 file at `/home/agent/nor-k1/test-password`. Copy the file over SSH
into a private directory, use it directly on the test device, and remove the
local copy after sign-in. Keep its contents out of terminal output, issue
comments, and Git. The account is limited to the isolated K1 instance.

## PostgreSQL placement

On 3020, a read-only query of `pg_roles` for `current_user` reported
`rolcreatedb=false`, `rolcreaterole=true`, and `rolsuper=false` for
`hub_admin`. Provisioning requires both privileges. K1 uses PostgreSQL 17
on kitchen with a dedicated `nor_k1_live` database and `nor_k1` login.
PostgreSQL listens on loopback and uses SCRAM for the application's TCP
connection. Existing databases and roles on 3020 were untouched.

## Prepare and start

Use Linux amd64, Bash, GNU tar, util-linux, iproute2, OpenSSL, curl,
Python 3, PostgreSQL client tools, and `crane` v0.20.6 on PATH. The runner
and `kitchen` must allow unprivileged user and mount namespaces. The launcher
uses private PID and mount namespaces and runs as the invoking host user.
It configures the packaged nginx at runtime and binds local drills and
disposable restores to loopback. Tandoor and its REST API are stock.

For the local startup, restart, and restore drill, run
`TMPDIR=/home/paperclip/agent-tmp scripts/nor/k1-drill`. It creates a unique
scratch directory, uses local ports 19431–19433 for PostgreSQL and the two web
instances, and cleans up after itself. Install PostgreSQL server binaries
locally or point `K1_PG_BINDIR` at a directory containing `initdb` and
`pg_ctl`.

To prepare a fresh managed installation, from the issue branch run:

```bash
ssh kitchen 'mkdir -m 700 /home/agent/nor-k1 && mkdir -m 700 /home/agent/nor-k1/bin'
scp scripts/nor/k1-{prepare,start,db,smoke.py} scripts/nor/nor-k1.service \
  "$(command -v crane)" kitchen:/home/agent/nor-k1/bin/
ssh kitchen
```

On `kitchen`:

```bash
base=/home/agent/nor-k1
export PATH="$base/bin:$PATH"
sudo apt-get update
sudo apt-get install -y postgresql
sudo ss -lnt '( sport = :5432 )'  # Verify PostgreSQL listens only on loopback.
umask 077
k1-prepare "$base/live"
openssl rand -hex 32 > "$base/live/state/postgres-password"
printf '%s\n' nor_k1_live > "$base/live/state/postgres-db"
sudo -u postgres createuser nor_k1
{ cat "$base/live/state/postgres-password"; cat "$base/live/state/postgres-password"; } |
    sudo -u postgres psql -v ON_ERROR_STOP=1 -c '\password nor_k1'
sudo -u postgres createdb -O nor_k1 -T template0 -E UTF8 nor_k1_live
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

The service stores its media, database connection files, and Django signing key under
`$base/live/state`. The systemd unit starts after host reboot. Inspect only
this unit with `sudo journalctl -u nor-k1.service`.

## Coordinated restart and backup

Agree a quiet window with Picasso in NORA-3 or NORA-4. Finish recipe edits
before the window and record the IDs or titles to reopen afterward.
`sudo systemctl restart nor-k1.service` reuses the same state directory.
Wait for `/accounts/login/` to return 200, sign in again, reopen the recipes
and their images, then notify Picasso that the window is over.

Take a cold backup during the agreed window. The EXIT trap starts the
service again if the backup fails. The private archive contains the
database dump, media and signing key. Store the test account and database
credentials separately.

```bash
(
  set -euo pipefail
  umask 077
  base=/home/agent/nor-k1
  mkdir -p "$base/backups"
  pending=$(mktemp -d "$base/backups/k1.XXXXXXXX")
  trap 'sudo systemctl start nor-k1.service' EXIT
  sudo systemctl stop nor-k1.service
  "$base/bin/k1-db" "$base/live" dump > "$pending/database.dump"
  tar -czf "$pending/backup.tar.gz" -C "$pending" database.dump \
    -C "$base/live/state" media secret-key
  tar -tzf "$pending/backup.tar.gz" >/dev/null
  rm -- "$pending/database.dump"
)
```

## Restore and clean up

Prepare a second instance on kitchen and a new, disposable database.
Set `archive` to the absolute path of the trusted `backup.tar.gz`
from the previous step and use a free web port.

```bash
umask 077
base=/home/agent/nor-k1
export PATH="$base/bin:$PATH"
restore="$base/restore"
k1-prepare "$restore"
sudo -u postgres createdb -O nor_k1 -T template0 -E UTF8 nor_k1_restore
printf '%s\n' nor_k1_restore > "$restore/state/postgres-db"
install -m 600 "$base/live/state/postgres-password" "$restore/state/postgres-password"
tar -xzf "$archive" -C "$restore/state"
k1-db "$restore" restore < "$restore/state/database.dump"
k1-start "$restore" 19430
```

In a second terminal, sign in with the source test account and confirm that
the saved recipes open and their images load. For the recovery fixture,
`k1-smoke.py verify http://127.0.0.1:19430 "$base/test-password" "$base/evidence.json"`
compares the recipe ID, yield, and image SHA-256 with the source. Stop the
disposable launcher with Ctrl-C, drop only the disposable database with
`sudo -u postgres dropdb nor_k1_restore`, and remove the restore directory
and any copied archive.

After both dependent checks finish, retire the managed service with
`sudo systemctl disable --now nor-k1.service`, remove only
`/etc/systemd/system/nor-k1.service`, and run `sudo systemctl daemon-reload`.
Retain the agreed backup privately, then remove the retired
`/home/agent/nor-k1` instance directory when its test data is no longer needed.

## One-time migration from the SQLite baseline

Use the coordinated quiet window. Before installing the PostgreSQL unit
and launcher, save the running SQLite versions of both. Provision the
role, database and connection files as above using the existing instance
directory. Keep the existing test account, media and signing key.

Stop `nor-k1.service` and archive `db.sqlite3 media secret-key` from the
state directory. Use the new launcher with the `sqlite-dump` command to
write a private `state/cutover.json` fixture. Run the following against
the **new, empty** PostgreSQL database before enabling the new unit.

```bash
"$start" "$live" 19429 sqlite-dump
"$start" "$live" 19429 migrate --noinput
"$start" "$live" 19429 shell -v 0 -c 'from django.core.management import call_command
call_command("flush", interactive=False, inhibit_post_migrate=True)'
"$start" "$live" 19429 shell -v 0 -c 'import json
from django_scopes import scopes_disabled
from django.core.management import call_command
from cookbook.models import Recipe

with scopes_disabled():
    call_command("loaddata", "/state/cutover.json")
    with open("/state/cutover.json") as fixture:
        for row in json.load(fixture):
            if row["model"] == "cookbook.recipe":
                Recipe.objects.filter(pk=row["pk"]).update(
                    updated_at=row["fields"]["updated_at"],
                )
    call_command("dumpdata", use_base_manager=True, output="/state/postgres.json")'
```

Here `start` is the staged launcher and `live` is the existing instance.
The flush clears rows generated during the initial migration so the
fixture can retain the original primary keys. Tandoor signals recalculate
search vectors and touch recipe timestamps during import. The command
restores the original timestamps. Compare `state/postgres.json` with
`state/cutover.json` by model and primary key, ignoring the regenerated
recipe search vectors, then remove both temporary JSON exports. Keep the
cold archive privately. Install the updated launcher and unit, reload
systemd, start the service and check the recipe and image with a fresh
login. On failure before reopening the endpoint for writes, stop the unit,
restore the SQLite launcher and unit, reload systemd and start against the
untouched SQLite database.

## Legacy kitchen service retirement

After verifying login, restart, and PostgreSQL recovery, retire the old
`nor-kitchen.service` on CT 3041 with
`sudo systemctl disable --now nor-kitchen.service`. Check it is inactive
and disabled, and verify that port 3001 is no longer listening. Keep the
legacy files and data for rollback. The rollback command for the old
service is `sudo systemctl enable --now nor-kitchen.service`.

## Check results

- The SQLite baseline first verified stock login, recipe creation, restart
  and a cold restore with byte-identical media on December 16, 2026.
- The PostgreSQL cutover preserved all 386 exported records after restoring
  recipe timestamps and excluding regenerated search vectors from the
  comparison. Login worked before and after restart, including through
  Picasso's existing SSH tunnel.
- On December 16, 2026 UTC, the managed PostgreSQL backup restored to
  `nor_k1_restore`. The restored test account signed in, recipe 1 had the
  original yield, and the image matched the source SHA-256. The disposable
  service and database were cleaned up.
- The legacy `nor-kitchen.service` was then disabled and stopped. Port
  3001 was closed, and the managed Tandoor login, recipe and image checks
  passed again on port 19429. Legacy files were retained for rollback.
