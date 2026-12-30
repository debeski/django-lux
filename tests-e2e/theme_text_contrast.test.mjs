// Every visible text on the main staff pages and the login page meets WCAG AA
// (4.5:1, 3:1 for large text) in every theme, and no button or badge stays white
// in a dark one. A text over a gradient or a
// translucent surface is judged against its most favourable colour, so a failure
// here is text that is faint everywhere, not an artefact of the estimate.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { THEMES, VIEWPORT } from './routes.mjs';
import { faintText } from './faint_text.mjs';
import { whiteBoxes } from './white_boxes.mjs';

const STAFF_PAGES = [
  '/accounts/overview/', '/accounts/profile/', '/accounts/profile/?section=security', '/accounts/profile/?section=devices',
  '/sys/options/', '/sys/users/', '/sys/logs/',
  '/sys/reports/', '/sys/backup/', '/sys/registrations/',
];

let server;
let browser;
before(async () => { server = await startServer({ everySignIn: true }); browser = await chromium.launch(); });
after(async () => { await browser?.close(); await server?.stop(); });

// Status colours and badges the pages show only in some states.
const STATES = [
  'text-danger', 'invalid-feedback d-block', 'text-success', 'dlux-warning-text', 'text-muted', 'text-primary', 'text-dark',
  'badge bg-light text-dark', 'badge bg-light text-primary', 'badge bg-warning text-dark', 'badge bg-info text-dark',
  'badge text-bg-light', 'badge bg-secondary-subtle text-secondary-emphasis',
  'badge dlux-staff-tier-badge dlux-staff-tier-badge--delegate',
  'badge bg-primary', 'badge text-bg-primary', 'badge bg-success', 'badge bg-secondary', 'badge bg-danger',
  'badge bg-success-subtle text-success-emphasis', 'badge bg-warning-subtle text-warning-emphasis',
  'badge bg-danger-subtle text-danger-emphasis',
  'btn btn-secondary', 'btn btn-outline-primary', 'btn btn-outline-secondary', 'btn btn-outline-success', 'btn btn-outline-danger',
  'btn btn-outline-dark', 'dlux-upd-digest',
  'dlux-notifications__badge dlux-notifications__badge--success',
  'dlux-notifications__badge dlux-notifications__badge--warning',
  'dlux-notifications__badge dlux-notifications__badge--error',
];
const TILES = [
  'forest', 'lime', 'sky', 'teal', 'aqua', 'indigo', 'violet', 'gold', 'bronze', 'blood', 'dark', 'silver',
];
// The sheets the samples need that the profile page does not load itself.
const SAMPLE_SHEETS = ['setup/css/main.css', 'base/css/index_cards.css', 'tables/css/main.css', 'tables/css/pagination.css', 'system/css/options.css'];

async function assertReadable(page, path, prepare) {
  await page.goto(BASE + path, { waitUntil: 'networkidle' });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await prepare?.();
  const failures = [];
  for (const theme of THEMES) {
    const loaded = await page.evaluate(async (name) => {
      const sheet = await window.dluxLoadThemeStylesheet(name);
      const root = document.documentElement;
      for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
      root.classList.add(`theme-${name}`);
      return sheet;
    }, theme);
    assert.equal(loaded, true, `${path}: the ${theme} theme did not load`);
    await page.waitForTimeout(700); // colour transitions settle
    for (const [element, found] of Object.entries(await page.evaluate(faintText))) {
      failures.push(`${found.ratio} ${theme} ${element} "${found.text}" ${found.color} on ${found.on}`);
    }
    for (const white of await page.evaluate(whiteBoxes)) failures.push(`${theme} ${white}`);
  }
  assert.deepEqual(failures, [], `${path}\n${failures.join('\n')}`);
}

for (const path of STAFF_PAGES) {
  test(`every text on ${path} is readable in every theme`, async () => {
    const { page, ctx } = await loggedInPage(browser);
    try { await assertReadable(page, path); } finally { await ctx.close(); }
  });
}

test('status text and badges are readable on a card in every theme', async () => {
  const { page, ctx } = await loggedInPage(browser);
  try {
    await assertReadable(page, '/accounts/profile/', () => page.evaluate(async ({ states, tiles, sheets }) => {
      const base = document.querySelector('script[src*="/dlux/base/js/lazy.js"]').src.split('base/js/')[0];
      const first = document.querySelector('link[rel="stylesheet"]');
      await Promise.all(sheets.map((sheet) => new Promise((resolve, reject) => {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = base + sheet;
        link.onload = resolve;
        link.onerror = () => reject(new Error(`${sheet} did not load`));
        first.after(link);
      })));
      const card = document.createElement('div');
      card.className = 'glass-card p-3';
      for (const state of states) {
        const sample = document.createElement('span');
        sample.className = state;
        sample.textContent = state;
        card.append(sample);
      }
      const add = (parent, tag, className, text = '') => {
        const node = document.createElement(tag);
        node.className = className;
        node.textContent = text;
        parent.append(node);
        return node;
      };
      const session = add(card, 'div', 'profile-session-row');
      add(session, 'strong', '', 'device');
      add(session, 'div', 'profile-session-agent', 'agent');
      add(session, 'button', 'btn btn-sm btn-outline-danger rounded-pill', 'sign out');
      const step = add(card, 'div', 'dlux-setup-step-nav__item is-complete');
      add(step, 'span', 'dlux-setup-step-nav__bullet', '1');
      for (const tile of tiles) {
        const body = add(add(card, 'div', `card module-card module-${tile}`), 'div', 'card-body');
        add(body, 'span', `text-${tile}`, tile);
      }
      for (const pager of ['pagination dlux-table-pagination', 'pagination']) {
        const list = add(card, 'ul', pager);
        for (const state of ['active', '']) add(add(list, 'li', `page-item ${state}`), 'span', 'page-link', '1');
      }
      // A row a project marks as deleted, odd and even.
      const rows = add(add(add(card, 'div', 'dlux-table-shell'), 'table', 'table dlux-data-table'), 'tbody', '');
      for (const row of ['deleted row', 'second deleted row']) add(add(rows, 'tr', 'row-deleted'), 'td', '', row);
      document.body.replaceChildren(card);
    }, { states: STATES, tiles: TILES, sheets: SAMPLE_SHEETS }));
  } finally { await ctx.close(); }
});

