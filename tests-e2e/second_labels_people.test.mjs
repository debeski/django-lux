// The names and the signature of a person in another language: chosen in the settings, given in the profile, shown in
// the menu, the profile and the list of people. In English and Arabic, and on a phone.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/second_labels_people.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';

const MODAL = '#universalDynamicModal';
const SHOTS = process.env.E2E_SHOTS;
const shoot = async (on, name) => { if (SHOTS) { await on.waitForTimeout(500); await on.screenshot({ path: `${SHOTS}/${name}.png` }); } };

let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({});
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 900 });
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

const input = (name, on = page) => on.locator(`${MODAL} [name="${name}"]`);
const box = (name, on = page) => input(name, on).locator('xpath=following-sibling::*[contains(@class, "dlux-second")][1]');

async function openProfile(on = page) {
  await on.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  await on.locator('[data-dynamic-modal*="/accounts/profile/edit/"]').first().click();
  await input('tagline', on).waitFor();
  await on.waitForTimeout(500);
}

test('the settings list a person first, and no name is ever added by itself', async () => {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await page.locator('[data-dlux-settings-step="tables"]').click();
  await page.waitForSelector(`${MODAL}.show [data-table-column-builder][data-table-columns-ready="1"]`);
  await page.locator('[data-label-fields-show]').selectOption('all');
  assert.match(await page.locator('.dlux-label-fields__group').first().innerText(), /^People\s+First Name\s+Off\s+Last Name\s+Off\s+Signature\s+Off\s*$/);
  const field = (one) => page.locator(`[data-second-label="${one}"]`);
  const choose = async (one, mode) => {
    await field(one).locator('input').first().check();
    await page.locator('[data-bar="mode"]').selectOption(mode);
    await page.locator('[data-bar="clear"]').click();
  };
  await choose('auth.user.first_name', 'auto');
  assert.match(await field('auth.user.first_name').innerText(), /Own choice · Suggest · English/);
  await choose('auth.user.last_name', 'hand');
  await choose('dlux.profile.tagline', 'suggest');
  await shoot(page, 'people-settings');
  await page.locator(`${MODAL}Footer button[type="submit"]`).click();
  await page.waitForSelector(`${MODAL}.show`, { state: 'hidden' });
  assert.deepEqual(errors, []);
});

test('all three are given in the profile and shown in the other language', async () => {
  await openProfile();
  await input('first_name').fill('Sara');
  await input('last_name').fill('Salem');
  await input('tagline').fill('Active');
  await box('tagline').locator('.is-offered').waitFor();
  await box('tagline').locator('.is-yes').click();
  await box('last_name').locator('.dlux-second__input').fill('سالم');
  assert.equal(await box('last_name').locator('.dlux-second__input').getAttribute('maxlength'), '150', 'as long as the name itself');
  await box('first_name').locator('.is-add').click();
  await box('first_name').locator('.dlux-second__input').fill('سارة');
  await page.keyboard.press('Enter');
  await shoot(page, 'profile-edit-en');
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator(`${MODAL} button[type="submit"]`).last().click()]);
  await prefer(page, { language: 'ar' });
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  assert.equal((await page.locator('.profile-img-container + h3').innerText()).trim(), 'سارة سالم');
  assert.equal((await page.locator('.dlux-profile-tagline').innerText()).trim(), 'نشط');
  await shoot(page, 'profile-ar');
  assert.equal((await page.locator('.dlux-display-name').textContent()).trim(), 'سارة سالم');
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  assert.match(await page.locator('.dlux-data-table').innerText(), /سارة سالم/);
  await shoot(page, 'users-ar');
  await prefer(page, { language: 'en' });
  await page.goto(`${BASE}/accounts/profile/`, { waitUntil: 'networkidle' });
  assert.equal((await page.locator('.profile-img-container + h3').innerText()).trim(), 'Sara Salem');
  assert.deepEqual(errors, []);
});

test('in Arabic, on a phone: nothing is cut off', async () => {
  const phone = await phoneOf(browser, ctx);
  const on = await phone.newPage();
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await prefer(on, { language: 'ar' });
  await openProfile(on);
  await input('tagline', on).scrollIntoViewIfNeeded();
  await shoot(on, 'profile-edit-ar-phone');
  assert.equal(await box('tagline', on).locator('.dlux-second__text').innerText(), 'نشط');
  const wide = await on.locator(`${MODAL} .dlux-second`).evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).filter(({ left, right }) => left < 0 || right > 390.5).length);
  assert.equal(wide, 0);
  await prefer(on, { language: 'en' });
  await phone.close();
});
