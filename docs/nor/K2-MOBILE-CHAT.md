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

## Tests

`scripts/nor/k2-chat-drill` (CI job `mobile-chat`) starts the pinned image with a scripted model
(`tests/nor/k2-chat-server.py`), then drives Chromium with Pixel 7 emulation (`tests/nor/k2-chat-e2e.mjs`):
anonymous redirect, two refinement rounds on one draft, a provider failure, a recoverable save failure, one
saved recipe checked through `/api/recipe/`, and opening it in Tandoor. Page unit tests are in
`recipes/plugins/nor_kitchen/tests.py` (`ChatPageTests`).
Locally: `K2_PLAYWRIGHT_DIR=<dir with node_modules/playwright> K1_PG_BINDIR=<pg bin> TMPDIR=<disk> scripts/nor/k2-chat-drill`.

## Gaps

- The Tandoor navigation item is built into the frontend bundle by `yarn build`; CI exercises the page at `/nor/`
  directly, and the compiled bundle was checked locally to contain the entry, but no browser click-through of the
  menu is automated because the pinned image's prebuilt frontend lacks the plugin.
- No real-provider check (staging, NORA-13). No handset test (waived by NORA-1).
