// NORA-12 / K2: phone-viewport conversation, two refinement rounds and an explicit save.
// Usage: K2_URL=http://127.0.0.1:19440 K2_PASSWORD_FILE=... node k2-chat-e2e.mjs [shots-dir]
// Needs the `playwright` package and a Chromium it can start. The model is scripted
// server-side by k2-chat-server.py; nothing here calls a real provider.
import { chromium, devices } from 'playwright';
import fs from 'fs';
import assert from 'node:assert/strict';

const base = process.env.K2_URL || 'http://127.0.0.1:19440';
const pw = fs.readFileSync(process.env.K2_PASSWORD_FILE, 'utf8').trim();
const shots = process.argv[2];

const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['Pixel 7'], locale: 'nb-NO', timezoneId: 'Europe/Oslo', baseURL: base });
const p = await ctx.newPage();
const errors = [];
// Only errors from the NOR page count; stock Tandoor pages have their own console noise.
p.on('pageerror', (e) => { if (new URL(p.url()).pathname === '/nor/') errors.push(String(e)); });
const shot = async (n) => { if (shots) await p.screenshot({ path: `${shots}/${n}.png`, fullPage: true }); };
const step = (n) => console.log(`PASS ${n}`);
const text = (sel) => p.locator(sel).innerText();

