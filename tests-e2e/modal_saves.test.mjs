// A save in the dynamic modal redraws the page's table without a page load, and
// loads the page again when the table alone would not show the save.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { CREDENTIALS } from './routes.mjs';

let server;
let browser;
before(async () => {
  server = await startServer({ environment: { DLUX_E2E_MODAL_SAVES: '1' } });
  browser = await chromium.launch();
}, { timeout: 120000 });
after(async () => {
  await browser?.close();
  await server?.stop();
});

const MODAL = '#universalDynamicModal';
const NO_ANSWER = 'The server did not answer, so this may already be saved. Check before you save again.';
const rows = (page) => page.locator('#mainContent .dlux-data-table tbody tr td:first-child').allInnerTexts();

/** Open `path` and mark the document, so a page load is noticed. */
async function open(page, path) {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
  await page.evaluate(() => {
    window.__sameDocument = true;
    window.__refreshed = [];
    document.addEventListener('dlux:table-refreshed', (event) => window.__refreshed.push(event.detail.model));
  });
}
const kept = (page) => page.evaluate(() => window.__sameDocument === true);

async function form(page, trigger) {
  await page.click(trigger);
  await page.waitForSelector(`${MODAL}.show form [name="name"]`);
}

async function save(page, name, { more = false } = {}) {
  if (more) {
    await page.evaluate((modal) => {
      const button = Object.assign(document.createElement('button'), { type: 'submit', name: 'save_add_more', value: '1', textContent: 'more' });
      document.querySelector(`${modal} form`).append(button);
    }, MODAL);
  }
  await page.fill(`${MODAL} form [name="name"]`, name);
  await page.click(more ? `${MODAL} [name="save_add_more"]` : `${MODAL} [type="submit"]`);
}
async function closed(page) {
  await page.waitForSelector(MODAL, { state: 'hidden' });
  await page.waitForFunction(() => !document.querySelector('.modal-backdrop') && !document.body.classList.contains('modal-open'));
}

test('a save closes the modal and redraws the table on the same page', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await save(page, 'Alpha');
    await page.waitForFunction(() => window.__refreshed.length === 1);
    await closed(page);
    assert.ok((await rows(page)).includes('Alpha'));
    assert.equal(await kept(page), true);
    assert.deepEqual(await page.evaluate(() => window.__refreshed), ['dlux.scope']);
    await page.waitForFunction(() => document.activeElement.classList.contains('dlux-table-shell'));

    await form(page, '#edit');
    await save(page, 'Renamed');
    await page.waitForFunction(() => window.__refreshed.length === 2);
    await closed(page);
    assert.ok((await rows(page)).includes('Renamed'));
    assert.equal(await kept(page), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('the notice of the save appears once and leaves on its own', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await save(page, 'Noticed');
    await page.waitForSelector('#mainContent .dlux-flash');
    assert.equal(await kept(page), true);
    assert.equal(await page.locator('#mainContent .dlux-flash').count(), 1);
    await page.waitForSelector('#mainContent .dlux-flash', { state: 'detached', timeout: 10000 });
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await page.locator('#mainContent .dlux-flash').count(), 0);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('save and add more shows each record and a fresh form without a page load', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    for (const name of ['More one', 'More two']) {
      await save(page, name, { more: true });
      await page.waitForFunction((text) => document.querySelector('#mainContent .dlux-data-table').textContent.includes(text), name);
      await page.waitForFunction((modal) => document.querySelector(`${modal}.show form [name="name"]`)?.value === ''
        && !document.querySelector(`${modal} [name="save_add_more"]`), MODAL);
    }
    assert.equal(await kept(page), true);
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a refused save stays in the modal and touches nothing else', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    const before = await rows(page);
    await form(page, '#add');
    await page.evaluate((modal) => { document.querySelector(`${modal} form`).noValidate = true; }, MODAL);
    await save(page, '');
    await page.waitForSelector(`${MODAL}.show .is-invalid`);
    assert.equal(await kept(page), true);
    assert.deepEqual(await rows(page), before);
  } finally { await ctx.close(); }
});

