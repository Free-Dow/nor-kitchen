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

  // ---- Shef (mocked in the browser): same chat and preview, asynchronous replies, one save ----------
  // The Paperclip side is NORA-14's Django transport; here the same-origin /nor/ endpoints are mocked
  // with the documented snapshot contract. The recipe link points at a real recipe saved above.
  const q = await ctx.newPage();
  await q.addInitScript(() => { window.NOR_POLL_MS = 150; });
  const uuid = () => crypto.randomUUID();
  const mock = { draft: null, turns: [], gets: 0, saves: 0, saveBodies: [], posts: [], forbiddenLeak: [] };
  const previewOf = (round) => ({
    title: 'Kraft', yield_amount: round >= 2 ? '2500' : null, yield_unit: 'ml',
    ingredients: [
      { name: 'bein', amount: null, unit: 'kg', amount_text: '1–2', note: '' },
      { name: 'løk', amount: round >= 2 ? '2' : null, unit: round >= 2 ? 'stk' : '', amount_text: '', note: '' },
    ],
    instructions: ['Brun beina.', 'La småkoke i 2 timer.'], notes: 'Start med 4 liter vann.',
  });
  const snapshot = () => {
    const d = mock.draft, t = d.turns[d.turns.length - 1];
    const done = t.pollsLeft <= 0;
    const saved = t.kind === 'save' && done;
    return {
      id: d.id, revision: d.revision, preview: d.preview, questions: d.questions, saved_recipe_id: saved ? 1 : null,
      provider: 'shef', operation: t.kind, request_id: t.id, state: !done ? 'pending' : saved ? 'saved' : 'reply',
      reply_id: done ? t.replyId : null, reviewed_reply_id: t.kind === 'save' ? t.reviewed : null,
      reply: done ? t.reply : '', error: null, can_abandon: false, recipe_url: saved ? t.recipeUrl : null,
    };
  };
  const finish = (t) => {
    const d = mock.draft;
    if (t.kind === 'chat' && t.pollsLeft <= 0 && !t.applied) {
      t.applied = true; d.preview = previewOf(t.round); d.questions = t.round === 1 ? ['Hva er utbyttet?'] : [];
    }
  };
  const json = (route, status, body) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
  await q.route('**/nor/providers/', (r) => json(r, 200, { shef: true }));
  await q.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/(?:save\/)?)?$/, async (route) => {
    const req = route.request(), url = new URL(req.url());
    const isSave = url.pathname.endsWith('/save/');
    if (req.method() === 'GET') {
      mock.gets++;
      if (!mock.draft) return json(route, 404, { error: 'draft_not_found' });
      const t = mock.draft.turns[mock.draft.turns.length - 1];
      if (t.pollsLeft > 0) t.pollsLeft--;
      finish(t);
      return json(route, 200, snapshot());
    }
    const body = JSON.parse(req.postData());
    mock.posts.push({ path: url.pathname, body });
    if (JSON.stringify(Object.keys(req.headers())).includes('authorization') || req.postData().includes('paperclip')) mock.forbiddenLeak.push(url.pathname);
    let status = 200;
    if (isSave) {
      let t = mock.draft.turns.find((x) => x.kind === 'save');
      if (!t) {
        mock.saves++;
        t = { id: uuid(), kind: 'save', pollsLeft: 2, replyId: uuid(), reply: 'Lagret.', reviewed: body.reply_id, recipeUrl: mock.recipeUrl };
        mock.draft.turns.push(t); mock.saveBodies.push(body);
      }
    } else if (!mock.draft) {
      status = 201;
      mock.draft = { id: body.request_id, revision: 1, preview: previewOf(0), questions: [], turns: [] };
      mock.draft.turns.push({ id: body.request_id, kind: 'chat', round: 1, pollsLeft: 2, replyId: uuid(), reply: 'Her er et første utkast. <b>Sjekk utbyttet.</b>' });
    } else if (!mock.draft.turns.some((x) => x.id === body.request_id)) {
      assert.equal(body.revision, mock.draft.revision, 'client sends the displayed revision');
      mock.draft.revision++;
      const round = mock.draft.revision;
      mock.draft.turns.push({ id: body.request_id, kind: 'chat', round, pollsLeft: 2, replyId: uuid(), reply: `Oppdatert, runde ${round}.` });
    }
    if (mock.dropNext) { mock.dropNext = false; return route.abort('connectionreset'); }   // processed, but the response is lost
    return json(route, status, snapshot());
  });

  mock.recipeUrl = href;
  await q.goto('/nor/');
  await q.waitForSelector('#composer');
  await q.waitForFunction(() => document.getElementById('provider').options.length > 1);
  assert.equal(await q.locator('#provider option').last().innerText(), 'Shef');
  await q.locator('#provider').selectOption('shef');

  // Refinement 1: the question is asked asynchronously; the preview stays while pending.
  await q.locator('#message').fill('Kraft med 1–2 kg bein og løk. Start med 4 liter vann.');
  await q.locator('#send').click();
  await q.waitForFunction(() => /Shef jobber/.test(document.getElementById('status').innerText));
  assert.equal(await q.locator('#send').isDisabled(), true, 'Send disabled while Shef works');
  await q.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1);
  assert.match(await q.locator('#history li.shef').first().innerText(), /<b>Sjekk utbyttet\.<\/b>/, 'reply shown as text');
  assert.equal(await q.locator('#history li.shef b').count(), 0, 'no HTML from the reply');
  assert.match(await q.locator('#p-question-list').innerText(), /utbyttet/);
  assert.equal(await q.locator('#save').isDisabled(), true, 'save blocked with an open question');
  const draftId = (await q.evaluate(() => location.hash)).slice(7);
  assert.equal(mock.draft.id, draftId, 'start UUID is the draft id');
  step('Shef: start, pending, reply and question appear in order');

  // Refinement 2 with a lost response: the same UUID is retried and Shef sees one turn.
  mock.dropNext = true;
  await q.locator('#message').fill('Det blir 2,5 liter, og 2 løk.');
  await q.locator('#send').click();
  await q.waitForFunction(() => document.querySelectorAll('#history li.user').length === 2);
  const second = mock.posts.filter((x) => x.body.message === 'Det blir 2,5 liter, og 2 løk.');
  assert.equal(second.length, 2, 'retried once after the lost response');
  assert.equal(second[0].body.request_id, second[1].body.request_id, 'retry keeps the operation UUID');
  assert.equal(mock.draft.turns.filter((x) => x.kind === 'chat').length, 2, 'Shef received it once');
  // Reload while it is pending: the draft in the URL resumes and the reply still arrives, once.
  await q.reload();
  await q.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1);
  assert.match(await q.locator('#history li.shef').innerText(), /runde 2/);
  await q.waitForFunction(() => document.getElementById('p-questions').hidden);
  assert.match(await q.locator('#p-yield').innerText(), /Gir 2500 ml/);
  assert.match(await q.locator('#p-revision').innerText(), /versjon 2/);
  assert.equal(await q.locator('#provider').isDisabled(), true, 'provider pinned to the draft');
  assert.equal(await q.locator('#save').isDisabled(), false, 'save enabled after a valid reply');
  assert.equal(await q.locator('#archive').isVisible(), true);
  step('Shef: second refinement survives a lost response and a reload');

  // One save, with the first response lost: the same request is replayed, one write.
  mock.dropNext = true;
  await q.locator('#save').click();
  await q.waitForSelector('#open-recipe');
  assert.equal(mock.saves, 1, 'exactly one save reached Shef');
  const saveReq = mock.posts.filter((x) => x.path.endsWith('/save/'));
  assert.equal(saveReq.length, 2, 'save replayed once');
  assert.deepEqual(saveReq[0].body, saveReq[1].body, 'replay is identical');
  assert.equal(saveReq[0].body.command, 'save');
  assert.equal(saveReq[0].body.revision, 2);
  assert.equal(saveReq[0].body.reply_id, mock.draft.turns.find((x) => x.id !== undefined && x.round === 2).replyId, 'save names the reviewed reply');
  assert.equal(await q.locator('#open-recipe').getAttribute('href'), href, 'verified native recipe link');
  assert.equal(await q.locator('#save').isHidden(), true);
  assert.equal(await q.locator('#send').isDisabled(), true, 'saved draft takes no more turns');
  step('Shef: one save, native recipe link shown');

  // Polling stops once the work is finished, and on leaving the page.
  const getsDone = mock.gets;
  await q.waitForTimeout(700);
  assert.equal(mock.gets, getsDone, 'no polling after the result');
  assert.deepEqual(mock.forbiddenLeak, [], 'no credentials in requests');
  const html = await q.content();
  assert.doesNotMatch(html, /bearer|api[_-]?key|\/api\/issues|https?:\/\/[^"' ]*paperclip/i, 'no Paperclip credential or issue URL in the page');
  await q.locator('#open-recipe').click();
  await q.waitForURL((u) => u.pathname === href);
  await q.getByText('Kraft').first().waitFor({ timeout: 15000 });
  step('Shef: link opens the recipe in Tandoor');
  await q.close();

  // Pending then leaving: no further polling. A new draft cancels the poll loop.
  const r = await ctx.newPage();
  await r.addInitScript(() => { window.NOR_POLL_MS = 150; });
  let rgets = 0;
  await r.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await r.route(/\/nor\/drafts\/[0-9a-f-]{36}\/$/, (rt) => { rgets++; return json(rt, 200, { id: new URL(rt.request().url()).pathname.split('/')[3], revision: 1, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: uuid(), state: 'pending', reply_id: null, reviewed_reply_id: null, reply: '', error: null, can_abandon: false, recipe_url: null }); });
  await r.route(/\/nor\/drafts\/$/, (rt) => json(rt, 201, { id: JSON.parse(rt.request().postData()).request_id, revision: 1, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: JSON.parse(rt.request().postData()).request_id, state: 'pending', reply_id: null, reviewed_reply_id: null, reply: '', error: null, can_abandon: false, recipe_url: null }));
  await r.goto('/nor/');
  await r.waitForFunction(() => document.getElementById('provider').options.length > 1);
  await r.locator('#provider').selectOption('shef');
  await r.locator('#message').fill('Test');
  await r.locator('#send').click();
  await r.waitForFunction(() => /Shef jobber/.test(document.getElementById('status').innerText));
  await r.waitForTimeout(500);
  assert.ok(rgets >= 2, 'polls while pending');
  await r.locator('#new-draft').click();
  const atNew = rgets;
  await r.waitForTimeout(600);
  assert.equal(rgets, atNew, 'New draft stops polling');
  await r.close();
  step('Shef: polling stops on New draft');

  // Reload with the first draft GET failing: the draft stays selected, sending is blocked, then it recovers.
  const did = uuid();
  const snap = (extra) => Object.assign({ id: did, revision: 3, preview: previewOf(2), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: uuid(), state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Hei', error: null, can_abandon: false, recipe_url: null }, extra);
  const t = await ctx.newPage();
  await t.addInitScript(() => { window.NOR_POLL_MS = 150; });
  let tgets = 0, tposts = 0;
  await t.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await t.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => {
    if (rt.request().method() === 'POST') { tposts++; return json(rt, 201, snap({})); }
    tgets++;
    if (tgets <= 2) return rt.abort('connectionreset');
    return json(rt, 200, snap({}));
  });
  await t.goto('/nor/#draft=' + did);
  await t.waitForFunction(() => /Mistet forbindelsen/.test(document.getElementById('status').innerText));
  assert.equal(await t.locator('#send').isDisabled(), true, 'Send blocked while the draft is not loaded');
  assert.equal(await t.locator('#save').isDisabled(), true);
  assert.match(t.url(), new RegExp('#draft=' + did), 'draft stays selected in the URL');
  await t.waitForFunction(() => document.getElementById('history') && !document.getElementById('preview').hidden);
  await t.waitForFunction(() => !document.getElementById('send').disabled);
  assert.ok(tgets >= 3, 'GET retried');
  assert.equal(tposts, 0, 'nothing was sent meanwhile');
  assert.match(await t.locator('#p-revision').innerText(), /versjon 3/);
  step('Shef: failed first GET after reload keeps the draft and blocks sending until it loads');

  // Saved recipe deleted: saved id, null URL, saved_recipe_missing. No link; draft closed.
  await t.unroute(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/);
  await t.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => json(rt, 200, snap({ saved_recipe_id: 999999, recipe_url: null, error: 'saved_recipe_missing', operation: 'save', reviewed_reply_id: uuid() })));
  await t.reload();
  await t.waitForFunction(() => /slettet/.test(document.getElementById('status').innerText));
  assert.equal(await t.locator('#open-recipe').count(), 0, 'no synthesized link');
  assert.equal(await t.locator('#status.ok').count(), 0, 'not shown as success');
  assert.equal(await t.locator('#send').isDisabled(), true, 'draft stays closed');
  assert.equal(await t.locator('#save').isDisabled(), true);
  await t.close();
  step('Shef: deleted saved recipe shows the error, no link, draft closed');

  // First message: the server records the turn but answers 500. The retry reuses the UUID and the draft.
  const u = await ctx.newPage();
  await u.addInitScript(() => { window.NOR_POLL_MS = 150; });
  const uposts = [];
  let committed = null;
  await u.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await u.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => {
    const req = rt.request();
    if (req.method() === 'POST') {
      const b = JSON.parse(req.postData());
      uposts.push({ path: new URL(req.url()).pathname, id: b.request_id });
      const first = committed === null;
      committed = committed || b.request_id;   // the turn is committed on the first POST
      const snapU = { id: committed, revision: 1, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: committed, state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Hei fra Shef', error: null, can_abandon: false, recipe_url: null };
      if (first) return json(rt, 500, { error: 'internal' });
      return json(rt, 200, snapU);
    }
    return json(rt, 200, { id: committed, revision: 1, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: committed, state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Hei fra Shef', error: null, can_abandon: false, recipe_url: null });
  });
  await u.goto('/nor/');
  await u.waitForFunction(() => document.getElementById('provider').options.length > 1);
  await u.locator('#provider').selectOption('shef');
  await u.locator('#message').fill('Lag kraft');
  await u.locator('#send').click();
  await u.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1, null, { timeout: 15000 });
  assert.ok(uposts.length >= 2, 'the 500 was retried');
  assert.equal(new Set(uposts.map((x) => x.id)).size, 1, 'same UUID on every attempt');
  assert.ok(uposts.every((x) => x.path === '/nor/drafts/'), 'still the same start request, no second conversation');
  assert.match(u.url(), new RegExp('#draft=' + committed), 'draft URL kept');
  step('Shef: a 500 after the server committed the turn retries the same UUID and draft');

  // Back/forward cache restore of a pending draft: polling resumes and Send is released.
  const v = await ctx.newPage();
  await v.addInitScript(() => { window.NOR_POLL_MS = 150; });
  const vid = uuid();
  let vgets = 0;
  await v.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await v.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => {
    vgets++;
    const done = vgets >= 6;
    return json(rt, 200, snap({ id: vid, revision: 1, preview: previewOf(0), state: done ? 'reply' : 'pending', reply_id: done ? uuid() : null, reply: done ? 'Ferdig' : '' }));
  });
  await v.goto('/nor/#draft=' + vid);
  await v.waitForFunction(() => /Shef jobber/.test(document.getElementById('status').innerText));
  assert.equal(await v.locator('#send').isDisabled(), true);
  // Leave and come back from the bfcache: pagehide, then pageshow with persisted=true.
  await v.evaluate(() => { window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })); });
  await v.waitForTimeout(500);
  const away = vgets;
  await v.waitForTimeout(500);
  assert.equal(vgets, away, 'no polling while away');
  vgets = 0;
  await v.evaluate(() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); });
  await v.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1 && !document.getElementById('send').disabled, null, { timeout: 15000 });
  assert.match(await v.locator('#history li.shef').innerText(), /Ferdig/);
  step('Shef: restored from the back/forward cache, a pending draft resumes and Send is released');
  await u.close(); await v.close();

  // Leaving during a POST that the server commits: the restored snapshot acknowledges the old operation,
  // and the next Send is the new refinement, not a replay of the old message.
  const w = await ctx.newPage();
  await w.addInitScript(() => { window.NOR_POLL_MS = 150; });
  const wposts = [];
  let wfirst = null;
  const wsnap = (rid, rev) => ({ id: wfirst, revision: rev, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: rid, state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Svar ' + rev, error: null, can_abandon: false, recipe_url: null });
  await w.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await w.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => {
    const req = rt.request();
    if (req.method() === 'POST') {
      const b = JSON.parse(req.postData());
      wposts.push({ path: new URL(req.url()).pathname, body: b });
      if (wposts.length === 1) { wfirst = b.request_id; return new Promise(() => {}); }   // committed, response never arrives
      return json(rt, 200, wsnap(b.request_id, 2));
    }
    return json(rt, 200, wsnap(wfirst, 1));
  });
  await w.goto('/nor/');
  await w.waitForFunction(() => document.getElementById('provider').options.length > 1);
  await w.locator('#provider').selectOption('shef');
  await w.locator('#message').fill('Første melding');
  await w.locator('#send').click();
  await w.waitForFunction(() => document.getElementById('send').textContent === 'Venter …');
  await w.evaluate(() => { window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })); });
  await w.locator('#message').fill('Ny forbedring');
  await w.evaluate(() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); });
  await w.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1 && !document.getElementById('send').disabled, null, { timeout: 15000 });
  assert.equal(await w.locator('#message').inputValue(), 'Ny forbedring', 'new composer text preserved');
  await w.locator('#send').click();
  await w.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 2, null, { timeout: 15000 });
  assert.equal(wposts.length, 2);
  assert.equal(wposts[1].body.message, 'Ny forbedring', 'the new text is sent, not the old message');
  assert.notEqual(wposts[1].body.request_id, wposts[0].body.request_id, 'new UUID');
  assert.equal(wposts[1].path, '/nor/drafts/' + wfirst + '/');
  step('Shef: leaving during a committed POST, then sending a refinement after restoration');

  // A 404 on a draft without a preview restores the composer.
  const x = await ctx.newPage();
  await x.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await x.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/)?$/, (rt) => json(rt, 404, { error: 'draft_not_found' }));
  await x.goto('/nor/#draft=' + uuid());
  await x.waitForFunction(() => document.getElementById('provider').options.length > 1);
  await x.waitForFunction(() => !document.getElementById('send').disabled, null, { timeout: 15000 });
  assert.doesNotMatch(x.url(), /#draft=/, 'draft cleared');
  step('Shef: a 404 draft with no preview leaves Send enabled');
  await w.close(); await x.close();

  // A draft that was loaded with a preview and is now gone (404) on return: no stale save, fresh start with the typed text.
  const y = await ctx.newPage();
  await y.addInitScript(() => { window.NOR_POLL_MS = 150; });
  const yposts = [];
  let ygone = false;
  const yid = uuid();
  await y.route('**/nor/providers/', (rt) => json(rt, 200, { shef: true }));
  await y.route(/\/nor\/drafts\/(?:[0-9a-f-]{36}\/(?:save\/)?)?$/, (rt) => {
    const req = rt.request(), path = new URL(req.url()).pathname;
    if (req.method() === 'POST') {
      const b = JSON.parse(req.postData());
      yposts.push({ path, body: b });
      return json(rt, 201, { id: b.request_id, revision: 1, preview: previewOf(0), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: b.request_id, state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Nytt', error: null, can_abandon: false, recipe_url: null });
    }
    if (ygone) return json(rt, 404, { error: 'draft_not_found' });
    return json(rt, 200, { id: yid, revision: 1, preview: previewOf(2), questions: [], saved_recipe_id: null, provider: 'shef', operation: 'chat', request_id: uuid(), state: 'reply', reply_id: uuid(), reviewed_reply_id: null, reply: 'Klar', error: null, can_abandon: false, recipe_url: null });
  });
  await y.goto('/nor/#draft=' + yid);
  await y.waitForFunction(() => !document.getElementById('save').disabled, null, { timeout: 15000 });
  ygone = true;
  await y.locator('#message').fill('Helt ny oppskrift');
  await y.evaluate(() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); });
  await y.waitForFunction(() => document.getElementById('preview').hidden && !document.getElementById('send').disabled, null, { timeout: 15000 });
  assert.equal(await y.locator('#save').isDisabled(), true, 'Save unavailable');
  assert.equal(await y.locator('#archive').isDisabled(), true, 'Archive unavailable');
  assert.equal(await y.locator('#message').inputValue(), 'Helt ny oppskrift', 'typed text kept');
  assert.doesNotMatch(y.url(), /#draft=/, 'draft cleared');
  console.log('y before send:', JSON.stringify({ provider: await y.locator('#provider').inputValue(), status: await y.locator('#status').innerText(), url: y.url() }));
  y.on('request', (rq) => { if (rq.method() === 'POST') console.log('y POST', rq.url()); });
  await y.locator('#send').click();
  await y.waitForFunction(() => document.querySelectorAll('#history li.shef').length === 1, null, { timeout: 15000 });
  assert.equal(yposts.length, 1);
  assert.equal(yposts[0].path, '/nor/drafts/', 'fresh draft start path');
  assert.equal(yposts[0].body.message, 'Helt ny oppskrift');
  assert.ok(!yposts[0].body.revision, 'no obsolete revision');
  assert.ok(!yposts.some((z) => /save|null/.test(z.path)), 'no save to a missing draft');
  step('Shef: a restored draft that now returns 404 resets Save/Archive and starts fresh with the typed text');
  await y.close();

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