try {
  // Anonymous users go to login and are not shown the chat.
  await p.goto('/nor/');
  assert.ok(p.url().includes('/account/login'), `anonymous user should be sent to login, got ${p.url()}`);
  step('anonymous /nor/ redirects to login');

  await p.locator('input[type=text]').fill('k2-cook');
  await p.locator('input[type=password]').fill(pw);
  await p.locator('button:has-text("LOGIN")').click();
  await p.waitForURL((u) => !u.pathname.includes('/account/login'), { timeout: 15000 });

  // Enter through the frontend built from this checkout: a normal Tandoor page, then the menu entry.
  await p.goto('/search');
  await p.waitForLoadState('networkidle');   // let the app finish its start-up redirects before opening the menu
  await p.locator('.v-bottom-navigation .v-btn').last().click();   // the "more" menu on a phone
  const entry = p.locator('a[href="/nor/"]:visible').first();
  await entry.waitFor({ timeout: 30000 });
  assert.match(await entry.innerText(), /Recipe chat|Oppskriftschat/, 'menu entry label');
  await Promise.all([p.waitForURL((u) => u.pathname === '/nor/', { timeout: 15000 }), entry.click()]);
  await p.waitForSelector('#composer');
  await p.waitForFunction(() => document.getElementById('provider').options.length > 0);   // providers load asynchronously
  assert.equal(new URL(p.url()).pathname, '/nor/');
  assert.ok(p.viewportSize().width < 500, 'phone viewport');
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, 'no horizontal overflow');
  step('Recipe chat opens from the Tandoor menu on a phone viewport');

  // Round 1: yield is unknown, a range and a to-taste seasoning are present, one amount is missing.
  await p.locator('#message').fill('Kraft med 1–2 kg bein, løk og salt etter smak. Start med 4 liter vann.');
  await p.locator('#send').click();
  await p.waitForSelector('#preview:not([hidden])');
  assert.equal(await text('#p-title'), 'Kraft');
  assert.match(await text('#p-yield'), /ikke oppgitt/);
  const ing1 = await text('#p-ingredients');
  assert.match(ing1, /1–2 kg\s+bein/, 'range kept as written');
  assert.match(ing1, /etter smak\s+salt/);
  assert.match(ing1, /Smak til på slutten/, 'seasoning note visible');
  assert.match(await text('#p-instructions'), /Brun beina[\s\S]*småkoke i 2 timer/);
  assert.match(await text('#p-notes'), /4 liter vann/);
  assert.equal(await p.locator('#p-questions').isVisible(), true, 'questions shown');
  assert.match(await text('#p-question-list'), /løk/);
  assert.match(await text('#p-question-list'), /unit/);
  assert.equal(await p.locator('#save').isDisabled(), true, 'cannot save with open questions');
  const draftHash = await p.evaluate(() => location.hash);
  assert.match(draftHash, /^#draft=/);
  await shot('1-round-one');
  step('round 1: yield question, range, seasoning note, save disabled');

  // A model outage keeps the draft and the typed message.
  let failNext = true;
  await p.route('**/nor/drafts/*/', async (route) => {
    if (failNext && route.request().method() === 'POST') {
      failNext = false;
      return route.fulfill({ status: 502, contentType: 'application/json', body: '{"error":"provider_failed"}' });
    }
    return route.continue();
  });
  await p.locator('#message').fill('Det blir 2,5 liter, og 2 løk.');
  await p.locator('#send').click();
  await p.waitForSelector('#status.error');
  assert.match(await text('#status'), /prøv igjen/);
  assert.equal(await p.locator('#message').inputValue(), 'Det blir 2,5 liter, og 2 løk.', 'message kept after failure');
  assert.equal(await text('#p-title'), 'Kraft', 'draft kept after failure');
  step('provider failure keeps draft and message');

  // Round 2 on the same draft.
  await p.locator('#send').click();
  await p.waitForFunction(() => document.getElementById('p-questions').hidden);
  assert.equal(await p.evaluate(() => location.hash), draftHash, 'same draft');
  assert.match(await text('#p-yield'), /Gir 2500 ml/);
  assert.match(await text('#p-ingredients'), /2 stk\s+løk/);
  assert.match(await text('#p-ingredients'), /1–2 kg\s+bein/, 'range still preserved');
  assert.equal(await p.locator('#save').isDisabled(), false);
  assert.match(await text('#p-revision'), /versjon 2/);
  await shot('2-round-two');
  step('round 2 refines the same draft; questions resolved');

  // A recoverable save failure keeps the draft; the retry saves exactly one recipe.
  let failSave = true;
  await p.route('**/nor/drafts/*/save/', async (route) => {
    if (failSave) {
      failSave = false;
      return route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ error: 'invalid_draft', details: { yield_unit: ['Too long.'] } }) });
    }
    return route.continue();
  });
  await p.locator('#save').click();
  await p.waitForSelector('#status.error');
  assert.match(await text('#status'), /yield_unit: Too long\./);
  assert.equal(await p.locator('#save').isDisabled(), false, 'save can be retried');
  await shot('3-save-failed');
  await p.locator('#save').click();
  await p.waitForSelector('#open-recipe');
  const href = await p.locator('#open-recipe').getAttribute('href');
  assert.match(href, /^\/recipe\/\d+$/);
  await shot('4-saved');
  step('save failure recoverable; retry saves');

  // Exactly one native recipe exists, with the confirmed yield and unscaled range note.
  const list = await p.evaluate(async () => (await fetch('/api/recipe/?query=Kraft')).json());
  assert.equal(list.results.length, 1, 'one recipe');
  const recipe = await p.evaluate(async (id) => (await fetch(`/api/recipe/${id}/`)).json(), href.split('/').pop());
  assert.equal(recipe.name, 'Kraft');
  assert.equal(recipe.servings, 2500);
  assert.equal(recipe.servings_text, 'ml');
  const bein = recipe.steps[0].ingredients.find((i) => i.food.name === 'bein');
  assert.match(bein.note, /1–2/);
  step('native recipe saved once with confirmed yield');

  // A reload resumes the saved draft; the recipe opens in stock Tandoor.
  await p.reload();
  await p.waitForSelector('#open-recipe');
  assert.equal(await p.locator('#save').isHidden(), true);
  await p.goto(href);
  await p.getByText('Kraft').first().waitFor({ timeout: 15000 });
  step('recipe opens in Tandoor');

  // New draft is unavailable while a turn or a save is pending, so a late response cannot write
  // into the fresh draft (for example the previous recipe's id).
  await p.unroute('**/nor/drafts/*/');
  await p.unroute('**/nor/drafts/*/save/');
  await p.goto('/nor/');
  await p.waitForSelector('#composer');
  await p.waitForFunction(() => document.getElementById('provider').options.length > 0);   // providers load asynchronously
  await p.locator('#message').fill('Kraft med 1–2 kg bein, løk og salt etter smak. Start med 4 liter vann.');
  await p.locator('#send').click();
  await p.waitForSelector('#preview:not([hidden])');
  const hash2 = await p.evaluate(() => location.hash);
  const delay = async (pattern, method) => {
    let release;
    const gate = new Promise((r) => { release = r; });
    await p.route(pattern, async (route) => {
      if (route.request().method() === method) await gate;
      return route.fallback();
    });
    return async () => { release(); };
  };

  const releaseTurn = await delay('**/nor/drafts/*/', 'POST');
  await p.locator('#message').fill('Det blir 2,5 liter, og 2 løk.');
  await p.locator('#send').click();
  await p.waitForFunction(() => document.getElementById('send').disabled);
  assert.equal(await p.locator('#new-draft').isDisabled(), true, 'New disabled while a turn is pending');
  await p.evaluate(() => document.getElementById('new-draft').click());
  assert.equal(await p.evaluate(() => location.hash), hash2, 'New ignored while a turn is pending');
  await releaseTurn();
  await p.waitForFunction(() => document.getElementById('p-questions').hidden);
  assert.match(await text('#p-revision'), /versjon 2/, 'late turn response applied to its own draft');
  await p.unroute('**/nor/drafts/*/');

  const releaseSave = await delay('**/nor/drafts/*/save/', 'POST');
  await p.locator('#save').click();
  await p.waitForFunction(() => document.getElementById('send').disabled);
  assert.equal(await p.locator('#new-draft').isDisabled(), true, 'New disabled while a save is pending');
  await p.evaluate(() => document.getElementById('new-draft').click());
  assert.equal(await p.evaluate(() => location.hash), hash2, 'New ignored while a save is pending');
  await releaseSave();
  await p.waitForSelector('#open-recipe');
  const secondHref = await p.locator('#open-recipe').getAttribute('href');
  assert.notEqual(secondHref, href, 'second draft saved as its own recipe');
  assert.equal(await p.locator('#new-draft').isDisabled(), false, 'New available after the save');
  await p.locator('#new-draft').click();
  assert.equal(await p.evaluate(() => location.hash), '', 'New starts a clean draft');
  assert.equal(await p.locator('#preview').isHidden(), true);
  assert.equal(await p.locator('#open-recipe').count(), 0, 'no stale saved link on the new draft');
  await shot('5-new-draft');
  step('New is blocked during a pending turn or save; no late response reaches the new draft');

  assert.deepEqual(errors, [], 'no page errors');
  console.log('K2 chat E2E OK');
} catch (e) {
  console.error('page at failure:', p.url());
  await shot('failure').catch(() => {});
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
