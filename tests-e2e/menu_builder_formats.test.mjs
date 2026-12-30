// The sidebar, navbar and ribbon builders write what the builders before DluxTreeBuilder wrote, to
// the letter: the same rows saved untouched, and after the same edits. The expected values in
// fixtures/menu_builders.json were recorded with those builders, so an earlier DjangoLux
// reads what these ones save. Three edits of a button that code declares differ: those builders
// wrote them under the page's name, where a save drops them, and these under the model's. The
// switch of the Sections button left the sidebar's field: the save keeps its older name in the row.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { startServer, loggedInPage, chromium, BASE, storedSettings } from './server.mjs';
import { drag } from './drag.mjs';

const { navbar, sidebar, ribbon } = JSON.parse(readFileSync(new URL('./fixtures/menu_builders.json', import.meta.url), 'utf8'));
let server, browser, page, errors;

before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  ({ page, errors } = await loggedInPage(browser));
}, { timeout: 120000 });
after(async () => { await browser?.close(); await server?.stop(); });

const steady = (text) => text.replace(/-\d{13}-\d+/g, '-NEW');
const form = (step) => `form[data-dlux-step-page="${step}"]`;
const field = (step) => page.inputValue(`${form(step)} [name="${step}_config"]`);
const stored = (step) => Object.fromEntries(Object.entries(storedSettings())
  .filter(([key]) => key.startsWith(`${step}_config`)).map(([key, value]) => [key, steady(value)]));

async function open(step, config) {
  await page.goto(`${BASE}/e2e-settings-steps/${step}/`, { waitUntil: 'load' });
  await page.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
  if (step === 'navbar') await page.locator(`${form(step)} input[name="navbar_enabled"]`).setChecked(true);
  if (step === 'ribbon') {
    await page.locator('[data-ribbon-system-toggle]').check();
    // The tabs of an added strip come from the server and draw the list once more.
    await page.waitForLoadState('networkidle');
  }
  if (!config || step === 'ribbon') return;
  await page.evaluate(([name, value]) => {
    const input = document.querySelector(`[name="${name}"]`);
    input.value = value;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }, [`${step}_config`, config]);
}

async function save(step) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes(`/sys/settings/step/${step}/`));
  await page.locator(`${form(step)} .dlux-btn-submit`).click();
  assert.equal((await (await answer).json()).success, true);
  await page.waitForFunction((name) => document.querySelector(`[data-dlux-step-status="${name}"]`)?.textContent.trim(), step);
}

const at = (...path) => page.locator(`[data-tree-list] > .dlux-tree__item:nth-child(${path.map((index) => index + 1).join(') > .dlux-tree__list > .dlux-tree__item:nth-child(')}) > .dlux-tree__row`);
const choose = (...path) => at(...path).locator('.dlux-tree__name').click();
const press = (action) => page.locator(`[data-tree-inspector] [data-inspector-action="${action}"]`).click();
const type = (id, value) => page.locator(`[data-tree-inspector] [data-inspector-field="${id}"] input`).first().fill(value);
const offer = (name) => page.locator('[data-tree-catalog] .dlux-tree-catalog__add').filter({ hasText: name }).first();
const USERS = 'manage_users';
const LOG = 'user_activity_log';
const strips = (name) => page.locator('[data-model]').filter({ has: page.locator('[data-model-key]', { hasText: new RegExp(`^${name}$`) }) });
const pill = (name, text) => strips(name).locator('.dlux-ribbon-builder__pill').filter({ hasText: text }).first();
const inRibbon = (selector) => page.locator(`[data-ribbon-inspector-shell] ${selector}`);
const act = (action) => inRibbon(`[data-inspector-action="${action}"]`).click();
const write = (id, value) => inRibbon(`[data-inspector-field="${id}"] input`).first().fill(value);
const system = () => page.locator('[data-tree-switch="system"]').check();

