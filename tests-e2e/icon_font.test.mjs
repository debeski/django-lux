// Bootstrap Icons in parts (scripts/split_icon_font.py): DjangoLux's own pages fetch the common part
// only, another icon brings its part, and every icon is drawn as the whole font draws it.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

let server;
let browser;
before(async () => { server = await startServer({ everySignIn: true }); browser = await chromium.launch(); });
after(async () => { await browser?.close(); await server?.stop(); });

async function withFonts(run) {
  const { ctx, page, errors } = await loggedInPage(browser);
  const parts = new Set();
  page.on('request', (request) => {
    const part = /bootstrap\/(?:icons\/)?([\w-]+)\.woff/.exec(request.url());
    if (part) parts.add(part[1]);
  });
  try { await run(page, parts); assert.deepEqual(errors, []); } finally { await ctx.close(); }
}

test('the pages of DjangoLux fetch the common icons only', () => withFonts(async (page, parts) => {
  for (const path of ['/accounts/login/', '/sys/users/', '/sys/options/', '/accounts/profile/', '/sys/logs/', '/sys/reports/', '/sys/backup/']) {
    await page.goto(BASE + path, { waitUntil: 'networkidle' });
  }
  assert.deepEqual([...parts], ['common']);
}));

test('the sign-in page with Google and Apple needs no other part', async () => {
  const page = await browser.newPage();
  const parts = new Set();
  page.on('request', (request) => { if (/icons\/[\w-]+\.woff2/.test(request.url())) parts.add(/icons\/([\w-]+)/.exec(request.url())[1]); });
  await page.goto(`${BASE}/accounts/login/`, { waitUntil: 'networkidle' });
  assert.equal(await page.locator('.dlux-social-signin .bi-apple').isVisible(), true);
  assert.deepEqual([...parts], ['common']);
  await page.close();
});

test('an icon outside them brings its own part, and no other', () => withFonts(async (page, parts) => {
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  await page.evaluate(() => { document.querySelector('#mainContent').insertAdjacentHTML('beforeend', '<i class="bi bi-umbrella"></i>'); });
  await page.waitForFunction(() => [...document.fonts].filter((face) => face.family.includes('bootstrap-icons') && face.status === 'loaded').length === 2);
  assert.equal(parts.size, 2);
}));

test('every icon is drawn as the whole font draws it', () => withFonts(async (page) => {
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  const result = await page.evaluate(async () => {
    const sheet = [...document.styleSheets].find((item) => (item.href || '').includes('bootstrap-icons.css'));
    const icons = [...sheet.cssRules].map((rule) => /^\.bi-([\w-]+)::before$/.exec(rule.selectorText || '') && [rule.selectorText, rule.style.content.replaceAll('"', '')])
      .filter(Boolean);
    const whole = new FontFace('whole-icons', `url(${new URL('bootstrap-icons.woff2', sheet.href)})`);
    document.fonts.add(await whole.load());
    await Promise.all(icons.map(([, glyph]) => document.fonts.load('32px bootstrap-icons', glyph)));
    const context = Object.assign(document.createElement('canvas'), { width: 40, height: 40 }).getContext('2d', { willReadFrequently: true });
    const draw = (family, glyph) => {
      context.clearRect(0, 0, 40, 40);
      context.font = `32px ${family}`;
      context.fillText(glyph, 4, 34);
      return context.getImageData(0, 0, 40, 40).data;
    };
    const wrong = [];
    for (const [name, glyph] of icons) {
      const expected = draw('whole-icons', glyph);
      const drawn = draw('bootstrap-icons', glyph);
      if (!expected.some(Boolean) || drawn.some((value, index) => value !== expected[index])) wrong.push(name);
    }
    return { count: icons.length, wrong };
  });
  assert.ok(result.count > 2000, `${result.count} icons`);
  assert.deepEqual(result.wrong, []);
}));