for (const beside of ['count', 'canvas', 'attribute', 'gone', 'data', 'crumb']) {
  test(`the whole page is shown again when more than the table shows the record (${beside})`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await open(page, `/modal-saves/?with=${beside}`);
      await form(page, '#add');
      await save(page, `Beside ${beside}`);
      await page.locator("#mainContent .dlux-data-table tbody tr", { hasText: `Beside ${beside}` }).waitFor();
      await page.waitForLoadState('networkidle');
      assert.ok((await rows(page)).includes(`Beside ${beside}`));
      // Its notice was already taken by the comparison, and is not lost.
      assert.equal(await page.locator('#mainContent .dlux-flash').count(), 1);
      const total = (await rows(page)).length;
      if (beside === 'count') assert.equal(await page.innerText('#count'), `${total} scopes`);
      if (beside === 'attribute') assert.equal((await page.getAttribute('#ids', 'data-record-ids')).split(',').length, total);
      if (beside === 'data') assert.equal(JSON.parse(await page.textContent('#record-ids')).split(',').length, total);
      if (beside === 'crumb') assert.match(await page.innerText('[data-dlux-navbar]'), new RegExp(`${total} in all`));
      if (beside === 'gone') assert.equal(await page.locator('#gone').count(), 0);
      assert.equal(await page.locator(`${MODAL}.show`).count(), 0);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test('what a script of the page changed does not count as a change by the save', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/?with=scripted');
    for (const name of ['Scripted one', 'Scripted two']) {
      await form(page, '#add');
      await save(page, name);
      await page.waitForFunction((text) => document.querySelector('#mainContent .dlux-data-table').textContent.includes(text), name);
      await closed(page);
      assert.equal(await kept(page), true);
    }
    assert.equal(await page.innerText('h1'), 'Changed by a script');
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a table of another model beside it stays as it is, unless its own data changed', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/?with=people');
    const people = page.locator('.dlux-table-shell[data-dlux-table-model="auth.user"]');
    const address = () => people.locator('[data-personal-columns-launch]').getAttribute('data-dynamic-modal');
    const before = await address();
    await people.evaluate((shell) => { shell.dataset.stays = 'yes'; });
    // The address of the columns button is signed with the time, in seconds.
    await page.waitForTimeout(1100);
    await form(page, '#add');
    await save(page, 'Beside the people');
    await closed(page);
    assert.ok((await rows(page)).includes('Beside the people'));
    assert.equal(await kept(page), true);
    assert.equal(await people.getAttribute('data-stays'), 'yes');
    assert.deepEqual(await page.evaluate(() => window.__refreshed), ['dlux.scope']);
    // It lasts an hour, so the table that stays gets the new one.
    assert.notEqual(await address(), before);
    // Someone adds a person meanwhile.
    const added = await page.evaluate(async () => {
      const body = new FormData();
      Object.entries({ username: 'meanwhile', password1: 'S0me-long-pass-phrase', password2: 'S0me-long-pass-phrase' })
        .forEach(([name, value]) => body.append(name, value));
      const token = document.querySelector('meta[name="csrf-token"]').content;
      return (await fetch('/sys/modals/users/', { method: 'POST', headers: { 'X-CSRFToken': token }, body })).json();
    });
    assert.equal(added.success, true);
    await form(page, '#add');
    await save(page, 'Beside one more');
    await page.waitForFunction(() => document.querySelector('#mainContent')?.textContent.includes('meanwhile'));
    assert.ok((await rows(page)).includes('Beside one more'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('data the form brings for its own scripts does not count either', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await page.evaluate((modal) => {
      const data = Object.assign(document.createElement('script'), { type: 'application/json', textContent: '{"of": "the form"}' });
      document.querySelector(`${modal} form`).append(data);
    }, MODAL);
    await save(page, 'With form data');
    await closed(page);
    assert.ok((await rows(page)).includes('With form data'));
    assert.equal(await kept(page), true);
  } finally { await ctx.close(); }
});

test('a list DjangoLux ships is redrawn when nothing else changed', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    const seen = [];
    for (const path of ['/sys/users/', '/sys/logs/', '/sys/registrations/', '/sys/backup/', '/sys/reports/']) {
      await open(page, path);
      const answers = await page.evaluate(async () => {
        const models = new Set(Array.from(document.querySelectorAll('#mainContent [data-dlux-table-model]'), (shell) => shell.dataset.dluxTableModel));
        const results = {};
        for (const model of models) results[model] = [await window.DluxTables.refresh(model), await window.DluxTables.refresh(model)];
        return results;
      });
      Object.entries(answers).forEach(([model, answer]) => {
        seen.push(model);
        assert.deepEqual(answer, [true, true], `${path} ${model}`);
      });
    }
    assert.deepEqual(seen.sort(), ['auth.user', 'dlux.activitylog', 'dlux.systembackup', 'dlux.systemrestore']);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('the switch below the users follows a save that locks it', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await save(page, 'Scope of a user');
    await closed(page);
    const enable = (enabled) => page.evaluate(async (target) => {
      const button = document.querySelector('#toggleScopes');
      const answer = await fetch(button.dataset.url, {
        method: 'POST', headers: { 'X-CSRFToken': button.dataset.csrf, 'Content-Type': 'application/json' },
        body: JSON.stringify({ target_enabled: target }),
      });
      return (await answer.json()).success;
    }, enabled);
    await open(page, '/sys/users/');
    assert.equal(await enable(true), true);
    await open(page, '/sys/users/');
    assert.equal(await page.isDisabled('#toggleScopes'), false);
    await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/sys/modals/users/', title: 'Add' } } })));
    await page.waitForSelector(`${MODAL}.show form [name="username"]`);
    await page.fill(`${MODAL} [name="username"]`, 'scoped');
    for (const field of ['password1', 'password2']) await page.fill(`${MODAL} [name="${field}"]`, 'S0me-long-pass-phrase');
    await page.evaluate((modal) => {
      const scope = document.querySelector(`${modal} form [name="scope"]`);
      scope.value = Array.from(scope.options).find((option) => option.value).value;
      scope.dispatchEvent(new Event('change', { bubbles: true }));
      scope.form.requestSubmit();
    }, MODAL);
    await page.waitForSelector('#toggleScopes:disabled');
    // The users page is shown again in place.
    assert.equal(await kept(page), true);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('save and add more opens its form again when the whole page is shown again', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/?with=count');
    await form(page, '#add');
    await save(page, 'More by loading', { more: true });
    await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'More by loading' }).waitFor({ state: 'attached' });
    await page.waitForSelector(`${MODAL}.show form [name="name"]`);
    assert.equal(await page.inputValue(`${MODAL} form [name="name"]`), '');
    assert.ok((await rows(page)).includes('More by loading'));
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a control a script may listen to in the table means the whole page again', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await page.evaluate(() => document.querySelector('#mainContent .dlux-data-table tbody td').append(document.createElement('button')));
    await form(page, '#add');
    await save(page, 'Bound');
    await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'Bound' }).waitFor();
    assert.equal(await page.locator('#mainContent .dlux-data-table tbody td > button:not([class])').count(), 0);
  } finally { await ctx.close(); }
});

