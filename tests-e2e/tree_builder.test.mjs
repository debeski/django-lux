// The sidebar and navbar builders on DluxTreeBuilder (helpers/tree_builder/js/main.js): adding,
// nesting, moving and naming with a real mouse, an emulated finger and the keyboard, in English
// and Arabic, at desktop and phone width, in the window, on a page and in the first setup.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, openWizard, chromium, BASE, storedSettings } from './server.mjs';
import { centre, CLEAN, drag, finger, hold, nothingLeft, phoneOf, prefer, said } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';
import { THEMES } from './routes.mjs';

const MODAL = '#universalDynamicModal';
const SHOTS = process.env.E2E_SHOTS;
const shoot = (on, name) => (SHOTS ? on.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

const page_ = (name, children = [], more = {}) => ({ kind: 'route', id: name, url_name: name, children, ...more });
const word = (name, children = []) => ({ kind: 'manual', id: name.toLowerCase(), labels: { en: name }, children });
const NAVBAR = { enabled: true, hierarchy: { nodes: [
  word('Work', [page_('manage_users'), page_('options_view')]), page_('reports_overview'), page_('user_profile'),
] } };
const item = (name) => ({ kind: 'item', id: name, url_name: name, label: name });
const folder = (name, items) => ({ kind: 'group', id: name.toLowerCase(), label: name, icon: 'bi-folder', items });
const SIDEBAR = { enabled: true, entries: [
  folder('People', [item('manage_users'), item('options_view')]), item('reports_overview'), folder('Work', [item('user_activity_log')]),
] };
const chain = (names) => names.reduceRight((inner, name) => [word(name, inner)], []);

let server, browser, ctx, page, errors;
before(async () => { browser = await chromium.launch(); });
after(async () => { await browser?.close(); });
const quiet = () => assert.deepEqual(errors.filter((error) => !/status of 503/.test(error)), []);

/** The parts of one builder; `box` is what it stands in. */
function parts(on, step, box = '') {
  const builder = `${box} [data-${step}-builder]`;
  const row = (...path) => on.locator(`${builder} [data-tree-list] > .dlux-tree__item:nth-child(${path.map((index) => index + 1).join(') > .dlux-tree__list > .dlux-tree__item:nth-child(')})`);
  return {
    builder,
    row,
    line: (...path) => row(...path).locator('> .dlux-tree__row'),
    name: (...path) => row(...path).locator('> .dlux-tree__row .dlux-tree__name'),
    grip: (...path) => row(...path).locator('> .dlux-tree__row .dlux-tree__grip'),
    inside: (...path) => row(...path).locator('> .dlux-tree__list'),
    offer: (name) => on.locator(`${builder} .dlux-tree-catalog__add`).filter({ hasText: name }).first(),
    part: (name) => on.locator(`${builder} [data-tree-${name}]`),
    press: (id) => on.locator(`${builder} [data-tree-inspector] [data-inspector-action="${id}"]`).click(),
    panel: on.locator(`${builder} .dlux-inspector-shell__panel`),
    input: (id) => on.locator(`${builder} [data-inspector-field="${id}"] input`).first(),
    system: () => on.locator(`${builder} [data-tree-switch="system"]`).check(),
    /** What is posted, as text: `work[manage_users options_view[deep]] reports_overview`. */
    async order() {
      const config = JSON.parse(await on.inputValue(`${box} [name="${step}_config"]`));
      const read = (nodes) => nodes.map((node) => {
        const inner = node.children || node.items || [];
        return node.id + (inner.length ? `[${read(inner)}]` : '');
      }).join(' ');
      return read(step === 'navbar' ? config.hierarchy.nodes : config.entries);
    },
    load: (config) => on.evaluate(([selector, value]) => {
      const input = document.querySelector(selector);
      input.value = value;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }, [`${box} [name="${step}_config"]`, JSON.stringify(config)]),
  };
}

const ready = (on) => on.waitForFunction(() => window.DluxAssets.missing(document).length === 0);
const formOf = (step) => `form[data-dlux-step-page="${step}"]`;

/** The step on a page of its own, with `config` in it. */
async function onPage(step, config, on = page) {
  await on.goto(`${BASE}/e2e-settings-steps/${step}/`, { waitUntil: 'load' });
  await ready(on);
  if (step === 'navbar') await on.locator(`${formOf(step)} input[name="navbar_enabled"]`).setChecked(true);
  const built = parts(on, step, formOf(step));
  if (config) await built.load(config);
  return built;
}

async function inWindow(step, on = page) {
  await on.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
  await on.click(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await on.waitForSelector(`${MODAL} [data-tree-catalog] .dlux-tree-catalog__add, ${MODAL} [data-tree-catalog-empty]:not([hidden])`, { state: 'attached' });
  await on.waitForTimeout(500);
  return parts(on, step, MODAL);
}

describe('on a configured site', { concurrency: 1 }, () => {
  before(async () => {
    server = await startServer({ everyOption: true });
    ({ ctx, page, errors } = await loggedInPage(browser));
    await page.setViewportSize({ width: 1280, height: 1400 });
  }, { timeout: 120000 });
  after(async () => { await ctx?.close(); await server?.stop(); });

  test('pages added in a row stand side by side in the chosen entry', async () => {
    const nav = await onPage('navbar', NAVBAR);
    await nav.system();
    for (const name of ['user_activity_log', 'control_panel', 'system_backup_page']) await nav.offer(name).click();
    assert.equal(await nav.order(), 'work[manage_users options_view] reports_overview user_profile user_activity_log control_panel system_backup_page');
    await said(page, 'Backup & Restore: Top level, position 6 of 6');

    await nav.name(0).click();
    assert.match(await nav.part('into').innerText(), /New entries go into Work/);
    // The panel lies over the tree only, so what can be added stays in reach.
    for (const name of ['manage_sections', 'pending_registrations', 'manage_users']) await nav.offer(name).click();
    assert.equal(await nav.order(), 'work[manage_users options_view manage_sections pending_registrations manage_users] reports_overview user_profile user_activity_log control_panel system_backup_page');
    await said(page, 'User Management: Work, position 5 of 5');

    await nav.part('into-top').click();
    await nav.offer('options_view').click();
    assert.match(await nav.order(), /system_backup_page options_view$/);
    quiet();
  });

  test('an entry goes into a page, and never deeper than is stored', async () => {
    const deep = ['A', 'B', 'C', 'D', 'E', 'F'];
    const nav = await onPage('navbar', { enabled: true, hierarchy: { nodes: [...chain(deep), page_('manage_users', [page_('options_view')])] } });
    await nav.system();
    const zeros = (count) => Array(count).fill(0);
    // The sixth level still takes entries, the seventh hands them to the sixth.
    await nav.name(...zeros(6)).click();
    await nav.offer('user_profile').click();
    await nav.name(...zeros(7)).click();
    await nav.offer('reports_overview').click();
    assert.equal(await nav.order(), 'a[b[c[d[e[f[user_profile reports_overview]]]]]] manage_users[options_view]');

    // By the keyboard it says so.
    await nav.grip(...zeros(6), 1).focus();
    await page.keyboard.press('Control+ArrowRight');
    await said(page, 'No more than 7 levels');
    // By the mouse a branch of two levels goes beside the sixth level, not into it.
    await drag(page, nav.grip(1), nav.name(...zeros(6)), [0.5, 0.9]);
    const order = await nav.order();
    assert.match(order, /options_view/);
    const depth = Math.max(...Array.from(order).reduce((all, mark) => {
      const now = all[all.length - 1] + ({ '[': 1, ']': -1 }[mark] || 0);
      return [...all, now];
    }, [1]));
    assert.equal(depth, 7, order);

    const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/navbar/'));
    await page.locator(`${formOf('navbar')} .dlux-btn-submit`).click();
    assert.equal((await (await answer).json()).success, true);
    const saved = Object.entries(storedSettings()).filter(([key]) => key.startsWith('navbar_config.hierarchy')).map(([, value]) => value).join();
    for (const id of ['user_profile', 'reports_overview', 'options_view', 'manage_users']) assert.ok(saved.includes(`"id": "${id}"`) || saved.includes(`"id":"${id}"`), id);
    quiet();
  });

  test('each copy of a page is an entry of its own', async () => {
    const nav = await onPage('navbar', { enabled: true, hierarchy: { nodes: [page_('manage_users'), page_('options_view'), page_('manage_users')] } });
    await nav.name(2).click();
    await nav.input('label-en').fill('Second');
    assert.deepEqual(await page.locator(`${nav.builder} [data-tree-list] .dlux-tree__label`).allTextContents(), ['User Management', 'Preferences', 'Second']);
    await nav.press('move-up');
    await nav.press('move-up');
    const nodes = JSON.parse(await page.inputValue('[name="navbar_config"]')).hierarchy.nodes;
    assert.deepEqual(nodes.map(({ id, labels }) => [id, labels]), [['manage_users', { en: 'Second' }], ['manage_users', undefined], ['options_view', undefined]]);
    await nav.press('remove');
    assert.equal(await nav.order(), 'manage_users options_view');
    assert.deepEqual(await page.locator(`${nav.builder} [data-tree-list] .dlux-tree__label`).allTextContents(), ['User Management', 'Preferences']);
    quiet();
  });

  test('the panel goes with the entry it moves', async () => {
    await page.setViewportSize({ width: 1280, height: 640 });
    try {
      const nav = await onPage('navbar', { enabled: true, hierarchy: { nodes: Array.from({ length: 14 }, (_, index) => word(`Entry ${index + 1}`)) } });
      await nav.name(0).click();
      // Pressed again and again on one spot: the panel follows once the hand rests.
      const spot = await centre(page.locator(`${nav.builder} [data-inspector-action="move-down"]`));
      for (let press = 0; press < 13; press += 1) await page.mouse.click(spot.x, spot.y);
      assert.match(await nav.order(), / entry 14 entry 1$/);
      await page.waitForTimeout(900);
      const [row, panel] = [await nav.line(13).boundingBox(), await nav.panel.boundingBox()];
      assert.ok(Math.min(Math.abs(panel.y - row.y - row.height), Math.abs(row.y - panel.y - panel.height)) < 14, JSON.stringify([row, panel]));
      assert.ok(row.y > 0 && row.y + row.height < 640);
      assert.equal(await nav.panel.isVisible(), true);
      quiet();
    } finally { await page.setViewportSize({ width: 1280, height: 1400 }); }
  });

  test('the mouse drags from the list to a place, into a page and back out', async () => {
    const nav = await onPage('navbar', NAVBAR);
    await nav.system();
    await drag(page, nav.offer('control_panel'), nav.line(1), [0.2, 0.1]);
    assert.equal(await nav.order(), 'work[manage_users options_view] control_panel reports_overview user_profile');
    assert.ok(await nav.offer('control_panel').isVisible(), 'a page can be used twice');

    // While something is dragged, a page without entries shows the place inside it.
    await hold(page, nav.grip(3), nav.line(2), [0.85, 0.5]);
    await shoot(page, 'tree-drag-into-page');
    assert.equal(await nav.inside(2).evaluate((list) => list.classList.contains('dlux-sortable-target')), true);
    await page.mouse.up();
    assert.equal(await nav.order(), 'work[manage_users options_view] control_panel reports_overview[user_profile]');
    assert.deepEqual(await nothingLeft(page), CLEAN);

    // The whole row is a handle for the mouse, and a click after a drag chooses nothing.
    await drag(page, nav.name(2, 0), nav.line(0, 0), [0.2, 0.1]);
    assert.equal(await nav.order(), 'work[user_profile manage_users options_view] control_panel reports_overview');
    assert.equal(await nav.panel.isVisible(), false);

    await drag(page, nav.grip(1), nav.offer('user_activity_log'), [0.5, 0.5]);
    assert.equal(await nav.order(), 'work[user_profile manage_users options_view] reports_overview');
    await said(page, 'Control Panel: removed');
    assert.equal(await page.locator(`${nav.builder} .dlux-tree-catalog__add`).filter({ hasText: 'control_panel' }).count(), 1);
    quiet();
  });

  test('the sidebar has folders one level deep, and an entry once', async () => {
    const side = await onPage('sidebar', SIDEBAR);
    await side.system();
    assert.equal(await side.offer('manage_users').count(), 0);
    await drag(page, side.grip(0), side.line(2, 0), [0.3, 0.5]);
    assert.doesNotMatch(await side.order(), /\[[^\]]*\[/);
    await side.load(SIDEBAR);
    await side.grip(0).focus();
    await page.keyboard.press('Control+ArrowRight');
    await said(page, 'Not moved');
    await side.name(2).click();
    await side.offer('control_panel').click();
    assert.equal(await side.order(), 'people[manage_users options_view] reports_overview work[user_activity_log control_panel]');
    assert.equal(await side.offer('control_panel').count(), 0);

    // Emptied, a folder says what will become of it, and takes entries again.
    await side.name(2, 0).click();
    await side.press('move-root');
    // The panel of the chosen entry may lie over its neighbours.
    await side.press('clear-selection');
    await side.name(2, 0).click();
    await side.press('move-out');
    assert.equal(await side.order(), 'people[manage_users options_view] reports_overview work control_panel user_activity_log');
    assert.equal(await side.row(2).locator('[data-tree-empty-folder]').innerText(), 'Empty');
    await side.press('clear-selection');
    await drag(page, side.grip(3), side.inside(2), [0.5, 0.5]);
    assert.equal(await side.order(), 'people[manage_users options_view] reports_overview work[control_panel] user_activity_log');

    // A double click adds one entry, not the next one too.
    const before = (await side.order()).split(' ').length;
    await page.locator(`${side.builder} .dlux-tree-catalog__item:not(.is-folder) .dlux-tree-catalog__add`).first().dblclick();
    assert.equal((await side.order()).split(' ').length, before + 1);
    quiet();
  });

  test('a slow double click adds one entry too', async () => {
    for (const step of ['sidebar', 'navbar']) {
      for (const gap of [200, 350, 450]) {
        const built = await onPage(step, step === 'sidebar' ? { enabled: true, entries: [] } : { enabled: true, hierarchy: { nodes: [] } });
        await built.system();
        const first = page.locator(`${built.builder} .dlux-tree-catalog__item:not(.is-folder) .dlux-tree-catalog__add`).first();
        const wanted = await first.locator('.dlux-tree__note').innerText();
        const spot = await centre(first);
        await page.mouse.move(spot.x, spot.y);
        for (const clickCount of [1, 2]) {
          await page.mouse.down({ clickCount });
          await page.mouse.up({ clickCount });
          await page.waitForTimeout(gap);
        }
        assert.equal(await built.order(), wanted, `${step} ${gap} ms`);
        await page.mouse.click(spot.x, spot.y);
        assert.equal((await built.order()).split(' ').length, 2, 'the next press adds again');
      }
    }
    quiet();
  });

  test('groups added in a row stand side by side while the last one is empty', async () => {
    const nav = await onPage('navbar', { enabled: true, hierarchy: { nodes: [word('Work', [page_('manage_users')]), page_('reports_overview')] } });
    await nav.system();
    const order = async () => (await nav.order()).replace(/manual-[\d-]+/g, 'group');
    const addGroup = nav.part('add-group');
    await nav.name(0).click();
    for (let press = 0; press < 3; press += 1) await addGroup.click();
    assert.equal(await order(), 'work[manage_users group group group] reports_overview');
    // Pages go into the last one, and a further group beside them.
    await nav.offer('options_view').click();
    await addGroup.click();
    assert.equal(await order(), 'work[manage_users group group group[options_view group]] reports_overview');
    // Chosen by its name, an empty group takes the next one.
    await nav.press('clear-selection');
    await nav.name(0, 1).click();
    await addGroup.click();
    assert.equal(await order(), 'work[manage_users group[group] group group[options_view group]] reports_overview');

    await nav.load({ enabled: true, hierarchy: { nodes: [] } });
    await addGroup.focus();
    for (let press = 0; press < 2; press += 1) {
      await page.keyboard.press('Enter');
      await page.keyboard.press('Escape');
      await addGroup.focus();
    }
    assert.equal(await order(), 'group group');
    quiet();
  });

  test('a page without a translation shows the name typed for another language', async () => {
    const translated = 'manage_users';
    await page.route('**/e2e-settings-steps/navbar/', async (route) => {
      const answer = await route.fetch();
      const body = await answer.text();
      const entry = /&quot;url_name&quot;: &quot;options_view&quot;.*?&quot;label_translated&quot;: true/s;
      assert.match(body, entry);
      await route.fulfill({ response: answer, body: body.replace(entry, (found) => found.replace(/true$/, 'false')) });
    });
    try {
      const labels = { ar: 'اسم' };
      const nav = await onPage('navbar', { enabled: true, hierarchy: { nodes: [page_(translated, [], { labels }), page_('options_view', [], { labels }), page_('options_view')] } });
      assert.deepEqual(await page.locator(`${nav.builder} [data-tree-list] .dlux-tree__label`).allTextContents(), ['User Management', 'اسم', 'Preferences']);
      quiet();
    } finally { await page.unroute('**/e2e-settings-steps/navbar/'); }
  });

  test('without the code for moving, the builders say so and the root can be chosen', async () => {
    const apart = await ctx.newPage();
    try {
      await apart.route('**/sortable/js/**', (route) => route.abort());
      for (const [language, words] of [['en', 'The lists could not be loaded'], ['ar', 'تعذّر تحميل القوائم']]) {
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
        assert.equal(await prefer(page, { language }), 200);
        for (const step of ['navbar', 'sidebar']) {
          await apart.goto(`${BASE}/e2e-settings-steps/${step}/`, { waitUntil: 'load' });
          const failed = apart.locator('[data-tree-failed]');
          await failed.waitFor();
          assert.match(await failed.innerText(), new RegExp(words));
          assert.equal(await apart.locator('.dlux-tree-builder__pane').first().isVisible(), false);
          await shoot(apart.locator(`[data-${step}-builder]`), `tree-failed-${step}-${language}`);
          if (step === 'sidebar') continue;
          await apart.locator(`${formOf(step)} input[name="navbar_enabled"]`).setChecked(true);
          const select = apart.locator('[data-navbar-root-select]');
          assert.ok(await select.locator('option').count() > 2);
          const stored = async () => JSON.parse(await apart.inputValue('[name="navbar_config"]'));
          const { hierarchy } = await stored();
          await select.selectOption('home');
          assert.deepEqual((await stored()).root, { mode: 'home', url_name: '' });
          assert.deepEqual((await stored()).hierarchy, hierarchy);
        }
      }
    } finally {
      await prefer(page, { language: 'en' });
      await apart.close();
    }
  });

  for (const [language, inward, outward, top] of [['en', 'ArrowRight', 'ArrowLeft', 'Top level'], ['ar', 'ArrowLeft', 'ArrowRight', 'المستوى الأعلى']]) {
    test(`the keyboard does it all in ${language}`, async () => {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
      assert.equal(await prefer(page, { language }), 200);
      try {
        const nav = await onPage('navbar', NAVBAR);
        assert.equal(await page.evaluate(() => document.documentElement.dir), language === 'ar' ? 'rtl' : 'ltr');
        const focused = () => page.evaluate(() => document.activeElement.closest('.dlux-tree__row')?.querySelector('.dlux-tree__note').textContent);
        await nav.grip(2).focus();
        await page.keyboard.press(`Control+${inward}`);
        assert.equal(await nav.order(), 'work[manage_users options_view] reports_overview[user_profile]');
        assert.equal(await focused(), 'user_profile');
        await page.keyboard.press(`Control+${outward}`);
        await page.keyboard.press('ArrowUp');
        await page.keyboard.press('Home');
        assert.equal(await nav.order(), 'user_profile work[manage_users options_view] reports_overview');
        assert.equal(await focused(), 'user_profile');
        const name = await nav.name(0).locator('.dlux-tree__label').innerText();
        await page.waitForFunction((wanted) => Array.from(document.querySelectorAll('.dlux-sortable-live')).some((region) => region.textContent.startsWith(wanted)), `${name}: ${top}`);
        await page.keyboard.press('PageDown');
        assert.equal(await nav.order(), 'work[manage_users options_view user_profile] reports_overview');
        await page.keyboard.press(`Control+${outward}`);
        assert.equal(await nav.order(), 'work[manage_users options_view] user_profile reports_overview', 'out, it stands after what it was in');

        // Enter opens the panel with the focus in it; Escape gives it back.
        await nav.name(0).focus();
        await page.keyboard.press('Enter');
        assert.equal(await page.evaluate(() => document.activeElement.closest('[data-inspector-field]')?.dataset.inspectorField), 'label-en');
        await page.keyboard.press('Escape');
        assert.equal(await nav.panel.isVisible(), false);
        assert.equal(await nav.name(0).evaluate((element) => element === document.activeElement), true);

        // A button of the panel keeps the focus while it can be pressed again.
        await nav.name(2).click();
        const up = page.locator(`${nav.builder} [data-inspector-action="move-up"]`);
        await up.focus();
        await page.keyboard.press('Enter');
        assert.equal(await up.evaluate((element) => element === document.activeElement), true);
        assert.equal(await nav.order(), 'work[manage_users options_view] reports_overview user_profile');

        // What was pressed in the list stays under the finger.
        await nav.system();
        await nav.offer('control_panel').focus();
        await page.keyboard.press('Enter');
        await page.keyboard.press('Enter');
        assert.match(await nav.order(), /control_panel control_panel/);
        // A button that goes away or switches off hands the focus on.
        await nav.name(0).focus();
        await page.keyboard.press('Enter');
        await page.keyboard.press('Escape');
        await nav.part('into-top').focus();
        await page.keyboard.press('Enter');
        assert.equal(await nav.part('into').isVisible(), false);
        assert.equal(await page.evaluate(() => document.activeElement.matches('.dlux-tree-catalog__add')), true);
        // Keys never take an entry out of the tree.
        await nav.load({ enabled: true, hierarchy: { nodes: [page_('manage_users')] } });
        await nav.grip(0).focus();
        for (const key of ['PageDown', 'PageUp', 'End', 'ArrowDown', `Control+${outward}`]) await page.keyboard.press(key);
        assert.equal(await nav.order(), 'manage_users');
        quiet();
      } finally { await prefer(page, { language: 'en' }); }
    });
  }

  test('Remove All says so and hands the focus on', async () => {
    const side = await onPage('sidebar', SIDEBAR);
    await side.part('remove-all').focus();
    await page.keyboard.press('Enter');
    assert.equal(await side.order(), '');
    await said(page, 'All entries removed');
    assert.equal(await side.part('add-group').evaluate((button) => button === document.activeElement), true);
    quiet();
  });

  test('looking, choosing and a drag that ends where it began change nothing', async () => {
    for (const [step, config] of [['navbar', NAVBAR], ['sidebar', SIDEBAR]]) {
      const built = await onPage(step);
      await built.load(config);
      const before = await page.inputValue(`[name="${step}_config"]`);
      await built.system();
      await built.part('search').fill('user');
      await built.part('search').fill('');
      await built.name(0, 0).click();
      await built.press('clear-selection');
      await drag(page, built.grip(0, 0), built.line(0, 0), [0.6, 0.7]);
      await hold(page, built.grip(1), built.line(0), [0.4, 0.2]);
      await page.keyboard.press('Escape');
      await page.mouse.up();
      assert.equal(await page.inputValue(`[name="${step}_config"]`), before, step);
      assert.deepEqual(await nothingLeft(page), CLEAN);
    }
    quiet();
  });

  test('search and the switches narrow what can be added', async () => {
    const nav = await onPage('navbar', NAVBAR);
    await nav.part('search').fill('backup');
    assert.equal(await page.locator(`${nav.builder} .dlux-tree-catalog__add`).count(), 0);
    assert.equal(await nav.part('catalog-empty').isVisible(), true);
    await nav.system();
    assert.deepEqual(await page.locator(`${nav.builder} .dlux-tree-catalog .dlux-tree__note`).allTextContents(), ['system_backup_page']);
    assert.equal(await nav.part('catalog-empty').isVisible(), false);
    quiet();
  });

  test('in the settings window Escape ends the drag, then the panel, then the window', async () => {
    const nav = await inWindow('navbar');
    await nav.load(NAVBAR);
    const guard = () => page.evaluate((selector) => window.dluxUnsavedGuard.isDirty(document.querySelector(`${selector} form`)), MODAL);
    const before = await nav.order();
    await nav.grip(1).scrollIntoViewIfNeeded();
    await hold(page, nav.grip(1), nav.line(0), [0.4, 0.2]);
    await page.keyboard.press('Escape');
    await page.mouse.up();
    assert.equal(await nav.order(), before);
    assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
    await nav.name(1).click();
    assert.equal(await nav.panel.isVisible(), true);
    await shoot(page, 'tree-window-panel');
    await page.keyboard.press('Escape');
    assert.equal(await nav.panel.isVisible(), false);
    assert.equal(await page.locator(`${MODAL}.show`).count(), 1);
    await drag(page, nav.grip(1), nav.line(0), [0.4, 0.1]);
    assert.equal(await nav.order(), 'reports_overview work[manage_users options_view] user_profile');
    assert.equal(await guard(), true);
    quiet();
  });

  test('switched off, the builder is only looked at', async () => {
    const nav = await onPage('navbar', NAVBAR);
    await nav.system();
    await page.locator(`${formOf('navbar')} input[name="navbar_enabled"]`).setChecked(false);
    const before = await nav.order();
    await nav.grip(1).focus();
    await page.keyboard.press('ArrowUp');
    await page.keyboard.press('Control+ArrowRight');
    await nav.name(1).focus();
    await page.keyboard.press('Enter');
    await nav.offer('control_panel').focus();
    await page.keyboard.press('Enter');
    assert.equal(await nav.order(), before);
    assert.equal(await nav.panel.isVisible(), false);
    quiet();
  });

  test('two builders on one page do not touch each other', async () => {
    await page.goto(`${BASE}/e2e-settings-steps/sidebar+navbar/`, { waitUntil: 'load' });
    await ready(page);
    const [side, nav] = ['sidebar', 'navbar'].map((step) => parts(page, step, formOf(step)));
    await page.locator(`${formOf('navbar')} input[name="navbar_enabled"]`).setChecked(true);
    await side.load(SIDEBAR);
    await nav.load(NAVBAR);
    await side.name(1).click();
    await nav.name(1).click();
    assert.deepEqual([await side.panel.isVisible(), await nav.panel.isVisible()], [false, true]);
    await nav.input('label-en').fill('Numbers');
    await page.keyboard.press('Escape');
    const before = [await side.order(), await nav.order()];
    await side.grip(2).focus();
    for (let press = 0; press < 3; press += 1) await page.keyboard.press('PageDown');
    assert.deepEqual([await side.order(), await nav.order()], before, 'the lists of the other builder are not in reach');
    await nav.grip(0).focus();
    await page.keyboard.press('End');
    assert.deepEqual([await side.order(), await nav.order()], [before[0], 'reports_overview user_profile work[manage_users options_view]']);
    quiet();
  });

  test('a finger on a phone drags by the grip, holds a name, and otherwise scrolls and taps', async () => {
    const phone = await phoneOf(browser, ctx);
    const small = await phone.newPage();
    const failed = [];
    small.on('pageerror', (error) => failed.push(String(error)));
    try {
      for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
        await small.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
        assert.equal(await prefer(small, { language, theme }), 200);
        const nav = await onPage('navbar', NAVBAR, small);
        await nav.system();
        const touch = await finger(small);
        // Away from the edges of the screen, where a drag scrolls.
        await nav.part('list').evaluate((list) => list.scrollIntoView({ block: 'center' }));
        await touch.slide(await centre(nav.grip(2)), await centre(nav.line(1), 0.1, 0.5));
        assert.equal(await nav.order(), 'work[manage_users options_view] user_profile reports_overview', language);

        // Into a page, by the place it shows during the drag.
        const end = language === 'ar' ? 0.15 : 0.85;
        await touch.slide(await centre(nav.grip(2)), await centre(nav.line(1), 0.5, end), { stay: 100 });
        assert.equal(await nav.order(), 'work[manage_users options_view] user_profile[reports_overview]', language);

        // Held, the name drags too; a quick slide on it scrolls.
        await touch.slide(await centre(nav.name(1, 0)), await centre(nav.line(0, 0), 0.1, 0.5), { rest: 550 });
        assert.equal(await nav.order(), 'work[reports_overview manage_users options_view] user_profile', language);
        const kept = await nav.order();
        await touch.slide(await centre(nav.name(1)), await centre(nav.line(0), 0.1, 0.5));
        assert.equal(await nav.order(), kept, language);

        await nav.name(0).tap();
        assert.equal(await nav.panel.isVisible(), true);
        await shoot(small, `tree-phone-${language}-${theme}`);
        const outside = () => small.evaluate((builder) => Array.from(document.querySelectorAll(`${builder} *`)).filter((element) => {
          const { width, left, right } = element.getBoundingClientRect();
          return width && element.checkVisibility() && (left < -1 || right > innerWidth + 1);
        }).map((element) => element.className), nav.builder);
        assert.deepEqual(await outside(), [], language);
        await nav.offer('control_panel').scrollIntoViewIfNeeded();
        await nav.offer('control_panel').tap();
        assert.match(await nav.order(), /^work\[reports_overview manage_users options_view control_panel\]/, language);

        // Seven levels still show a name and a grip that a finger can take.
        await nav.load({ enabled: true, hierarchy: { nodes: chain(['A', 'B', 'C', 'D', 'E', 'F', 'Seventh']) } });
        const last = await nav.name(0, 0, 0, 0, 0, 0, 0).evaluate((name) => {
          const label = name.querySelector('.dlux-tree__label');
          return [label.scrollWidth <= label.clientWidth + 1, name.closest('.dlux-tree__row').getBoundingClientRect().height >= 44];
        });
        assert.deepEqual(last, [true, true], language);
        assert.deepEqual(await outside(), [], language);
        await shoot(small, `tree-phone-seven-${language}-${theme}`);
      }
      assert.deepEqual(failed, []);
    } finally {
      await prefer(small, { language: 'en', theme: 'light' }).catch(() => {});
      await phone.close();
    }
  });

  test('every text of the builders is readable in every theme', async () => {
    const failures = [];
    for (const [step, config] of [['navbar', NAVBAR], ['sidebar', { ...SIDEBAR, entries: [...SIDEBAR.entries, folder('Bare', [])] }]]) {
      const built = await onPage(step, config);
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await built.system();
      await built.name(1).click();
      for (const theme of THEMES) {
        await page.evaluate((name) => window.setTheme(name), theme);
        await page.waitForTimeout(600);
        await shoot(page.locator(`${built.builder} [data-tree-builder]`), `tree-${step}-${theme}`);
        for (const [element, found] of Object.entries(await page.evaluate(faintText, built.builder))) {
          failures.push(`${step} ${theme} ${found.ratio} ${element} "${found.text}" ${found.color} on ${found.on}`);
        }
        for (const white of await page.evaluate(whiteBoxes, built.builder)) failures.push(`${step} ${theme} ${white}`);
      }
    }
    await page.evaluate(() => window.setTheme('light'));
    assert.deepEqual(failures, [], failures.join('\n'));
    quiet();
  });
});

describe('the ribbon builder', { concurrency: 1 }, () => {
  before(async () => {
    server = await startServer();
    ({ ctx, page, errors } = await loggedInPage(browser));
    await page.setViewportSize({ width: 1280, height: 1400 });
  }, { timeout: 120000 });
  after(async () => { await ctx?.close(); await server?.stop(); });

  const pills = (on, host, row = 0) => on.locator('[data-model]').filter({ has: on.locator('[data-model-key]', { hasText: new RegExp(`^${host}$`) }) })
    .locator('.dlux-ribbon-builder__pills').nth(row).locator('.dlux-ribbon-builder__pill');
  const names = (locator) => locator.allInnerTexts().then((all) => all.map((name) => name.trim()));
  async function openRibbon(on = page) {
    await on.goto(`${BASE}/e2e-settings-steps/ribbon/`, { waitUntil: 'networkidle' });
    await ready(on);
    await on.locator('[data-ribbon-system-toggle]').check();
  }

  test('tabs and buttons move by mouse and keys, each within its own row', async () => {
    await openRibbon();
    const before = await page.inputValue('[name="ribbon_config"]');
    const buttons = pills(page, 'reports_overview');
    assert.deepEqual(await names(buttons), ['Print Report', 'Export Entries (XLSX)', 'Create Backup ZIP']);
    await drag(page, buttons.nth(0), buttons.nth(0), [0.8, 0.6]);
    assert.equal(await page.inputValue('[name="ribbon_config"]'), before, 'a drag that ends where it began writes nothing');
    await drag(page, buttons.nth(0), buttons.nth(2), [0.8, 0.5]);
    assert.deepEqual(await names(buttons), ['Export Entries (XLSX)', 'Create Backup ZIP', 'Print Report']);
    assert.equal(await page.locator('.dlux-inspector-shell__panel').isVisible(), false);

    const tabs = pills(page, 'user_activity_log', 1);
    const [first, ...rest] = await names(tabs);
    await tabs.first().focus();
    await page.keyboard.press('End');
    assert.deepEqual(await names(tabs), [...rest, first]);
    assert.equal((await page.evaluate(() => document.activeElement.textContent)).trim(), first, 'the focus goes with it');
    await said(page, `${first}: position 3 of 3`);
    await page.keyboard.press('ArrowLeft');
    assert.deepEqual(await names(tabs), [rest[0], first, rest[1]]);
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('.dlux-inspector-shell__title').innerText(), first);
    quiet();
  });

  test('a finger holds a button and drags it; a quick slide scrolls', async () => {
    const phone = await phoneOf(browser, ctx);
    const small = await phone.newPage();
    try {
      for (const language of ['en', 'ar']) {
        await small.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
        assert.equal(await prefer(small, { language }), 200);
        await openRibbon(small);
        const touch = await finger(small);
        const tabs = pills(small, 'user_activity_log', 1);
        await tabs.first().evaluate((tab) => tab.scrollIntoView({ block: 'center' }));
        const before = await names(tabs);
        const past = language === 'ar' ? 0.1 : 0.9;
        await touch.slide(await centre(tabs.nth(0)), await centre(tabs.nth(1), 0.5, past));
        assert.deepEqual(await names(tabs), before, language);
        await tabs.first().evaluate((tab) => tab.scrollIntoView({ block: 'center' }));
        await touch.slide(await centre(tabs.nth(0)), await centre(tabs.nth(1), 0.5, past), { rest: 550 });
        assert.deepEqual(await names(tabs), [before[1], before[0], before[2]], language);
        await shoot(small, `tree-ribbon-phone-${language}`);
      }
    } finally {
      await prefer(small, { language: 'en' }).catch(() => {});
      await phone.close();
    }
  });
});

describe('a closed settings window', { concurrency: 1 }, () => {
  before(async () => {
    server = await startServer();
    ({ ctx, page, errors } = await loggedInPage(browser));
  }, { timeout: 120000 });
  after(async () => { await ctx?.close(); await server?.stop(); });

  test('leaves no list of the ribbon builder behind', async () => {
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.seenRows = []; });
    const running = () => page.evaluate(() => window.seenRows.filter((row) => window.DluxSortable.get(row)).length);
    for (let opening = 0; opening < 3; opening += 1) {
      // The window shows what it held until the new content is there.
      await page.evaluate(() => document.querySelector('[data-ribbon-builder]')?.setAttribute('data-seen', ''));
      await page.click('.dlux-system-settings-tile[data-dlux-settings-step="ribbon"]');
      await page.waitForSelector(`${MODAL} [data-ribbon-builder]:not([data-seen])`);
      await page.locator(`${MODAL} [data-ribbon-system-toggle]`).check();
      await page.waitForFunction((modal) => {
        const rows = Array.from(document.querySelectorAll(`${modal} .dlux-ribbon-builder__pills`));
        return rows.length && window.DluxSortable && window.DluxSortable.get(rows[0]);
      }, MODAL);
      const shown = await page.evaluate((modal) => {
        const rows = Array.from(document.querySelectorAll(`${modal} .dlux-ribbon-builder__pills`));
        window.seenRows.push(...rows);
        return rows.length;
      }, MODAL);
      assert.equal(await running(), shown, `opening ${opening + 1}`);
      await page.locator(`${MODAL} .btn-close`).first().click();
      await page.waitForSelector(`${MODAL}.show`, { state: 'detached' });
    }
    quiet();
  });
});

