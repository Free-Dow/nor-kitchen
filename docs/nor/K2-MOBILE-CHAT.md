# K2 mobile recipe chat

`/nor/` (Tandoor menu: "Recipe chat") is a single phone-first page. It needs a signed-in session; anonymous
requests go to Tandoor's login. Requests use the active space, so drafts follow the space switcher.

- Model choice: the first AI provider Tandoor lists for the active space (`/api/ai-provider/`); a selector
  appears when there are several. No provider means a message tells the user to ask an admin.
- Conversation: each message is a turn on one draft (`#draft=<id>` in the URL lets a reload resume it).
- Preview: title, original yield and unit (or "ikke oppgitt"), ingredients with the amount or the verbatim
  range / "etter smak" text and notes, ordered instructions, notes, and open questions. All generated text is
  inserted as text, never HTML. Amounts use a decimal comma.
- Save: explicit button, disabled while questions are open or a request runs. It sends the displayed revision.
  A 400 `invalid_draft` shows the server's messages and leaves the draft editable; 409 reloads the newest draft;
  network, 502 and 503 failures keep the draft and the typed message. A retry returns the same recipe.
- UI text is Norwegian; it is not yet routed through Tandoor's translation files.

## Shef

When `/nor/providers/` returns `{"shef":true}` the model selector gains a **Shef** entry (last). Contract:
[K2-DRAFT-API.md](K2-DRAFT-API.md#paperclip-shef). The page uses the same chat, preview and Save/Archive buttons.

- Each message carries a fresh UUID that is kept until the server acknowledges it. A lost response or 502/504
  retries the same body and UUID (up to 6 times, then the message stays in the box for another try); the start
  UUID is the draft ID in `#draft=<id>`, so a reload recovers it.
- While Shef works the last preview stays, Send is disabled and the page polls `GET /nor/drafts/<id>/` every 2 s
  (backoff up to 15 s when the connection drops). Each new `reply_id` is added to the transcript once, as text.
  Polling stops when the work finishes, on New draft and on `pagehide`. `delivery_uncertain` and `reply_timeout`
  keep the draft and poll slowly; after two minutes **Gi opp meldingen** (abandon) appears.
- Save and **Arkiver** send `{revision, reply_id, command}` for the displayed chat reply and replay the identical
  request on a lost response. They are enabled only after a valid reply with no open questions. The link comes from
  `recipe_url` (only `/recipe/<id>` is accepted). `save_failed` needs a new chat turn; `save_uncertain`,
  `invalid_receipt` and `save_unresolved` stop saving on that draft.
- The browser only calls same-origin `/nor/` endpoints; no Paperclip credential or issue URL reaches it.

## Tests

`scripts/nor/k2-chat-drill` (CI job `mobile-chat`) builds the Vue frontend from the checkout
(`scripts/nor/k2-build-frontend`), puts it into the pinned image, starts it with a scripted model
(`tests/nor/k2-chat-server.py`), then drives Chromium with Pixel 7 emulation (`tests/nor/k2-chat-e2e.mjs`):
anonymous redirect (separate check), sign-in, a normal Tandoor page, click "Recipe chat" in the menu,
two refinement rounds on one draft, a provider failure, a recoverable save failure, one saved recipe checked
through `/api/recipe/`, opening it in Tandoor, and delayed-response checks that New draft is blocked while a
turn or save is pending. It then drives Shef against an in-browser mock of the documented snapshot contract:
pending then reply, two refinements (one with a lost response replayed under the same UUID), a reload mid-turn, one
save with a lost response, the native recipe link, and polling stopping. Any 5xx on a Shef send keeps the request UUID and draft and replays them (the server may have committed the turn before the 500); a back/forward-cache restore (`pageshow` persisted) reloads the selected draft and resumes polling. Page unit tests are in `recipes/plugins/nor_kitchen/tests.py` (`ChatPageTests`).
Locally: `K2_PLAYWRIGHT_DIR=<dir with node_modules/playwright> K1_PG_BINDIR=<pg bin> TMPDIR=<disk> scripts/nor/k2-chat-drill`
(needs node 22+ and yarn or corepack; the plugin is taken from the committed HEAD, so commit first).

## Shipping the menu entry

The entry lives in the Vue frontend (`vue3/src/plugins/nor_kitchen/plugin.ts`), so the stock image's prebuilt
frontend does not have it. To deploy: run `scripts/nor/k2-build-frontend` (yarn install, yarn build, checks the
entry is in the bundle), copy `cookbook/static/vue3` over `/opt/recipes/cookbook/static/vue3` in the image or
container (for a Docker build: replace the vue3 build stage output with this directory), then run
`manage.py collectstatic --noinput` and restart. The NOR plugin Django app is shipped the same way
(`recipes/plugins/nor_kitchen`).

## Race handling

New draft is disabled (and ignored) while a turn, a save or the restore of a draft on load is pending, so a
late response can only land on the draft that started it.

## Gaps

- Shef is mocked in the browser; the real relay and Shef are checked in staging (NORA-13/NORA-16).
- No real-provider check (staging, NORA-13). No handset test (waived by NORA-1).
- UI text is Norwegian only.
