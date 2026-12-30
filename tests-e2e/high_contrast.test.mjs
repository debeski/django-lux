// The High Contrast switch of Options › Accessibility: every text and icon can be read in
// every theme, and what is open or chosen is seen to be.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { faintText } from './faint_text.mjs';
import { themes } from './theme_sheets.mjs';

let server, browser;
before(async () => {
  server = await startServer({ configured: true, sidebarFolder: true });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const switchTo = async (page, theme) => {
  await page.evaluate((name) => {
    document.documentElement.classList.add('accessibility-no-animations', 'accessibility-high-contrast');
    window.setTheme(name);
  }, theme);
  await page.waitForFunction((name) => document.documentElement.classList.contains(`theme-${name}`)
    && !document.documentElement.classList.contains('dlux-theme-switching'), theme);
  await page.waitForTimeout(150);
};
// An icon is drawn by ::before, which faintText cannot see: a letter in it is measured instead.
const lettersInIcons = (page) => page.evaluate(() => document.querySelectorAll('.bi').forEach((icon) => {
  if (!icon.textContent) icon.textContent = 'x';
}));

test('every text and icon can be read in every theme', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const faint = [];
  try {
    for (const path of ['/sys/options/', '/accounts/overview/', '/accounts/profile/', '/sys/users/', '/sys/logs/']) {
      await page.goto(BASE + path, { waitUntil: 'networkidle' });
      await lettersInIcons(page);
      for (const theme of themes) {
        await switchTo(page, theme);
        for (const [element, how] of Object.entries(await page.evaluate(faintText))) faint.push({ path, theme, element, ...how });
      }
    }
  } finally { await ctx.close(); }
  assert.deepEqual(faint, [], JSON.stringify(faint, null, 1));
});

test('the open entry, tab and settings switch stand out in a light and a dark theme', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    for (const [theme, ink, ground] of [['mono', 'rgb(0, 0, 0)', 'rgb(255, 255, 255)'], ['dark', 'rgb(255, 255, 255)', 'rgb(0, 0, 0)']]) {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await switchTo(page, theme);
      const look = (selector) => page.locator(selector).first().evaluate((element) => {
        const style = getComputedStyle(element);
        return [style.backgroundColor, style.color];
      });
      assert.deepEqual(await look('.sidebar .list-group-item.active'), [ink, ground], `${theme}: sidebar`);
      assert.deepEqual(await look('.dlux-account-tabs__tab[aria-current]'), [ink, ground], `${theme}: tab`);
      assert.notEqual((await look('.dlux-account-tabs__tab:not([aria-current])'))[0], ink, `${theme}: another tab`);
      assert.deepEqual(await look('.dlux-option-row .dlux-density-option.is-active'), [ink, ground], `${theme}: choice`);
      assert.notEqual((await look('.dlux-option-row .dlux-density-option:not(.is-active)'))[0], ink, `${theme}: another choice`);
      await page.click('.dlux-system-settings-tile[data-dlux-settings-step="logging"]');
      await page.waitForSelector('#universalDynamicModal.show form');
      // The tick and the knob are white pictures.
      assert.equal((await look('#universalDynamicModal .form-check-input:checked'))[0], 'rgb(0, 0, 0)', `${theme}: switch`);
    }
  } finally { await ctx.close(); }
});