const EDITS = {
  navbar: {
    name: async () => { await choose(0); await type('label-ar', ' الأعمال '); },
    'clear a name': async () => { await choose(0); await type('label-en', ''); },
    'first name of a page': async () => { await choose(0, 0); await type('label-en', 'Team'); },
    address: async () => { await choose(0); await type('url', '/work/'); },
    'clear an address': async () => { await choose(2); await type('url', ''); },
    up: async () => { await choose(1); await press('move-up'); },
    down: async () => { await choose(0, 0); await press('move-down'); },
    remove: async () => { await choose(0); await press('remove'); },
    'to the top': async () => { await choose(0, 1, 0); await press('move-root'); },
    'add a page': async () => { await system(); await offer('control_panel').click(); },
    'add a group': () => page.locator('[data-tree-add-group]').click(),
    root: () => page.selectOption('[data-navbar-root-select]', 'route:reports_overview'),
  },
  sidebar: {
    name: async () => { await choose(1); await type('label-ar', ' التقارير '); },
    'clear a name': async () => { await choose(0); await type('label-en', ''); },
    icon: async () => { await choose(1); await page.locator('[data-tree-inspector] [data-icon-input]').fill('bi-star'); },
    remove: async () => { await choose(0); await press('remove'); },
    'to the top': async () => { await choose(0, 0); await press('move-root'); },
    'copy a page': async () => { await choose(1); await press('duplicate-entry'); },
    'copy a folder': async () => { await choose(0); await press('duplicate-entry'); },
    'add a folder': () => page.locator('[data-tree-add-group]').click(),
    'add a page': async () => { await system(); await offer('control_panel').click(); },
    'add a folder of pages': async () => { await system(); await page.locator('[data-tree-catalog] .is-folder .dlux-tree-catalog__add').first().click(); },
    'add all': async () => { await system(); await page.locator('[data-tree-add-all]').click(); },
    'remove all': () => page.locator('[data-tree-remove-all]').click(),
    'drag within a folder': () => drag(page, at(0, 0), at(0, 1), [0.2, 0.9]),
    'drag into a folder': () => drag(page, at(1), at(0, 1), [0.2, 0.1]),
    'drag out of a folder': () => drag(page, at(0, 1), at(1), [0.2, 0.9]),
    'drag a folder': () => drag(page, at(0), at(2), [0.2, 0.9]),
  },
  ribbon: {
    'drag a tab': () => drag(page, pill(LOG, 'Audit'), pill(LOG, 'System'), [0.9, 0.5]),
    'drag a button': () => drag(page, pill(USERS, 'Log'), pill(USERS, 'Add New User'), [0.1, 0.5]),
    'drag a button back': async () => {
      await drag(page, pill(USERS, 'Log'), pill(USERS, 'Add New User'), [0.1, 0.5]);
      await drag(page, pill(USERS, 'Log'), pill(USERS, 'Manage Groups'), [0.9, 0.5]);
    },
    'name a tab': async () => { await pill(LOG, 'Audit').click(); await write('label-ar', ' التدقيق '); },
    'clear the name of a tab': async () => { await pill(LOG, 'People').click(); await write('label-en', ''); },
    'icon of a tab': async () => { await pill(LOG, 'Audit').click(); await inRibbon('[data-icon-input]').fill('bi-star'); },
    'hide a tab': async () => { await pill(USERS, 'Everybody').click(); await inRibbon('[data-inspector-action="tab-shown"] input').uncheck(); },
    'remove a strip': async () => { await pill(LOG, 'Audit').click(); await strips(LOG).locator('[data-strip-kind]').click(); await act('restore-strip'); },
    'name a button': async () => { await pill(USERS, 'Add New User').click(); await write('label-en', 'Invite'); },
    'icon of a button': async () => { await pill(USERS, 'Manage Groups').click(); await inRibbon('[data-icon-input]').fill('bi-people'); },
    'remove a button': async () => { await pill(USERS, 'Manage Groups').click(); await act('remove-action'); },
    'remove an added button': async () => { await pill(USERS, 'Log').click(); await act('remove-action'); },
    'name an added button': async () => { await pill(USERS, 'Log').click(); await write('label-en', ''); },
    'add a button': () => strips(USERS).locator('[data-model-add-action]').click(),
    'add a strip': async () => {
      await strips(USERS).locator('[data-ribbon-new-field]').selectOption('is_staff');
      await strips(USERS).locator('[data-ribbon-add-strip]').click();
    },
  },
};

for (const [step, recorded] of Object.entries({ navbar, sidebar, ribbon })) {
  describe(step, { concurrency: 1 }, () => {
    test('a row is stored as before, and saved again untouched it stays', async () => {
      await open(step, JSON.stringify(recorded.row));
      if (step === 'ribbon') await page.$eval('[name="ribbon_config"]', (input, value) => { input.value = value; }, JSON.stringify(recorded.row));
      await save(step);
      assert.deepEqual(stored(step), recorded.stored);
      await open(step);
      await save(step);
      assert.deepEqual(stored(step), recorded.stored);
      assert.deepEqual(errors, []);
    });

    assert.deepEqual(Object.keys(EDITS[step]).sort(), Object.keys(recorded.edits).sort());
    for (const [name, edit] of Object.entries(EDITS[step])) {
      test(`edit: ${name}`, async () => {
        await open(step, recorded.field);
        const before = await field(step);
        await edit();
        const after = steady(await field(step));
        assert.notEqual(after, before);
        assert.equal(after, recorded.edits[name]);
        assert.deepEqual(errors, []);
      });
    }
  });
}

describe('a button that code declares', { concurrency: 1 }, () => {
  test('its new name, icon and removal reach the page, and Restore takes them back', async () => {
    const button = (text) => page.locator('.dlux-ribbon-actions :is(a, button)').filter({ hasText: text });
    await open('ribbon');
    await pill(USERS, 'Add New User').click();
    await write('label-en', 'Invite');
    await inRibbon('[data-icon-input]').fill('bi-star');
    await pill(USERS, 'Manage Groups').click();
    await act('remove-action');
    await save('ribbon');
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'load' });
    assert.equal(await button('Invite').locator('.bi-star').count(), 1);
    assert.equal(await button('Add New User').count(), 0);
    assert.equal(await button('Manage Groups').count(), 0);

    await open('ribbon');
    for (const name of ['Invite', 'Manage Groups']) {
      await pill(USERS, name).click();
      await act('restore-action');
    }
    await save('ribbon');
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'load' });
    assert.equal(await button('Add New User').count(), 1);
    assert.equal(await button('Manage Groups').count(), 1);
    assert.deepEqual(errors, []);
  });

  test('on a phone the fields beside Add strip can be read', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    try {
      await open('ribbon');
      const row = strips(USERS).locator('[data-model-add-strip]');
      for (const name of ['field', 'relation', 'param']) {
        const { width } = await row.locator(`[data-ribbon-new-${name}]`).boundingBox();
        assert.ok(width >= 110, `${name}: ${width}px`);
      }
      assert.ok(await row.evaluate((node) => node.scrollWidth <= node.clientWidth + 1));
      if (process.env.DLUX_SHOTS) await row.locator('xpath=ancestor::*[@data-model]').screenshot({ path: `${process.env.DLUX_SHOTS}/ribbon-add-strip-phone.png` });
    } finally { await page.setViewportSize({ width: 1280, height: 1400 }); }
  });
});