test('a save without an answer keeps the form and what was typed, says why, and can be sent again', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const notice = page.locator(`${MODAL} [data-dlux-not-saved]`);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    const answers = [(route) => route.abort(), (route) => route.fulfill({ status: 500, body: '<h1>Server Error</h1>' }),
      (route) => route.fulfill({ status: 504, body: '<h1>Gateway Timeout</h1>' }), (route) => route.fulfill({ json: { success: false, error: 'The shelf is locked.' } })];
    let left = [...answers];
    await page.route('**/*', (route) => (route.request().method() === 'POST' && left.length ? left.shift()(route) : route.fallback()));
    for (const words of [NO_ANSWER, 'Not saved (HTTP 500)', NO_ANSWER, 'The shelf is locked.']) {
      await save(page, 'Kept words');
      await notice.filter({ hasText: words }).waitFor();
      assert.equal(await notice.count(), 1);
      const state = await page.evaluate((modal) => {
        const held = document.querySelector(`${modal} form`);
        return { typed: new FormData(held).get('name'), inert: held.inert, off: document.querySelectorAll(`${modal} [type="submit"]:disabled`).length };
      }, MODAL);
      assert.deepEqual(state, { typed: 'Kept words', inert: false, off: 0 });
    }
    await save(page, 'Kept words');
    await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'Kept words' }).waitFor();
  } finally { await ctx.close(); }
});

