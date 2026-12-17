// NORA-3 / K1: save, reload, scale and reset checks against stock Tandoor.
// Usage: K1_URL=http://127.0.0.1:19429 K1_USER=k1-tester K1_PASSWORD_FILE=... \
//        node k1-stock-recipes.mjs <create|verify> [report.json]
// Needs the `playwright` package and a Chromium it can start.
import { chromium, devices } from 'playwright';
import fs from 'fs';

const base = process.env.K1_URL || 'http://127.0.0.1:19429';
const user = process.env.K1_USER || 'k1-tester';
const pw = fs.readFileSync(process.env.K1_PASSWORD_FILE, 'utf8').trim();
const phase = process.argv[2] || 'create';
const out = process.argv[3];
const shots = process.env.K1_SHOTS;
const report = { phase, device: 'Playwright "Pixel 7" emulation (Chromium headless), nb-NO, Europe/Oslo', checks: [], failures: [] };

const rec = (name, ok, detail = '') => {
  report.checks.push({ name, ok, detail });
  if (!ok) report.failures.push(`${name}: ${detail}`);
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name} ${detail}`);
};

const RECIPES = [
  { name: 'K1 Kraftkjøtt', servings: '2', text: 'liter', bulk: '1 kg bein\n2 liter vann', scaleTo: 3, food: 'bein', unit: 'kg', baseAmt: 1, scaledAmt: 1.5 },
  { name: 'K1 Middag', servings: '20', text: 'porsjoner', bulk: '5 kg kjøtt\n1 kg løk', scaleTo: 16, food: 'kjøtt', unit: 'kg', baseAmt: 5, scaledAmt: 4 },
];
const EDGE = { name: 'K1 Kanttilfeller', servings: '2,5', text: 'liter', bulk: '1,5 kg bein\n2.5 dl vann\nsalt\nen neve persille\nca. 1 ts pepper\n1/2 løk' };

const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['Pixel 7'], locale: 'nb-NO', timezoneId: 'Europe/Oslo', baseURL: base });
const p = await ctx.newPage();
const shot = async (n) => { if (shots) await p.screenshot({ path: `${shots}/${n}.png`, fullPage: true }); };
const api = (path) => p.evaluate(async (u) => (await fetch(u)).json(), path);

async function login() {
  await p.goto('/account/login/');
  await p.locator('input[type=text]').fill(user);
  await p.locator('input[type=password]').fill(pw);
  await p.locator('button:has-text("LOGIN")').click();
  await p.waitForURL((u) => !u.pathname.includes('/account/login'), { timeout: 15000 });
  await p.locator('button:has-text("SKIP INTRODUCTION")').click({ timeout: 3000 }).catch(() => {});
  await p.waitForTimeout(1500);
}

async function createRecipe(r) {
  await p.goto('/edit/recipe');
  await p.waitForTimeout(2500);
  await p.getByLabel('Navn').first().fill(r.name);
  await p.getByLabel('Porsjoner', { exact: true }).first().fill(r.servings);
  await p.getByLabel('Posjonstekst').first().fill(r.text);
  await p.locator('button:has-text("STEG")').first().click();
  await p.waitForTimeout(800);
  await p.locator('.fa-clipboard-list').first().click();
  await p.locator('.v-overlay textarea').fill(r.bulk);
  await p.locator('button:has-text("LEGG TIL")').click();
  await p.waitForTimeout(800);
  await p.locator('.v-fab button').first().click();
  await p.locator('.v-speed-dial button.bg-save, button.bg-save').first().click();
  await p.waitForTimeout(3000);
}

async function find(name) {
  const j = await api(`/api/recipe/?query=${encodeURIComponent(name)}&page_size=50`);
  return (j.results || []).find((x) => x.name === name);
}

async function setNum(input, v) { await input.click(); await p.keyboard.press('Control+A'); await p.keyboard.type(String(v)); await p.keyboard.press('Tab'); }
// Exact displayed amount in the ingredient row for `food` (not a regex over the whole page).
async function rowAmount(r) {
  const rows = await p.locator('tr, .v-list-item, .ingredient-row, [class*=ingredient]').allInnerTexts();
  const hit = rows.map((x) => x.replace(/\s+/g, ' ').trim()).filter((x) => x.toLowerCase().includes(r.food) && x.length < 80);
  const txt = hit[hit.length - 1] || '';
  const m = txt.match(new RegExp(`^(?:.*?\\s)?([0-9]+(?:[.,][0-9]+)?)\\s*${r.unit}\\s+(?:${r.food})`, 'i')) || txt.match(/^([0-9]+(?:[.,][0-9]+)?)\s/);
  return { txt, amount: m ? parseFloat(m[1].replace(',', '.')) : NaN };
}
async function apiAmount(id, r) {
  const a = await api(`/api/recipe/${id}/`);
  const ing = a.steps.flatMap((s) => s.ingredients).find((i) => i.food?.name === r.food);
  return ing ? { amount: Number(ing.amount), unit: ing.unit?.name } : null;
}
async function expectRow(r, want, label, id) {
  const { txt, amount } = await rowAmount(r);
  rec(label, amount === want, `row="${txt}" shown=${amount} want=${want}`);
  const a = await apiAmount(id, r);
  rec(`${label} (API amount unchanged)`, !!a && a.amount === r.baseAmt && a.unit === r.unit, JSON.stringify(a));
}
async function bodyText() { return (await p.locator('body').innerText()).replace(/\s+/g, ' '); }

async function scaleCheck(r, id, tag) {
  await p.goto(`/recipe/${id}`); await p.waitForTimeout(2500);
  let t = await bodyText();
  await expectRow(r, r.baseAmt, `${tag} ${r.name}: base row`, id);
  rec(`${tag} ${r.name}: servings label "${r.text}" shown`, t.includes(r.text));
  await shot(`${tag}-${id}-base`);
  // open scaling dialog by clicking the servings block
  await p.locator(`text=${r.text}`).first().click(); await p.waitForTimeout(800);
  const input = p.locator('.v-dialog input').first();
  await setNum(input, r.scaleTo);
  await p.locator('.v-dialog button:has(.fa-save), .v-dialog button:has-text("Lagre")').first().click();
  await p.waitForTimeout(800);
  t = await bodyText();
  await expectRow(r, r.scaledAmt, `${tag} ${r.name}: scaled row`, id);
  await shot(`${tag}-${id}-scaled`);
  await p.reload(); await p.waitForTimeout(2500);
  t = await bodyText();
  await expectRow(r, r.baseAmt, `${tag} ${r.name}: row after reload`, id);
  // reset via dialog
  await p.locator(`text=${r.text}`).first().click(); await p.waitForTimeout(800);
  await setNum(p.locator('.v-dialog input').first(), r.scaleTo);
  await p.locator('.v-dialog button:has(.fa-save), .v-dialog button:has-text("Lagre")').first().click(); await p.waitForTimeout(500);
  await p.locator(`text=${r.text}`).first().click(); await p.waitForTimeout(800);
  await p.locator('.v-dialog button:has-text("Nullstill")').first().click();
  await p.locator('.v-dialog button:has(.fa-save), .v-dialog button:has-text("Lagre")').first().click(); await p.waitForTimeout(800);
  t = await bodyText();
  await expectRow(r, r.baseAmt, `${tag} ${r.name}: row after reset`, id);
  const apiR = await api(`/api/recipe/${id}/`);
  rec(`${tag} ${r.name}: stored servings=${r.servings}, text="${r.text}" unchanged`, String(apiR.servings) === r.servings && apiR.servings_text === r.text, `servings=${apiR.servings} text=${apiR.servings_text}`);
  const ings = apiR.steps.flatMap((s) => s.ingredients).map((i) => `${i.amount} ${i.unit?.name || ''} ${i.food?.name || ''}`.trim());
  report[`${r.name}.ingredients`] = ings;
}

try {
  await login();
  if (phase === 'create') {
    for (const r of RECIPES) {
      if (await find(r.name)) { rec(`create ${r.name} (already saved earlier, reusing)`, true); continue; }
      await createRecipe(r);
      rec(`create ${r.name}`, !!(await find(r.name)));
    }
    if (!(await find(EDGE.name))) await createRecipe(EDGE);
    const e = await find(EDGE.name);
    if (e) {
      const full = await api(`/api/recipe/${e.id}/`);
      report.edge = { inputServings: EDGE.servings, storedServings: full.servings, bulk: EDGE.bulk.split('\n'),
        stored: full.steps.flatMap((s) => s.ingredients).map((i) => ({ amount: i.amount, unit: i.unit?.name ?? null, food: i.food?.name ?? null, note: i.note, no_amount: i.no_amount })) };
      console.log(JSON.stringify(report.edge, null, 1));
    } else rec('edge recipe saved', false, 'not found after save (see failures)');
  }
  for (const r of RECIPES) {
    const f = await find(r.name);
    if (!f) { rec(`${phase} ${r.name} exists`, false, 'missing'); continue; }
    report[`${r.name}.id`] = f.id;
    await scaleCheck(r, f.id, phase);
  }
} catch (e) {
  rec('script error', false, String(e).split('\n')[0]);
  await shot('error').catch(() => {});
} finally {
  if (out) fs.writeFileSync(out, JSON.stringify(report, null, 2));
  await browser.close();
}
process.exit(report.failures.length ? 1 : 0);
