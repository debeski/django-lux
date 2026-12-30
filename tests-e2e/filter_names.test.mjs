// The name of a filter stands inside its field: large while the field is empty, small at its top with a value or
// the focus (forms/css/form_fields.css). In a plain filter bar and in the ribbon.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { phoneOf, prefer } from './drag.mjs';
import { faintText } from './faint_text.mjs';
import { THEMES } from './routes.mjs';

const BARS = ['plain', 'ribbon'];
const FULL = 'keyword=boxes&year=2025&state=open&paid=true&city=Oslo&sent__gte=2026-01-01&price_min=10&price_max=90&shop=all&ways=sea&marks=new&mine=on';
const address = (bar, query = '') => `${BASE}/e2e-filters/${bar}/?ribbon_advanced_trigger=always&${query}`;
const FORM = 'form.dlux-filter';
const field = (page, name) => page.locator(`${FORM} [name="${name}"]`);

let server, browser, ctx, page, errors;
before(async () => {
  server = await startServer({ environment: { DLUX_E2E_INPLACE_PAGES: '1' } });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
  await page.setViewportSize({ width: 1280, height: 1000 });
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

/** Go to a filter bar; on a phone the ribbon has all but the search behind Filters. */
async function show(on, where) {
  await on.goto(where, { waitUntil: 'networkidle' });
  const filters = on.locator('[data-dlux-ribbon-filters]');
  if (await filters.isVisible() && await filters.getAttribute('aria-expanded') === 'false') await filters.click();
}

/** Every field with a name in it: how the name is drawn, whether the value shows, and whether one covers the other. */
const names = (on) => on.evaluate(async (form) => {
  document.getAnimations().forEach((animation) => animation.finish());
  return Object.fromEntries([...document.querySelectorAll(`${form} .dlux-filter-field`)].map((box) => {
    const control = box.querySelector('input, select');
    const label = box.querySelector('.dlux-filter-name');
    const [around, name] = [control, label.firstElementChild].map((node) => node.getBoundingClientRect());
    const style = getComputedStyle(control);
    const size = parseFloat(style.fontSize);
    const zoom = around.height / control.offsetHeight;
    const middle = around.top + zoom * (control.offsetHeight + parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)) / 2;
    const rtl = document.dir === 'rtl';
    return [control.name, {
      text: label.innerText, tied: label.htmlFor === control.id,
      small: label.getBoundingClientRect().height < label.offsetHeight * zoom * 0.9,
      hidden: control.matches('select') && style.webkitTextFillColor === 'rgba(0, 0, 0, 0)',
      size: [Math.round(around.width), Math.round(around.height)],
      inside: name.top >= around.top && name.bottom <= around.bottom && name.left >= around.left && name.right <= around.right,
      level: Math.abs((name.top + name.bottom) / 2 - (around.top + around.bottom) / 2) < 1,
      start: Math.round(rtl ? around.right - name.right : name.left - around.left),
      clear: middle - size * zoom * 0.42 - name.bottom, room: around.bottom - middle - size * zoom * 0.5,
      cut: label.firstElementChild.scrollWidth > label.firstElementChild.clientWidth + 1,
    }];
  }));
}, FORM);

const good = (drawn, small, at) => {
  assert.equal(Object.keys(drawn).length, 9, at);
  for (const [name, one] of Object.entries(drawn)) {
    const said = `${at} ${name} ${JSON.stringify(one)}`;
    assert.equal(one.small, small(name), said);
    assert.ok(one.inside && one.tied && !one.cut && Math.abs(one.start - 13) <= 7, said);
    if (one.small) assert.ok(!one.hidden && one.clear > -2.5 && one.room > 0, said);
    else assert.ok(one.level, said);
  }
};

test('large while nothing is in the field, small with a value, and no field changes its size', async () => {
  for (const language of ['en', 'ar']) for (const form_density of ['dense', 'balanced', 'roomy']) {
    assert.equal(await prefer(page, { language, form_density }), 200);
    for (const width of [1280, 390, 320]) {
      const own = await browser.newContext({ viewport: { width, height: 900 }, hasTouch: width < 700, isMobile: width < 700, storageState: await ctx.storageState() });
      try {
        const on = await own.newPage();
        for (const bar of BARS) {
          const at = `${language} ${form_density} ${width} ${bar}`;
          await show(on, address(bar, 'dlux_match=words'));
          assert.equal(await on.getAttribute('body', 'data-dlux-form-density') || 'balanced', form_density);
          const empty = await names(on);
          good(empty, () => false, at);
          assert.ok(['year', 'state', 'paid', 'shop'].every((name) => empty[name].hidden), at);
          assert.equal(await on.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, at);
          // The same page, filled without a load.
          await on.evaluate((form) => Object.entries({ year: '2025', state: 'open', paid: 'true', shop: 'all', city: 'Oslo', sent__gte: '2026-01-01', sent__lte: '2026-02-01', price_min: '10', price_max: '90' })
            .forEach(([name, value]) => { document.querySelector(`${form} [name="${name}"]`).value = value; }), FORM);
          const filled = await names(on);
          good(filled, () => true, at);
          for (const name of Object.keys(empty)) assert.deepEqual(filled[name].size, empty[name].size, `${at} ${name}`);
          const search = await field(on, 'keyword').boundingBox();
          assert.ok(search.width >= 100, `${at}: the search is ${search.width} wide`);
        }
      } finally { await own.close(); }
    }
  }
  await prefer(page, { language: 'en', form_density: 'balanced' });
});

test('the focus makes the name small and shows "All"; the list offers it', async () => {
  for (const bar of BARS) {
    await page.goto(address(bar), { waitUntil: 'networkidle' });
    const before = await names(page);
    for (const name of ['state', 'paid', 'city', 'price_max']) {
      await field(page, name).focus();
      const now = await names(page);
      good(now, (one) => one === name, bar);
      assert.deepEqual(now[name].size, before[name].size);
    }
    assert.deepEqual(await field(page, 'state').locator('option').allTextContents(), ['All', 'Open', 'Closed']);
    assert.deepEqual(await field(page, 'shop').locator('option').allTextContents(), ['Shop', 'All', 'North']);
    assert.deepEqual(await field(page, 'state').locator('option').evaluateAll((all) => all.map((one) => getComputedStyle(one).webkitTextFillColor === getComputedStyle(one).color)), [true, true, true]);
  }
});

test('a choice is sent, and "All" takes it back', async () => {
  await page.goto(address('ribbon'), { waitUntil: 'networkidle' });
  await field(page, 'paid').selectOption('true');
  await page.waitForURL(/paid=true/);
  await page.waitForLoadState('networkidle');
  assert.equal((await names(page)).paid.small, true);
  assert.equal(await page.locator('.dlux-filter-clear').count(), 1);
  await field(page, 'paid').selectOption({ label: 'All' });
  await page.waitForURL(/paid=(&|$)/);
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.activeElement.blur());
  assert.equal((await names(page)).paid.small, false);
  assert.equal(await page.locator('.dlux-filter-clear').count(), 0, 'nothing chosen is no filter');
});

