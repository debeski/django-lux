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
  await open('/accounts/profile/?section=security');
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

test('a Latin name in the Arabic user menu keeps its beginning, at the side where the card begins', async () => {
  await open('/sys/options/');
  const { first, gap } = await page.evaluate(() => {
    document.documentElement.dir = 'rtl';
    const card = document.getElementById('dlux-user-dropdown-card');
    card.classList.add('show');
    const name = card.querySelector('.dlux-display-name');
    name.textContent = 'Mariam';
    const range = document.createRange(); range.selectNodeContents(name);
    const gap = Math.round(name.getBoundingClientRect().right - range.getBoundingClientRect().right);
    name.textContent = 'Mariam Operations And Warehouses Manager Of The Northern Branch';
    range.setStart(name.firstChild, 0); range.setEnd(name.firstChild, 1);
    const box = name.getBoundingClientRect(), letter = range.getBoundingClientRect();
    return { first: letter.left >= box.left - 1 && letter.right <= box.right + 1, gap };
  });
  assert.equal(first, true);
  assert.ok(Math.abs(gap) <= 1, `${gap}`);
});

test("the titlebar's theme button follows a theme chosen elsewhere", async () => {
  await open('/sys/options/');
  await page.evaluate(() => {
    document.body.insertAdjacentHTML('beforeend', `<button data-dlux-theme-cycle data-theme-codes="light,gold"><span data-dlux-theme-cycle-dot></span>
      <span data-theme-swatch data-theme="light" data-theme-color="#fff" data-theme-label="Light"></span>
      <span data-theme-swatch data-theme="gold" data-theme-color="#d97706" data-theme-label="Gold"></span></button>`);
  });
  await page.addScriptTag({ url: await page.evaluate(() => document.querySelector('script[src*="theme_cycle"]').src) });
  await page.evaluate(() => window.setTheme('gold'));
  await page.waitForFunction(() => document.querySelector('body > [data-dlux-theme-cycle]').getAttribute('aria-label') === 'Gold');
  await page.evaluate(() => window.setTheme('light'));
  await page.waitForFunction(() => document.querySelector('body > [data-dlux-theme-cycle]').getAttribute('aria-label') === 'Light');
});
