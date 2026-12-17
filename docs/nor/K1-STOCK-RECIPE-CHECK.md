# K1 stock recipe entry and scaling check (NORA-3)

Target: stock Tandoor 2.7.9 on `kitchen` (CT 3041, PostgreSQL), reached over the
SSH forward in `K1-BASELINE.md`. Account `k1-tester`. Run date 2026-12-17.

## What was and was not tested

| Check | Status |
|---|---|
| Playwright, Chromium headless, Pixel 7 emulation (412x915, touch), locale `nb-NO`, timezone Europe/Oslo | Done, results below |
| Handset access (operator, reported on NORA-3) | Done: iPhone 17 Pro Max, Chrome, English, over the private HTTPS route `https://kitchen.northowned.no/`. Recipe list showed K1 Kanttilfeller, K1 Kraftkjøtt, K1 Middag and K1 Restore Check. |
| Manual save, stock (2 liter, `1 kg bein`, `2 liter vann`) | **Waived by Thomas (NORA-1).** Not performed on a handset. The operator saved "Test 1" (recipe 5: servings 2, no label, `2 kg kjøtt`), which is not this example. Playwright covers this recipe. |
| Manual save, dinner (20 porsjoner, `5 kg kjøtt`, `1 kg løk`) | **Waived by Thomas (NORA-1).** Not performed on a handset. Playwright covers this recipe. |
| Handset scaling, reset and reload amounts (1.5 kg bein, 4 kg kjøtt, resets) | **Waived by Thomas (NORA-1).** Operator said scaling "seems to work fine"; no amounts were reported. |
| Handset repeat after coordinated restart | **Waived by Thomas (NORA-1).** The 20/20 Playwright runs before and after the restart are accepted instead. |
| Stock kitshn v2.1.6 reads recipes 2 and 3 (NORA-4) | Done, see "Stock kitshn check (NORA-4)". |

Decision (Thomas, NORA-1): the operator's iPhone save of "Test 1" satisfies handset access; the remaining manual handset checks are waived; the 20/20 Playwright runs before and after the restart are accepted. The waived rows were not performed, and the Playwright rows are emulation, not handset measurements. Details in "Operator handset evidence".

The recipes were saved through the stock Vue UI (edit form, bulk ingredient
paste, save button) by the Playwright script, not through the API.

## Recipes (left in place for NORA-4 / kitshn)

| id | name | yield | label | ingredients |
|---|---|---|---|---|
| 2 | K1 Kraftkjøtt | 2 | liter | 1 kg bein, 2 liter vann |
| 3 | K1 Middag | 20 | porsjoner | 5 kg kjøtt, 1 kg løk |
| 4 | K1 Kanttilfeller | 2 (entered as `2,5`) | liter | see edge cases |

The stock yield (2 liter) is the recipe's servings value; the starting water
(2 liter) is an ordinary ingredient. They are separate fields, but the stock
UI scales both by the same factor.

## Results (Playwright, `tests/nor/k1-stock-recipes.mjs`)

Re-run 2026-12-17 after review: the script now asserts the exact amount in the
ingredient row for the food (row text such as `1.5 kg bein`, parsed as a number,
not a regex over the whole page). The row must match amount, unit and food
together (`tests/nor/k1-row.mjs`, no numeric-only fallback), so `1 g bein` and
`2,1 kg bein` both fail when `1 kg bein` is expected; this is covered by
`node --test tests/nor/k1-row.test.mjs`) and
reads the persisted ingredient amount and unit from `/api/recipe/<id>/` at every
step (base, scaled, after reload, after reset). Phase `verify` before and after
`sudo systemctl restart nor-k1.service`: 20 of 20 checks passed each time.

| Run | Matcher revision | Result |
|---|---|---|
| before restart | `ec3e41da7` (looser, numeric fallback) | 20/20 |
| after restart | `ec3e41da7` (looser) | 20/20 |
| before restart | `8f827c219` (strict amount+unit+food) | 20/20 |
| after restart (`nor-k1.service` restarted, login page HTTP 200) | `8f827c219` (strict) | 20/20 |
Displayed scaled amounts use a decimal point (`1.5 kg bein`); API amounts stay
1 kg and 5 kg throughout. Recipes 2 and 3 are left unchanged for NORA-4.