test('a record that somebody deletes while its window is open: the window says so and keeps what was typed', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await save(page, 'Short-lived');
    const row = page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'Short-lived' });
    await row.waitFor();
    await page.goto(`${BASE}/modal-saves/?with=attribute`, { waitUntil: 'networkidle' });
    const id = (await page.getAttribute('#ids', 'data-record-ids')).split(',').pop();
    await page.evaluate((pk) => { document.querySelector('#edit').dataset.dynamicModal = `/modal-saves/scope/${pk}/`; }, id);
    await form(page, '#edit');
    assert.equal(await page.inputValue(`${MODAL} form [name="name"]`), 'Short-lived');
    const deleted = await page.evaluate(async (pk) => (await fetch(`/sys/scopes/delete/${pk}/`, {
      method: 'POST', headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content, 'X-Requested-With': 'XMLHttpRequest' },
    })).status, id);
    assert.equal(deleted, 200);
    await save(page, 'Typed in vain');
    await page.locator(`${MODAL} [data-dlux-not-saved]`, { hasText: 'Not saved: this record is no longer there.' }).waitFor();
    assert.equal(await page.inputValue(`${MODAL} form [name="name"]`), 'Typed in vain');
  } finally { await ctx.close(); }
});

async function signIn(ctx, { username, password }) {
  const tab = await ctx.newPage();
  await tab.goto(`${BASE}/accounts/login/`, { waitUntil: 'load' });
  await tab.fill('input[name="username"]', username);
  await tab.fill('input[name="password"]', password);
  await Promise.all([tab.waitForURL((url) => !url.pathname.includes('/login/')), tab.click('button[type="submit"]')]);
  await tab.close();
}
const OTHER = { username: 'somebody', password: 'S0me-long-pass-phrase' };

