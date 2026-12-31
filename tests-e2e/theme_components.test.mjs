// The seven large themes share components.css. A page that opened on a light theme
// has not linked it, so the switcher has to: once, ahead of every theme's own sheet.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

let server, browser, context, page;

before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  context = await browser.newContext({ locale: 'en-US', reducedMotion: 'reduce', viewport: { width: 1280, height: 900 } });
  page = await context.newPage();
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('input[name="username"]', CREDENTIALS.username);
  await page.fill('input[name="password"]', CREDENTIALS.password);
  await Promise.all([
    page.waitForURL((url) => !url.pathname.includes('/accounts/login')),
    page.click('button[type="submit"]'),
  ]);
});

after(async () => {
  await browser?.close();
  await server?.stop();
});

const sheets = () => page.evaluate(() => Array.from(document.querySelectorAll('link[data-dlux-theme-css], link[data-dlux-theme-components]'))
  .map((link) => link.getAttribute('href').match(/css\/(\w+)\.css/)[1]));
const wear = async (theme) => {
  await page.evaluate((name) => window.setTheme(name), theme);
  await page.waitForFunction((name) => document.documentElement.classList.contains(`theme-${name}`), theme);
};
// As a click in the picker does: the next page opens on it.
const choose = async (theme) => {
  await wear(theme);
  await page.evaluate((name) => window.updatePreferences({ theme: name }), theme);
};
const look = () => page.evaluate(() => {
  const of = (selector) => { const s = getComputedStyle(document.querySelector(selector)); return [s.color, s.backgroundColor, s.backgroundImage, s.borderTopColor, s.boxShadow]; };
  return ['.titlebar', '#sidebar', '.dlux-ribbon', '.table thead th', '.table tbody td', '.btn'].filter((s) => document.querySelector(s)).map(of);
});

test('a switch to a large theme brings the shared sheet, once and first', async () => {
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  await choose('light');
  await page.reload({ waitUntil: 'networkidle' });
  assert.deepEqual(await sheets(), ['light']);

  await wear('dark');
  await wear('neon');
  const linked = await sheets();
  assert.equal(linked[0], 'components');
  assert.deepEqual([...linked].sort(), ['components', 'dark', 'light', 'neon']);
});

test('a theme switched to looks as it does when the page opens on it', async () => {
  for (const theme of ['dark', 'aether', 'mono']) {
    await choose('light');
    await page.reload({ waitUntil: 'networkidle' });
    await choose(theme);
    const switched = await look();
    await page.reload({ waitUntil: 'networkidle' });
    assert.ok(await page.evaluate((name) => document.documentElement.classList.contains(`theme-${name}`), theme), `the page kept ${theme}`);
    assert.deepEqual(await look(), switched, theme);
  }
});

test('a large theme the page does not list still gets the shared sheet', async () => {
  await choose('light');
  await page.reload({ waitUntil: 'networkidle' });
  const address = await page.evaluate(() => document.getElementById('dlux-theme-stylesheets').content.querySelector('link[data-dlux-theme-css="retro"]').getAttribute('href'));
  await page.route('**/sys/users/', async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replace(/<link[^>]*data-dlux-theme-css="retro"[^>]*>/, '');
    await route.fulfill({ response, body });
  });
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal(await page.evaluate((url) => window.dluxLoadThemeStylesheet('retro', url), address), true);
  assert.deepEqual(await sheets(), ['components', 'light', 'retro']);
  await page.unroute('**/sys/users/');
});

test('zebra stripes go when they are switched off', async () => {
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const rows = (zebra) => page.evaluate((value) => {
    document.body.dataset.dluxZebra = value;
    const body = document.querySelector('.table > tbody');
    while (body.rows.length < 3) body.append(body.rows[0].cloneNode(true));
    return [...body.rows].slice(0, 3).map((row) => getComputedStyle(row.cells[0]).backgroundColor);
  }, zebra);
  for (const theme of ['dark', 'gothic', 'retro', 'neon', 'prism', 'aether']) {
    await wear(theme);
    const on = await rows('on');
    assert.notEqual(on[0], on[1], theme);
    assert.deepEqual(await rows('off'), [on[0], on[0], on[0]], theme);
  }
});

test('the shared sheet leaves a light theme alone', async () => {
  await choose('light');
  await page.reload({ waitUntil: 'networkidle' });
  const before = await look();
  await wear('gothic');
  await wear('light');
  assert.deepEqual(await look(), before);
});

test('a main button is painted once: its words have no box of their own, and what turns in it can be seen', async () => {
  await page.goto(`${BASE}/accounts/profile/?section=security`, { waitUntil: 'networkidle' });
  await page.evaluate(() => {
    const turns = Object.assign(document.createElement('span'), { className: 'spinner-border spinner-border-sm' });
    document.querySelector('.setup-2fa-btn').append(turns);
  });
  for (const theme of ['light', 'mono', 'dark', 'gothic', 'retro', 'neon', 'aether', 'prism']) {
    await wear(theme);
    const seen = await page.evaluate(() => {
      const button = document.querySelector('.setup-2fa-btn');
      const word = getComputedStyle(button.querySelector('.btn-label'));
      const turns = getComputedStyle(button.querySelector('.spinner-border'));
      return { word: [word.borderTopWidth, word.boxShadow, word.backgroundImage, word.backgroundColor], ring: turns.borderTopColor, open: turns.borderRightColor };
    });
    const clear = 'rgba(0, 0, 0, 0)';
    assert.deepEqual(seen.word, ['0px', 'none', 'none', clear], theme);
    assert.ok(seen.ring !== clear && seen.open === clear, `${theme}: ${JSON.stringify(seen)}`);
  }
});