// A button keeps the hover colours after a click, for as long as it holds the focus.
test('every button is readable under the pointer and after a click in every theme', async () => {
  const { page, ctx } = await loggedInPage(browser);
  try {
    const devtools = await ctx.newCDPSession(page);
    await assertReadable(page, '/accounts/profile/', async () => {
      await page.evaluate(() => {
        const kinds = ['primary', 'success', 'danger', 'warning', 'info', 'secondary', 'dark'];
        // On a white card and on the tinted header of a page: a see-through button takes from both.
        const places = ['glass-card p-3', 'dlux-ribbon-header dlux-ribbon-layout-default dlux-ribbon-skin-accent'];
        document.body.replaceChildren(...places.map((place) => {
          const card = document.createElement('div');
          card.className = place;
          for (const state of ['hover', 'focus', 'hover focus']) {
            for (const kind of [...kinds, 'outline-light', ...kinds.map((name) => `outline-${name}`)]) {
              const button = document.createElement('button');
              button.className = `btn btn-${kind}`;
              button.dataset.state = state;
              button.textContent = `${kind} ${state} ${place.split(' ')[0]}`;
              card.append(button);
            }
          }
          return card;
        }));
      });
      await devtools.send('DOM.enable');
      await devtools.send('CSS.enable');
      const { root } = await devtools.send('DOM.getDocument', { depth: 0 });
      for (const state of ['hover', 'focus', 'hover focus']) {
        const { nodeIds } = await devtools.send('DOM.querySelectorAll', { nodeId: root.nodeId, selector: `[data-state="${state}"]` });
        for (const nodeId of nodeIds) {
          await devtools.send('CSS.forcePseudoState', { nodeId, forcedPseudoClasses: state.split(' ') });
        }
      }
    });
  } finally { await ctx.close(); }
});

// The buttons that only a dialog shows: Close, Cancel and Back are `btn-secondary`.
test('the buttons of a dialog wear the colours of every theme', async () => {
  const { page, ctx } = await loggedInPage(browser);
  const dialog = '#universalDynamicModal.show';
  try {
    await assertReadable(page, '/sys/users/', async () => {
      await page.locator('table tbody tr').first().locator('td').nth(1).dblclick();
      await page.locator(`${dialog} .modal-footer .btn-secondary, ${dialog} .btn-secondary`).first().waitFor();
      // An icon takes the colour of the text beside it.
      await page.evaluate((shown) => {
        const icon = document.createElement('i');
        icon.className = 'bi bi-x-lg';
        document.querySelector(`${shown} .btn-secondary`).prepend(icon);
      }, dialog);
    });
    const ink = await page.evaluate(async ({ themes, shown }) => {
      const found = {};
      const root = document.documentElement;
      for (const name of themes) {
        for (const cls of [...root.classList]) if (cls.startsWith('theme-')) root.classList.remove(cls);
        root.classList.add(`theme-${name}`);
        await new Promise((drawn) => { requestAnimationFrame(() => requestAnimationFrame(drawn)); });
        const changing = () => document.getAnimations().filter((move) => move instanceof CSSTransition);
        while (changing().length) await Promise.allSettled(changing().map((move) => move.finished));
        if (getComputedStyle(root).colorScheme !== 'dark') continue;
        const button = document.querySelector(`${shown} .btn-secondary`);
        found[name] = getComputedStyle(button).color === getComputedStyle(button.querySelector('.bi')).color;
      }
      return found;
    }, { themes: THEMES, shown: dialog });
    assert.deepEqual(ink, { dark: true, gothic: true, retro: true, neon: true, prism: true, aether: true });
  } finally { await ctx.close(); }
});

for (const path of ['/accounts/login/', '/accounts/register/', '/accounts/password-reset/']) {
  test(`every text on ${path} is readable in every theme`, async () => {
    const context = await browser.newContext({ viewport: VIEWPORT });
    const page = await context.newPage();
    const type = async () => {
      for (const field of await page.locator('.page .left .login-input').all()) await field.fill('typed here');
    };
    try { await assertReadable(page, path, type); } finally { await context.close(); }
  });
}