for (const [name, path, opens] of [['a window', '/modal-saves/', '#add'], ['a settings step', '/sys/options/', '[data-dlux-settings-step="search"]']]) {
  test(`signed out meanwhile, ${name} says so and can be saved after signing in again`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    const notice = page.locator(`${MODAL} [data-dlux-not-saved]`);
    const press = () => page.locator(`${MODAL} [type="submit"]:visible`).last().click();
    try {
      await open(page, path);
      await page.evaluate(async ({ username, password }) => {
        const body = new FormData();
        Object.entries({ username, password1: password, password2: password, is_active: 'on' }).forEach(([field, value]) => body.append(field, value));
        const token = document.querySelector('meta[name="csrf-token"]').content;
        await fetch('/sys/modals/users/', { method: 'POST', headers: { 'X-CSRFToken': token }, body });
      }, OTHER);
      await page.click(opens);
      const typed = path === '/modal-saves/' ? `${MODAL}.show [name="name"]` : `${MODAL}.show form input[type="checkbox"]:visible`;
      await page.locator(typed).first().waitFor();
      await page.waitForTimeout(500);
      const field = page.locator(typed).first();
      if (path === '/modal-saves/') await field.fill('Kept while signed out');
      else await field.click();
      const value = await field.evaluate((element) => `${element.checked} ${element.value}`);
      const isKept = async () => assert.equal(await field.evaluate((element) => `${element.checked} ${element.value}`), value);
      const posts = [];
      page.on('request', (request) => { if (request.method() === 'POST' && !/preferences/.test(request.url())) posts.push(request.url()); });

      await ctx.clearCookies({ name: 'sessionid' });
      await press();
      await notice.filter({ hasText: 'You are signed out, so this was not saved. Sign in with your own account in another tab' }).waitFor();
      assert.equal(posts.length, 1);
      await isKept();

      await signIn(ctx, OTHER);
      posts.length = 0;
      await press();
      await notice.filter({ hasText: 'Someone else is signed in now, so this was not saved.' }).waitFor();
      assert.equal(posts.length, 1, 'nothing is saved in the name of another person');
      await isKept();

      await ctx.clearCookies({ name: 'sessionid' });
      await signIn(ctx, CREDENTIALS);
      posts.length = 0;
      await press();
      await page.waitForSelector(MODAL, { state: 'hidden' });
      assert.equal(posts.length, 2, 'once more, with the form token of the new sign-in');
      if (path === '/modal-saves/') await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'Kept while signed out' }).waitFor();
    } finally { await ctx.close(); }
  });
}

test('a save refused again for its form token is sent twice and no more, and never to another site', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const notice = page.locator(`${MODAL} [data-dlux-not-saved]`);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    let asked = 0;
    await page.route('**/modal-saves/scope/', (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      asked += 1;
      return route.fulfill({ status: 403, contentType: 'text/html', body: '<h1>Forbidden</h1>' });
    });
    await save(page, 'Forbidden');
    await notice.filter({ hasText: 'Not saved (HTTP 403)' }).waitFor();
    assert.equal(asked, 2);
    const elsewhere = [];
    page.on('request', (request) => { if (!request.url().startsWith(BASE)) elsewhere.push(request.url()); });
    await page.evaluate((modal) => { document.querySelector(`${modal} form`).setAttribute('action', 'http://127.0.0.1:9/'); }, MODAL);
    await save(page, 'Elsewhere');
    await notice.filter({ hasText: 'did not answer' }).waitFor();
    assert.deepEqual(elsewhere, []);
  } finally { await ctx.close(); }
});

test('the focus goes back to what opened the window, also on a page shown anew', async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  const focused = (selector) => page.waitForFunction((wanted) => document.activeElement.matches(wanted), selector, { timeout: 5000 });
  const byKey = async (selector) => {
    await page.focus(selector);
    await page.keyboard.press('Enter');
    await page.waitForSelector(`${MODAL}.show form`);
    await page.waitForTimeout(500);
  };
  try {
    await open(page, '/modal-saves/');
    await byKey('#add');
    await page.keyboard.press('Escape');
    await closed(page);
    await focused('#add');
    await byKey('#edit');
    await page.focus(`${MODAL} .btn-close`);
    await page.keyboard.press('Enter');
    await closed(page);
    await focused('#edit');

    await open(page, '/sys/options/');
    const tile = '[data-dlux-settings-step="search"]';
    await byKey(tile);
    await page.locator(`${MODAL} [type="submit"]:visible`).last().focus();
    await page.evaluate((selector) => document.querySelector(selector).setAttribute('data-e2e-before', ''), tile);
    await page.keyboard.press('Enter');
    await closed(page);
    await page.waitForSelector(`${tile}:not([data-e2e-before])`);
    await focused(tile);
    assert.equal(await kept(page), true);
    // What the bars around the page show changes with this one, so the page is loaded.
    await byKey(tile);
    await page.locator(`${MODAL} form input[type="checkbox"]:visible`).first().click();
    await page.locator(`${MODAL} [type="submit"]:visible`).last().focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => !window.__sameDocument && document.readyState === 'complete');
    await focused(tile);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
});