- Stock (scaled row `1.5 kg bein`, API amount 1 kg throughout): base shows 1 kg bein; scaling 2 to 3 liter shows `1.5 kg bein` (decimal point in the displayed row); reload
  returns to 1 kg; scaler reset returns to 1 kg; stored servings 2 / "liter".
- Dinner: base 5 kg kjøtt; 20 to 16 porsjoner shows 4 kg kjøtt; reload and reset
  return to 5 kg; stored servings 20 / "porsjoner".
- Scaling is client-side only: nothing in the database changes.

## Edge cases and failures

Input in recipe "K1 Kanttilfeller", servings typed as `2,5`:

| Input | Stored | Outcome |
|---|---|---|
| servings `2,5` (comma decimal) | 2 | **Fails silently**: truncated to integer |
| servings 2.5 / 0.5 / `2,5` via REST PATCH | rejected, HTTP 400 "A valid integer is required." | **Failure**: fractional yields are not supported by stock (`Recipe.servings` is an `IntegerField`) |
| `1,5 kg bein` | 1.5 kg bein | OK, comma decimal parsed |
| `2.5 dl vann` | 2.5 dl vann | OK |
| `salt` (no amount) | amount 0, food salt, `no_amount` false | Works, but amount is 0 not flagged "no amount" |
| `en neve persille` (prose) | food "en neve persille", amount 0 | Prose becomes the food name, not a quantity |
| `ca. 1 ts pepper` | 1 ts, food "ca. pepper" | Parsed amount; "ca." pollutes the food name |
| `1/2 løk` | 0.5, food løk | OK |

Other observations:

- `RecipeView.vue` clamps the base servings with `Math.max(servings, 1)` in the
  scale factor, so a yield below 1 would not scale as expected (not
  reproducible while the field is integer-only).
