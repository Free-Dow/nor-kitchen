# K2 staging deployment and verification

K2 runs on kitchen (CT 3041) in the existing private Tandoor 2.7.9
installation. It reuses PostgreSQL, media, the signing key, the test
account, the systemd service and the existing private route from
[K1](K1-BASELINE.md). The release adds the Django plugin and replaces
the stock Vue bundle with a build that includes the chat menu entry.

## Deploy

Use a clean checkout of the reviewed release commit, Node 22 or newer,
Yarn or Corepack, and the existing SSH alias for kitchen. Agree on a
short quiet window for the restart. Build and send the bundle from the
checkout root.

```bash
set -euo pipefail
revision=$(git rev-parse HEAD)
stage=$(mktemp -d "${TMPDIR:?Set TMPDIR to disk-backed scratch}/k2-release.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
scripts/nor/k2-build-frontend
git archive "$revision" recipes/plugins/nor_kitchen | tar -xf - -C "$stage"
mkdir -p "$stage/cookbook/static"
cp -a cookbook/static/vue3 "$stage/cookbook/static/vue3"
tar -czf "$stage/k2.tar.gz" -C "$stage" recipes cookbook
scp scripts/nor/k2-stage "$stage/k2.tar.gz" kitchen:nor-k1/
ssh kitchen "~/nor-k1/k2-stage ~/nor-k1/k2.tar.gz $revision"
ssh kitchen 'rm -- ~/nor-k1/k2.tar.gz ~/nor-k1/k2-stage'
```

The deployment script takes a private cold database dump and saves the
previous plugin and frontend. It prints the backup path. It applies
migrations, verifies Django can resolve the plugin route and restarts the
service. The existing boot script collects the new static assets. Check
login, an existing native recipe and the Recipe chat menu after restart.

For a code rollback, stop `nor-k1.service` and replace the deployed
`rootfs/opt/recipes/cookbook/static/vue3` and
`rootfs/opt/recipes/recipes/plugins/nor_kitchen` inside
`/home/agent/nor-k1/live` with `vue3` and `nor_kitchen` from the
reported backup. For a K1 backup, leave the plugin directory absent.
Start `nor-k1.service` and repeat the login and native recipe checks.
Startup failure during deployment triggers the same file rollback.
Leave the additive K2 migrations and tables in place so a rollback
preserves any drafts. Use the K1 disposable-database recovery procedure
if a database restore is needed.

## Evidence from CT 3041

On 2026-12-17 the deployment used release `bbea6649b723`. Both
`nor_kitchen` migrations applied and Django resolved `/nor/` to the plugin.
The service restarted and returned HTTP 200 on the login endpoint.
`k1-smoke.py verify` authenticated in a new session and read native
recipe 1 and its matching image through the stock REST API. The built
Vue entry bundle returned HTTP 200. Playwright Chromium with Pixel 7
emulation, locale `nb-NO` and timezone Europe/Oslo, connected over the
SSH loopback forward. Anonymous `/nor/` redirected to login. After fresh
sign-in, Recipe chat opened from the phone menu, displayed the missing
provider message and kept Save disabled. The same session read stock
recipe 2 (`K1 Kraftkjøtt`) through `/api/recipe/2/`.

The staging database had zero AI provider entries after deployment.
The real-provider conversation, two refinements, explicit save, fresh
login and reopening that newly created recipe, second-user staging
draft check, and stock kitshn read of the same recipe are pending an
existing approved provider binding. The K1 stock kitshn evidence covers
Linux x86_64 AppImage v2.1.6 on CT 3040 with Xvfb over the SSH forward.
Android, iOS, and a K2 recipe in kitshn remain unverified.

The [scripted model drill](K2-MOBILE-CHAT.md) passed locally, including
the two scripted rounds, one native save and reopening in Tandoor.
[NORA-11’s PostgreSQL test run](https://github.com/Free-Dow/nor-kitchen/pull/22)
covered owner and active-space isolation for draft reads, updates and
saves. Use the
scripted drill for regression checks and the recipe below for staging
acceptance once the approved provider is available.

## Real-provider acceptance

Use a Tandoor admin to verify the approved provider is configured
server-side and selectable in the test space. Enable AI in that space
and verify its credit settings. Keep provider credentials out of test
captures and issue comments.

1. In Chromium with Pixel 7 emulation, sign in and open Recipe chat from
   the Tandoor menu. Describe a 2-litre stock with bones and salt to taste.
   Refine the same draft twice, for example by updating the bone amount
   and then adding a timed instruction. After each turn, record the
   revision, preview and any clarifying questions.
2. Before saving, use a separate browser context with another account
   in the same space. Record HTTP 404 for draft read, update and save,
   using that account's own CSRF token and the current draft ID. Confirm
   the owner's draft revision is unchanged.
3. Save once through the button. Record the native recipe ID and verify
   it appears once in the recipe list. In a fresh browser context,
   sign in and open the native recipe. Compare the title, yield,
   ingredients, instruction order and notes with the approved preview
   and with `GET /api/recipe/<id>/`.
4. Follow the desktop kitshn procedure in the
   [K1 stock recipe check](K1-STOCK-RECIPE-CHECK.md#stock-kitshn-check-nora-4).
   Open the same recipe in the unmodified client. Record the client
   version and platform, visible yield and ingredient amounts, and
   gaps. Capture only evidence that contains no credentials.
