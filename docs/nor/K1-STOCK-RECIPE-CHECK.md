# K1 stock recipe entry and scaling check (NORA-3)

Target: stock Tandoor 2.7.9 on `kitchen` (CT 3041, PostgreSQL), reached over the
SSH forward in `K1-BASELINE.md`. Account `k1-tester`. Run date 2026-12-17.

## What was and was not tested

| Check | Status |
|---|---|
| Playwright, Chromium headless, Pixel 7 emulation (412x915, touch), locale `nb-NO`, timezone Europe/Oslo | Done, results below |
| Actual physical phone (device, browser, locale) | **Not done. Blocked: no authorised handset is available to the agent runner** (reported on NORA-3). Thomas or an operator must run the "Phone checklist" below and record device, browser and locale here. |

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
not a regex over the whole page, so `2,1 kg` cannot be misread as `1 kg`) and
reads the persisted ingredient amount and unit from `/api/recipe/<id>/` at every
step (base, scaled, after reload, after reset). Phase `verify` before and after
`sudo systemctl restart nor-k1.service`: 20 of 20 checks passed each time.
Displayed scaled amounts use a decimal point (`1.5 kg bein`); API amounts stay
1 kg and 5 kg throughout. Recipes 2 and 3 are left unchanged for NORA-4.

- Stock (scaled row `1.5 kg bein`, API amount 1 kg throughout): base shows 1 kg bein; scaling 2 to 3 liter shows 1,5 kg bein; reload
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

## Phone checklist (to run on a real device)

1. Forward 127.0.0.1:19429 to `kitchen` and sign in as `k1-tester`; note device, browser, locale.
2. Open recipes 2 and 3. Scale 2 to 3 liter (expect 1,5 kg bein) and reset; 20 to 16 (expect 4 kg kjøtt) and reset.
3. Reload; confirm 2 liter / 1 kg and 20 porsjoner / 5 kg.

## Reproducing

```bash
K1_PASSWORD_FILE=<private file> node tests/nor/k1-stock-recipes.mjs create report.json
# after restarting nor-k1.service:
K1_PASSWORD_FILE=<private file> node tests/nor/k1-stock-recipes.mjs verify report.json
```

Needs the `playwright` package and a Chromium that can start (system libraries
`libnspr4`, `libnss3`, a font and a fontconfig file; on the agent runner these
were unpacked privately and used through `LD_LIBRARY_PATH` / `FONTCONFIG_FILE`).