test('a save that fails gives the focus back to Save', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    await page.fill(`${MODAL} form [name="name"]`, 'By keys');
    await page.route('**/modal-saves/scope/', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      await new Promise((resolve) => setTimeout(resolve, 300));
      return route.fulfill({ status: 500, body: 'x' });
    });
    await page.focus(`${MODAL} [type="submit"]`);
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate((modal) => document.querySelector(modal).contains(document.activeElement), MODAL), true, 'in the window meanwhile');
    await page.locator(`${MODAL} [data-dlux-not-saved]`).waitFor();
    assert.equal(await page.evaluate(() => document.activeElement.type), 'submit');
  } finally { await ctx.close(); }
});

// Bootstrap ignores a close while the window is still opening.
const still = (page) => page.waitForFunction((modal) => !window.bootstrap.Modal.getInstance(document.querySelector(modal))._isTransitioning, MODAL);
const WAYS = {
  X: (page) => page.click(`${MODAL} .btn-close`),
  Escape: (page) => page.keyboard.press('Escape'),
  backdrop: (page) => page.mouse.click(5, 400),
};
const LOST = 'What you entered in the form you left was not saved. Open it again and enter it once more.';
const ANSWERS = [
  ['stored', null, 'Saved.'],
  ['refused', { json: { success: false, html: '<form method="post"><input name="name" class="is-invalid"></form>' } }, LOST],
  ['failed', { status: 500, body: 'x' }, `${LOST} Not saved (HTTP 500)`],
  ['unanswered', 'none', NO_ANSWER],
];
for (const [index, [answer, reply, words]] of ANSWERS.entries()) {
  test(`closed while it saves, and ${answer}: the page says what became of it`, async () => {
    const { ctx, page } = await loggedInPage(browser);
    try {
      await open(page, '/modal-saves/');
      const ways = index ? Object.keys(WAYS).slice(index - 1, index) : Object.keys(WAYS);
      for (const way of ways) {
        await form(page, '#edit');
        await still(page);
        let send;
        const held = new Promise((resolve) => { send = resolve; });
        await page.route('**/modal-saves/scope/1/', async (route) => {
          if (route.request().method() !== 'POST') return route.fallback();
          await held;
          if (reply === 'none') return route.abort();
          return reply ? route.fulfill(reply) : route.fallback();
        });
        const name = `Closed by ${way} ${answer}`;
        await save(page, name);
        await page.waitForSelector(`${MODAL} form[inert]`, { state: 'attached' });
        await WAYS[way](page);
        await closed(page);
        send();
        if (answer === 'stored') await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: name }).waitFor();
        await page.locator('.alert:visible', { hasText: words }).first().waitFor();
        assert.equal((await rows(page)).includes(name), answer === 'stored');
        assert.equal(await page.locator(`${MODAL}.show`).count(), 0);
        assert.equal(await page.evaluate(() => document.activeElement.id), 'edit');
        assert.equal(await kept(page), true);
        if (answer !== 'stored' && answer !== 'unanswered') {
          await page.waitForTimeout(4000);
          assert.equal(await page.locator('.alert:visible', { hasText: words }).count(), 1, 'it stays until it is read');
        }
        await page.unroute('**/modal-saves/scope/1/');
        await form(page, '#edit');
        await still(page);
        await page.click(`${MODAL} .btn-close`);
        await closed(page);
      }
    } finally { await ctx.close(); }
  });
}

