// A refused save of a settings step says why beside the Save button and at the setting, where the
// reader is taken: scrolled into view, with the focus in it, readable in every theme.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const SHOTS = fileURLToPath(new URL('./shots/', import.meta.url));
const MODAL = '#universalDynamicModal';
const REFUSAL = `${MODAL} [data-dlux-save-refusal]`;
// What is refused, in the order of the page: a switch, and in Email a text field too.
const REFUSED = { email: ['email_config_enabled', 'email_config_default_from_email'], security: ['registration_require_consent'] };

let server;
let browser;
let session;

before(async () => {
  mkdirSync(SHOTS, { recursive: true });
  server = await startServer({ configured: true, signUpWithoutMail: true });
  browser = await chromium.launch();
  session = await loggedInPage(browser);
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function prefer(page, language, theme) {
  const status = await page.evaluate(async (body) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify(body),
  })).status, { language, theme });
  assert.equal(status, 200);
}

async function refuse(page, step, scrollTo) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await page.waitForSelector(`${MODAL}.show .dlux-system-setup-form`);
  await page.waitForTimeout(500);
  assert.equal(await page.locator(REFUSAL).count(), 0, 'nothing is refused yet');
  if (step === 'email') await page.fill(`${MODAL} [name="email_config_default_from_email"]`, 'one@example.com, two@example.com');
  else await page.locator(`${MODAL} input[type="checkbox"][name="registration_require_consent"]`).click();
  await page.evaluate(([modal, top]) => { document.querySelector(`${modal} .modal-body`).scrollTop = top; }, [MODAL, scrollTo]);
  await page.locator(`${MODAL} .dlux-btn-submit`).click();
  await page.waitForSelector(REFUSAL, { timeout: 8000 });
  await page.waitForTimeout(500);
}

for (const [language, theme, width, height] of [['en', 'light', 390, 800], ['ar', 'dark', 390, 800], ['en', 'dark', 1280, 800], ['ar', 'light', 1280, 800]]) {
  for (const step of Object.keys(REFUSED)) {
    test(`${step}, ${language}, ${theme}, ${width}px`, async () => {
      const { page, errors } = session;
      await prefer(page, language, theme);
      await page.setViewportSize({ width, height });
      await refuse(page, step, 700);
      const refusal = page.locator(REFUSAL);
      assert.equal(await refusal.getAttribute('role'), 'alert');
      const box = await refusal.boundingBox();
      assert.ok(box.y >= 0 && box.y + box.height <= height && box.x >= 0 && box.x + box.width <= width, JSON.stringify(box));
      const save = await page.locator(`${MODAL} .dlux-btn-submit`).boundingBox();
      assert.ok(save.y >= box.y + box.height && save.y + save.height <= height, 'Save stays below the reason, on screen');
      await page.screenshot({ path: `${SHOTS}settings-refused-${step}-${language}-${theme}-${width}.png` });

      const [first] = REFUSED[step];
      const at = await page.evaluate((modal) => {
        const setting = document.activeElement.closest('[data-dlux-settings-toggle-field]').getBoundingClientRect();
        const body = document.querySelector(`${modal} .modal-body`).getBoundingClientRect();
        return { name: document.activeElement.name, seen: setting.top >= body.top && setting.bottom <= body.bottom };
      }, MODAL);
      assert.deepEqual(at, { name: first, seen: true });
      const reasonAt = (name) => `${MODAL} :is([data-dlux-settings-toggle-field="${name}"], #div_id_${name}) .invalid-feedback`;
      for (const name of REFUSED[step]) assert.equal(await page.locator(reasonAt(name)).isVisible(), true, name);

      for (const name of [first]) {
        const control = page.locator(`${MODAL} [name="${name}"]`);
        assert.equal(await control.getAttribute('aria-invalid'), 'true', name);
        const reason = page.locator(`${MODAL} [id="${await control.getAttribute('aria-describedby')}"]`);
        assert.ok((await refusal.innerText()).includes((await reason.innerText()).trim()), name);
        const opacity = await reason.evaluate((node) => {
          let all = 1;
          for (let at = node; at; at = at.parentElement) all *= Number(getComputedStyle(at).opacity);
          return all;
        });
        assert.equal(opacity, 1, `${name}: the reason is not dimmed with the locked row`);
      }
      await page.locator(`${MODAL} [name="${first}"]`).scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}settings-refused-${step}-${language}-${theme}-${width}-switch.png` });
      if (width === 390) {
        // The measure skips what is locked, and here a locked row holds the reason.
        await page.$$eval(`${MODAL} [aria-disabled="true"]`, (rows) => rows.forEach((row) => row.removeAttribute('aria-disabled')));
        const reasons = [REFUSAL, ...REFUSED[step].map(reasonAt)];
        const faint = {};
        for (const name of THEMES) {
          await page.evaluate(async (value) => {
            await window.dluxLoadThemeStylesheet(value);
            const root = document.documentElement;
            for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
            root.classList.add(`theme-${value}`);
          }, name);
          await page.waitForTimeout(400);
          for (const reason of reasons) {
            const found = Object.values(await page.evaluate(faintText, reason));
            if (found.length) faint[`${name} ${reason}`] = found;
          }
        }
        assert.deepEqual(faint, {});
      }
      assert.deepEqual(errors, []);
    });
  }
}

test('what was refused is still unsaved, however the window is closed', async () => {
  const { page, errors } = session;
  const prompt = '[data-dlux-unsaved-modal]';
  const dirty = () => page.evaluate((modal) => window.dluxUnsavedGuard.isDirty(document.querySelector(`${modal} form`)), MODAL);
  await prefer(page, 'en', 'light');
  await page.setViewportSize({ width: 1280, height: 800 });
  await refuse(page, 'security', 0);
  const consent = page.locator(`${MODAL} input[type="checkbox"][name="registration_require_consent"]`);
  assert.equal(await dirty(), true);
  const ways = {
    escape: () => page.keyboard.press('Escape'),
    cross: () => page.click(`${MODAL} .modal-header .btn-close`),
    backdrop: () => page.mouse.click(5, 400),
  };
  for (const [way, close] of Object.entries(ways)) {
    await close();
    await page.waitForSelector(`${prompt}.show`, { timeout: 4000 }).catch(() => assert.fail(`${way}: no question`));
    await page.waitForTimeout(400);
    await page.locator(`${prompt} [data-dlux-unsaved-stay]`).last().click();
    await page.waitForSelector(prompt, { state: 'hidden' });
    await page.waitForTimeout(400);
    assert.equal(await consent.isChecked(), true, way);
  }
  // Refused once more, it is still measured against what is stored.
  await page.locator(`${MODAL} .dlux-btn-submit`).click();
  await page.waitForFunction((modal) => !document.querySelector(`${modal} .dlux-btn-submit`)?.disabled, MODAL);
  await page.waitForTimeout(700);
  assert.equal(await dirty(), true);
  await consent.click();
  assert.equal(await dirty(), false, 'back to what is stored');
  await page.keyboard.press('Escape');
  await page.waitForSelector(MODAL, { state: 'hidden' });
  assert.equal(await page.locator(`${prompt}.show`).count(), 0);
  assert.deepEqual(errors, []);
});