describe('in the first setup', { concurrency: 1 }, () => {
  before(async () => { server = await startServer({ configured: false }); }, { timeout: 120000 });
  after(async () => { await ctx?.close(); await server?.stop(); });

  test('both builders work, one step after the other', async () => {
    ({ ctx, page, errors } = await loggedInPage(browser));
    await openWizard(page);
    const box = '.dlux-system-setup-form';
    const goTo = (slug) => page.evaluate((name) => {
      const { dluxSetupStepIndex } = document.querySelector(`[data-dlux-setup-step="${name}"]`).dataset;
      document.querySelector(`[data-dlux-wizard-step-target="${dluxSetupStepIndex}"]`).click();
    }, slug);
    const [side, nav] = ['sidebar', 'navbar'].map((step) => parts(page, step, box));
    await goTo('sidebar');
    await side.load(SIDEBAR);
    await side.grip(1).scrollIntoViewIfNeeded();
    await drag(page, side.grip(1), side.line(0, 0), [0.4, 0.1]);
    assert.equal(await side.order(), 'people[reports_overview manage_users options_view] work[user_activity_log]');
    // The click that the release of a drag makes is swallowed; this one comes from a script.
    await page.waitForTimeout(100);
    await goTo('navbar');
    await page.locator(`${box} input[name="navbar_enabled"]`).evaluate((input) => input.click());
    assert.equal(await nav.order(), 'people[reports_overview manage_users options_view] work[user_activity_log]', 'the navbar starts from the sidebar');
    await nav.grip(1).waitFor();
    await nav.grip(1).focus();
    await page.keyboard.press('Control+ArrowRight');
    assert.equal(await nav.order(), 'people[reports_overview manage_users options_view work[user_activity_log]]');
    quiet();
  });
});