test('a settings step closed while it saves asks nothing afterwards about what was lost', async () => {
  const { ctx, page } = await loggedInPage(browser);
  const step = async () => {
    await page.click('[data-dlux-settings-step="search"]');
    await page.waitForSelector(`${MODAL}.show form[data-dlux-unsaved-baseline]`);
    await still(page);
  };
  try {
    await open(page, '/sys/options/');
    await step();
    await page.locator(`${MODAL} form input[type="checkbox"]:visible`).first().click();
    let send;
    const held = new Promise((resolve) => { send = resolve; });
    await page.route(/\/sys\/settings\/step\/search\//, async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      await held;
      return route.fulfill({ status: 500, body: 'x' });
    });
    await page.locator(`${MODAL} [type="submit"]:visible`).last().click();
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
    send();
    await page.locator('.alert:visible', { hasText: LOST }).waitFor();
    await step();
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
  } finally { await ctx.close(); }
});

test('another window opened while the first one saves is left alone', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/?with=count');
    await form(page, '#edit');
    await still(page);
    let send;
    const held = new Promise((resolve) => { send = resolve; });
    await page.route('**/modal-saves/scope/1/', async (route) => {
      if (route.request().method() === 'POST') await held;
      return route.fallback();
    });
    await save(page, 'First of two');
    await page.click(`${MODAL} .btn-close`);
    await closed(page);
    await form(page, '#add');
    await page.fill(`${MODAL} form [name="name"]`, 'Second of two');
    send();
    await page.locator('.alert:visible', { hasText: 'Saved.' }).waitFor();
    assert.equal(await page.inputValue(`${MODAL} form [name="name"]`), 'Second of two');
    assert.equal(await kept(page), true);
    assert.ok((await rows(page)).includes('First of two'));
  } finally { await ctx.close(); }
});

test('a page that could not be asked for is shown at the second try', async () => {
  const { ctx, page } = await loggedInPage(browser);
  try {
    await open(page, '/modal-saves/');
    await form(page, '#add');
    let refused = false;
    await page.route('**/modal-saves/', (route) => {
      if (refused || route.request().resourceType() !== 'fetch') return route.continue();
      refused = true;
      return route.abort();
    });
    await save(page, 'Offline moment');
    await page.locator('#mainContent .dlux-data-table tbody tr', { hasText: 'Offline moment' }).waitFor();
    assert.equal(refused, true);
    assert.ok((await rows(page)).includes('Offline moment'));
  } finally { await ctx.close(); }
});

for (const width of [1280, 390]) {
  test(`the Users page redraws after adding a user, ${width} px wide`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.setViewportSize({ width, height: 844 });
      await open(page, '/sys/users/');
      const launchers = await page.locator('[data-personal-columns-launch]').count();
      await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/sys/modals/users/', title: 'Add' } } })));
      await page.waitForSelector(`${MODAL}.show form [name="username"]`);
      await page.fill(`${MODAL} [name="username"]`, `added${width}`);
      await page.fill(`${MODAL} [name="password1"]`, 'S0me-long-pass-phrase');
      await page.fill(`${MODAL} [name="password2"]`, 'S0me-long-pass-phrase');
      for (const field of ['first_name', 'last_name']) {
        if (await page.locator(`${MODAL} [name="${field}"]`).count()) await page.fill(`${MODAL} [name="${field}"]`, 'Added');
      }
      await page.evaluate((modal) => {
        const form = document.querySelector(`${modal} form`);
        form.requestSubmit();
      }, MODAL);
      await closed(page);
      assert.equal(await kept(page), true, 'the page was loaded again');
      assert.ok((await page.innerText('#mainContent .dlux-data-table')).includes(`added${width}`));
      assert.equal(await page.locator('[data-personal-columns-launch]').count(), launchers);
      // The new rows take part in the row menu.
      if (width === 1280) {
        await page.locator('#mainContent .dlux-data-table tbody tr').first().click({ button: 'right' });
        await page.waitForFunction(() => Array.from(document.querySelectorAll('[class*="context-menu"]')).some((menu) => menu.offsetParent !== null || getComputedStyle(menu).display !== 'none'));
      }
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}