test('a screen reader hears each name once', async () => {
  for (const bar of BARS) {
    await page.goto(address(bar, FULL), { waitUntil: 'networkidle' });
    const heard = (await page.locator(FORM).ariaSnapshot()).split('\n').filter((line) => !line.includes('- option')).join('\n');
    for (const name of ['Year', 'State', 'Paid', 'City', 'Sent (From)', 'Sent (To)', 'Price (Least)', 'Price (Most)', 'Shop', 'Ways']) {
      assert.equal(heard.split(name).length - 1, 1, `${bar} ${name}\n${heard}`);
    }
    for (const [role, name] of [['combobox', 'State'], ['textbox', 'City'], ['listbox', 'Ways'], ['group', 'Marks'], ['checkbox', 'Only mine']]) {
      assert.equal(await page.locator(FORM).getByRole(role, { name, exact: true }).count(), 1, name);
    }
  }
});

test('readable in every theme, with high contrast and large text, empty and filled', async () => {
  for (const theme of THEMES) {
    await prefer(page, { theme });
    for (const bar of BARS) for (const query of ['', FULL]) {
      await page.goto(address(bar, query), { waitUntil: 'networkidle' });
      assert.deepEqual(await page.evaluate(faintText, `${FORM} .row`), {}, `${theme} ${bar} ${query && 'filled'}`);
      const [chosen, other] = await field(page, 'ways').locator('option').evaluateAll((all) => all.map((one) => getComputedStyle(one).backgroundColor));
      assert.equal(chosen !== other, !!query, `${theme}: the chosen entry is seen`);
    }
  }
  await prefer(page, { theme: 'light' });
  for (const modes of [['high-contrast'], ['large-text']]) {
    const own = await browser.newContext({ viewport: { width: 1280, height: 900 }, storageState: await ctx.storageState() });
    try {
      await own.addInitScript((list) => localStorage.setItem('accessibilityMode', JSON.stringify(list)), modes);
      const on = await own.newPage();
      for (const bar of BARS) {
        await on.goto(address(bar), { waitUntil: 'networkidle' });
        assert.equal(await on.evaluate((mode) => document.documentElement.classList.contains(`accessibility-${mode}`), modes[0]), true);
        const empty = await names(on);
        assert.ok(Object.values(empty).every((one) => !one.small && one.inside && one.level), `${modes} ${bar} ${JSON.stringify(empty)}`);
        await on.goto(address(bar, FULL), { waitUntil: 'networkidle' });
        const edges = await on.locator('.dlux-filter-frame, .dlux-filter-check').evaluateAll((all) => all.map((one) => getComputedStyle(one).borderTopWidth));
        if (modes[0] === 'high-contrast') assert.deepEqual(edges, ['2px', '2px', '2px']);
        const filled = await names(on);
        assert.ok(Object.entries(filled).every(([name, one]) => (one.small && one.inside && one.clear > -3) || name === 'sent__lte'), `${modes} ${bar} ${JSON.stringify(filled)}`);
      }
    } finally { await own.close(); }
  }
});