- Decision (Store Høvding, review of PR #15): K1 keeps integer yields and the
  stock scaler and API unchanged. Whole metric units are the exact option for
  fractional yields: 2,5 liter is entered as `2500` with label `ml`. In K2 the
  chat/import flow should offer that whole-unit conversion for confirmation and
  keep decimal ingredient quantities as they are.

## Operator handset evidence

Source: answers from the handset operator on NORA-3, not measured by the agent.

- Device: iPhone 17 Pro Max. Browser: Chrome. Language: English. Route: private HTTPS, `https://kitchen.northowned.no/`.
- Recipe list loaded on the handset with the four existing recipes named above.
- The operator created one recipe by hand, "Test 1", and said scaling seems to work fine. No exact amounts were reported.

Persisted state of "Test 1", read afterwards with the `k1-tester` account through the read-only recipe API (no edits made):

| id | name | servings | yield label | ingredients |
|---|---|---|---|---|
| 5 | Test 1 | 2 | (empty) | 2 kg kjøtt |

This is not the specified stock example (2 liter, `1 kg bein`, `2 liter vann`), so it does not by itself confirm the 2 to 3 liter, 1.5 kg bein scaling. It does show that a handset save with a numeric yield and a metric ingredient persisted.

Not verified from a handset (waived by Thomas in NORA-1, see the status table):

- The second manual recipe (20 porsjoner, 5 kg kjøtt, 1 kg løk).
- Exact amounts for scaling, reset and reload on either recipe (1.5 kg bein, 4 kg kjøtt and the reset values).
- Repeat after a coordinated `nor-k1.service` restart.
- Locale: the handset used English, so Norwegian comma-decimal input on the handset is untested; only the Playwright `nb-NO` run covers it.

The separate 20/20 Playwright runs above are emulation and are unchanged (accepted by Thomas). Recipes 2 and 3 were not touched.

## Phone checklist (to run on a real device)

Status: **waived** by Thomas in NORA-1 except the iPhone access and "Test 1" save already recorded above. Kept as a repeatable procedure; nothing below was run on a handset.

1. Open `https://kitchen.northowned.no/` (private HTTPS route, needs a Tailscale-connected handset) and sign in as `k1-tester`; record device, browser and locale. Fallback without Tailscale: forward 127.0.0.1:19429 to `kitchen` over SSH.
2. Create and save both recipes by hand on the handset (do not use the Playwright fixtures and do not edit recipes 2 and 3; they stay for NORA-4). Use distinct names: "K1 Telefon Kraftkjøtt" with servings 2, label `liter`, ingredients `1 kg bein` and `2 liter vann`; "K1 Telefon Middag" with servings 20, label `porsjoner`, ingredients `5 kg kjøtt` and `1 kg løk`. Record the new recipe ids.
3. Open each handset recipe, reload. Scale 2 to 3 liter: the row shows `1.5 kg bein` (decimal point; typing `1,5` as input is also accepted). Reset: `1 kg bein`. Scale 20 to 16: `4 kg kjøtt`; reset: `5 kg kjøtt`.
4. Reload and confirm 2 liter / 1 kg and 20 porsjoner / 5 kg.
5. Coordinated restart (`ssh kitchen sudo systemctl restart nor-k1.service`), sign in again and repeat steps 3 and 4.

## Stock kitshn check (NORA-4)

Date 2026-12-17. Client: unmodified kitshn **v2.1.6**, Linux x86_64 AppImage from
`https://github.com/kitshn-app/kitshn/releases/tag/v2.1.6`, desktop build (Compose, Skiko
software renderer), not a phone. Host: `hub` (CT 3040, Debian 13) with Xvfb 1280x900 and openbox,
driven with xdotool. Server: stock Tandoor 2.7.9 on `kitchen`, account `k1-tester`, instance URL
`http://127.0.0.1:19429` through an SSH tunnel (`hub` cannot reach `kitchen:19429` directly and
this run had no Tailscale route to `kitchen.northowned.no`). No kitshn settings or code were changed.
Android and iOS builds were not run (no emulator available), so those clients remain untested.

Result: kitshn signed in ("Welcome k1-tester"), listed the five recipes and opened both baseline recipes. **No failures.**

| Recipe | Title | Yield shown | Ingredient rows shown |
|---|---|---|---|
| 2 | K1 Kraftkjøtt | `2 liter` | `1 kg bein`, `2 liter vann` |
| 3 | K1 Middag | `20 porsjoner` | `5 kg kjøtt`, `1 kg løk` |

Client-side scaling (nothing saved, recipes not edited):

| Recipe | Action | Yield | Rows |
|---|---|---|---|
| 2 | + once | `3 liter` | `1 ½ kg bein`, `3 liter vann` |
| 3 | - four times | `16 porsjoner` | `4 kg kjøtt`, `⅘ kg løk` |

Observations: the custom yield label (`liter`, `porsjoner`) is shown next to the number, as in the Tandoor web UI. kitshn renders
fractions as vulgar fractions (`1 ½`, `⅘`) rather than the decimal point seen in the web UI, so `1.5 kg` appears as `1 ½ kg`.
The home list showed the recipes without images; this is expected, none have one. Screenshots (no credentials visible) are in `docs/nor/evidence/`:
`kitshn-k1-kraftkjott.png`, `kitshn-k1-kraftkjott-3liter.png`, `kitshn-k1-middag.png`, `kitshn-k1-middag-16.png`.

Reproduce: download the AppImage, `--appimage-extract`, run `squashfs-root/AppRun` with `SKIKO_RENDER_API=SOFTWARE_FAST` on a display
(Xvfb works; needs `libgl1-mesa-dri libglx-mesa0 libgl1 libegl1 libgtk-3-0 libxtst6 libasound2t64`), open the login page, enter the instance URL,
`k1-tester` and its password, then open the two recipes and use the +/- buttons. The password stays in a private file and is not in this repo.
The temporary client files and password copy on `hub` were removed after the run (the AppImage remains in `~/kitshn` on `hub`).

## Reproducing

```bash
K1_PASSWORD_FILE=<private file> node tests/nor/k1-stock-recipes.mjs create report.json
# after restarting nor-k1.service:
K1_PASSWORD_FILE=<private file> node tests/nor/k1-stock-recipes.mjs verify report.json
node --test tests/nor/k1-row.test.mjs   # row matcher self-test, no server needed
```

Needs the `playwright` package and a Chromium that can start (system libraries
`libnspr4`, `libnss3`, a font and a fontconfig file; on the agent runner these
were unpacked privately and used through `LD_LIBRARY_PATH` / `FONTCONFIG_FILE`).
