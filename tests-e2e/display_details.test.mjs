// Small things a page draws: letters that keep their dots, round marks, plain titles.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

let server, browser, page;
before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  page = await (await browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 } })).newPage();
  await page.goto(`${BASE}/accounts/login/`);
  await page.fill('[name="username"]', CREDENTIALS.username);
  await page.fill('[name="password"]', CREDENTIALS.password);
  await Promise.all([page.waitForURL((url) => !url.pathname.includes('/login/')), page.click('button[type="submit"]')]);
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const open = (path) => page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });

test('a long site name is cut at the side only', async () => {
  await open('/sys/users/');
  const drawn = await page.evaluate(() => {
    const name = document.querySelector('.titlebar__title-name');
    name.textContent = 'مدرسة الحقل الشمالي للغات والعلوم '.repeat(8);
    const style = (node) => [getComputedStyle(node).overflowX, getComputedStyle(node).overflowY];
    const box = name.getBoundingClientRect();
    return { styles: [style(name), style(name.closest('.titlebar__title'))], inside: box.right <= innerWidth && box.left >= 0, wide: document.documentElement.scrollWidth <= innerWidth };
  });
  assert.deepEqual(drawn, { styles: [['clip', 'visible'], ['clip', 'visible']], inside: true, wide: true });
});

test('the marks on the profile are round', async () => {
  await open('/accounts/profile/');
  const sizes = await page.evaluate(() => [...document.querySelectorAll('.dlux-profile-round-icon')].map((node) => [node.offsetWidth, node.offsetHeight]));
  assert.ok(sizes.length >= 2);
  sizes.forEach(([width, height]) => assert.equal(width, height));
});

test('the server time begins where its label does', async () => {
  await open('/sys/options/');
  const [label, value] = await page.evaluate(() => {
    const time = document.querySelector('.dlux-admin-stat-value bdi');
    return [time.closest('.dlux-admin-stat-value').previousElementSibling, time].map((node) => {
      const range = document.createRange(); range.selectNodeContents(node); return Math.round(range.getBoundingClientRect().left);
    });
  });
  assert.ok(Math.abs(label - value) <= 2, `${label} ${value}`);
});