test('the keyboard is seen on a list of several choices, in every theme', async () => {
  const drawn = (on) => on.locator(`${FORM} .dlux-filter-frame`, { has: on.locator('select') }).evaluate((frame) => {
    const [outer, inner] = [frame, frame.querySelector('select')].map((node) => getComputedStyle(node));
    return { style: outer.outlineStyle, width: parseFloat(outer.outlineWidth), inner: inner.outlineStyle };
  });
  try {
    for (const theme of THEMES) {
      await prefer(page, { theme });
      for (const bar of BARS) {
        await page.goto(address(bar), { waitUntil: 'networkidle' });
        await field(page, 'shop').focus();
        assert.equal((await drawn(page)).style, 'none', `${theme} ${bar}`);
        await page.keyboard.press('Tab');
        assert.equal(await page.evaluate(() => document.activeElement.name), 'ways');
        const seen = await drawn(page);
        assert.ok(seen.style === 'solid' && seen.width >= 2 && seen.inner === 'none', `${theme} ${bar} ${JSON.stringify(seen)}`);
      }
    }
  } finally { await prefer(page, { theme: 'light' }); }
});

test('the drop-downs of a date stand apart in one frame, and "All" is large as a name for any yes or no', async () => {
  for (const width of [1280, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const bar of BARS) {
      await show(page, address(bar, 'odd=1'));
      for (const part of ['month', 'day', 'year']) {
        const one = field(page, `born_${part}`);
        await one.scrollIntoViewIfNeeded();
        assert.equal(await one.evaluate((node) => {
          const box = node.getBoundingClientRect();
          return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === node;
        }), true, `${bar} ${width} ${part}`);
      }
      assert.equal(await page.getByRole('group', { name: 'Born', exact: true }).locator('select').count(), 3);
      assert.equal((await names(page)).sure.small, false);
    }
  }
  await page.setViewportSize({ width: 1280, height: 1000 });
});

test('with the colours of the system no name lies over a value', async () => {
  await page.emulateMedia({ forcedColors: 'active' });
  try {
    for (const bar of BARS) {
      await page.goto(address(bar), { waitUntil: 'networkidle' });
      good(await names(page), () => true, bar);
    }
  } finally { await page.emulateMedia({ forcedColors: null }); }
});

test('a wide search stays in its card with large text on a small phone', async () => {
  const own = await browser.newContext({ viewport: { width: 320, height: 900 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
  try {
    await own.addInitScript(() => localStorage.setItem('accessibilityMode', '["large-text"]'));
    const on = await own.newPage();
    for (const language of ['en', 'ar']) {
      await prefer(page, { language });
      for (const [bar, layout] of [['plain', ''], ['ribbon', ''], ['ribbon', 'compact'], ['ribbon', 'stacked']]) {
        await show(on, address(bar, `ribbon_layout=${layout}`));
        await field(on, 'keyword').focus();
        const [form, search, words] = await Promise.all([bar === 'plain' ? FORM : '.dlux-ribbon-header', `${FORM} [name="keyword"]`, `${FORM} .dlux-search-match`].map((one) => on.locator(one).boundingBox()));
        const at = `${language} ${bar} ${layout} ${JSON.stringify([form, search, words])}`;
        // In a field this narrow the icon of a ribbon waits for the first search.
        assert.equal(Boolean(words), bar === 'plain', at);
        for (const one of [search, words].filter(Boolean)) assert.ok(one.x >= form.x - 1 && one.x + one.width <= form.x + form.width + 1, at);
        assert.ok(search.width >= 100, at);
        await on.evaluate(() => document.activeElement.blur());
        assert.ok(Object.values(await names(on)).every((one) => !one.small && one.inside && one.level), at);
      }
    }
  } finally {
    await prefer(page, { language: 'en' });
    await own.close();
  }
});

test('the date picker opens at the field and its date stands under the name', async () => {
  for (const bar of BARS) {
    await page.goto(address(bar), { waitUntil: 'networkidle' });
    const input = field(page, 'sent__gte');
    await input.click();
    const calendar = page.locator('.datepicker.active .datepicker-picker');
    await calendar.waitFor();
    const [around, box] = [await calendar.boundingBox(), await input.boundingBox()];
    assert.ok(around.x < box.x + box.width && around.x + around.width > box.x && Math.min(Math.abs(around.y - box.y - box.height), Math.abs(around.y + around.height - box.y)) < 16, JSON.stringify([around, box]));
    assert.equal((await names(page)).sent__gte.small, true);
    await page.locator('.datepicker.active .datepicker-cell.day:not(.prev):not(.next)', { hasText: /^10$/ }).click();
    await page.evaluate(() => document.activeElement.blur());
    assert.match(await input.inputValue(), /-10$/);
    const now = await names(page);
    good(now, (name) => name === 'sent__gte', bar);
  }
});

test('a drop-down that a script puts in the place of the browser\'s own keeps the small name', async () => {
  await page.goto(address('plain'), { waitUntil: 'networkidle' });
  const small = await page.evaluate((form) => {
    const select = document.querySelector(`${form} [name="state"]`);
    const own = document.createElement('div');
    own.className = 'ts-wrapper form-select';
    own.textContent = 'All';
    select.after(own);
    select.classList.add('visually-hidden');
    return getComputedStyle(select.parentElement.querySelector('.dlux-filter-name')).transform !== 'none';
  }, FORM);
  assert.equal(small, true);
});

test('a phone, the compact and the stacked ribbon draw them alike', async () => {
  const phone = await phoneOf(browser, ctx);
  try {
    const on = await phone.newPage();
    for (const query of ['', FULL]) {
      await show(on, address('ribbon', query));
      good(await names(on), (name) => !!query && name !== 'sent__lte', `phone ${query}`);
    }
  } finally { await phone.close(); }
  for (const layout of ['compact', 'stacked']) {
    await page.goto(address('ribbon', `ribbon_layout=${layout}&${FULL}`), { waitUntil: 'networkidle' });
    good(await names(page), (name) => name !== 'sent__lte', layout);
  }
});

test('without scripts the names are the same, and a printed page has no filters', async () => {
  const own = await browser.newContext({ viewport: { width: 1280, height: 900 }, javaScriptEnabled: false, storageState: await ctx.storageState() });
  try {
    const on = await own.newPage();
    for (const bar of BARS) {
      await on.goto(address(bar, 'state=open'));
      const shifts = await on.locator(`${FORM} .dlux-filter-name`).evaluateAll((all) => Object.fromEntries(all.map((one) => [one.htmlFor, getComputedStyle(one).transform !== 'none'])));
      assert.deepEqual([shifts.id_state, shifts.id_year, shifts.id_city], [true, false, false]);
      await on.emulateMedia({ media: 'print' });
      assert.equal(await on.locator(FORM).isVisible(), false);
      await on.emulateMedia({ media: 'screen' });
    }
  } finally { await own.close(); }
});

test('the page keeps its console clean', () => { assert.deepEqual(errors, []); });
