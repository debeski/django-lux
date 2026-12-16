// Every visible text on the main staff pages and the login page meets WCAG AA
// (4.5:1, 3:1 for large text) in every theme. A text over a gradient or a
// translucent surface is judged against its most favourable colour, so a failure
// here is text that is faint everywhere, not an artefact of the estimate.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { THEMES, VIEWPORT } from './routes.mjs';

const STAFF_PAGES = [
  '/accounts/profile/', '/sys/options/', '/sys/users/', '/sys/logs/',
  '/sys/reports/', '/sys/backup/', '/sys/registrations/',
];

let server;
let browser;
before(async () => { server = await startServer({ everySignIn: true }); browser = await chromium.launch(); });
after(async () => { await browser?.close(); await server?.stop(); });

function faintText() {
  const parse = (value) => {
    const out = [];
    for (const m of value.matchAll(/rgba?\(([^)]+)\)/g)) {
      const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
      out.push([...p.slice(0, 3), p.length > 3 ? p[3] : 1]);
    }
    for (const m of value.matchAll(/color\(srgb ([^)]+)\)/g)) {
      const p = m[1].split(/[ /]+/).filter(Boolean).map(Number);
      out.push([...p.slice(0, 3).map((v) => v * 255), p.length > 3 ? p[3] : 1]);
    }
    return out;
  };
  const over = (top, under) => top.slice(0, 3).map((v, i) => v * top[3] + under[i] * (1 - top[3]));
  const luminance = (colour) => {
    const l = colour.map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return l[0] * 0.2126 + l[1] * 0.7152 + l[2] * 0.0722;
  };
  const ratio = (a, b) => {
    const x = luminance(a);
    const y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  };
  const surfaces = (element) => {
    const chain = [];
    for (let node = element; node; node = node.parentElement) chain.unshift(node);
    let current = [[255, 255, 255]];
    for (const node of chain) {
      const style = getComputedStyle(node);
      const fill = parse(style.backgroundColor)[0];
      if (fill && fill[3] > 0) current = current.map((under) => over(fill, under));
      if (style.backgroundImage.includes('gradient')) {
        const stops = parse(style.backgroundImage).filter((stop) => stop[3] > 0);
        if (stops.length) {
          current = [...current, ...stops.flatMap((stop) => current.map((under) => over(stop, under)))].slice(0, 60);
        }
      }
    }
    return current;
  };
  const faint = {};
  const written = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) written.push([walker.currentNode.textContent.trim(), walker.currentNode.parentElement]);
  // What is typed on the sign-in pages is not a text node.
  for (const field of document.querySelectorAll('.page .left input')) written.push([field.value, field]);
  for (const [text, element] of written) {
    if (!text || !element?.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const box = element.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    if (element.closest('[disabled],.disabled,[aria-disabled=true],script,style')) continue;
    const style = getComputedStyle(element);
    const ink = parse(style.color)[0];
    if (!ink) continue;
    let opacity = 1;
    for (let node = element; node; node = node.parentElement) opacity *= Number(getComputedStyle(node).opacity);
    const size = parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    const found = surfaces(element)
      .map((under) => [ratio(over([...ink.slice(0, 3), ink[3] * opacity], under), under), under])
      .sort((a, b) => b[0] - a[0])[0];
    if (found[0] < (large ? 3 : 4.5)) {
      const key = `${element.tagName.toLowerCase()}.${[...element.classList].slice(0, 4).join('.')}`;
      if (!faint[key] || faint[key].ratio > found[0]) {
        faint[key] = {
          ratio: Number(found[0].toFixed(2)),
          text: text.slice(0, 30),
          color: style.color,
          on: found[1].map(Math.round).join(','),
        };
      }
    }
  }
  return faint;
}

// Status colours and badges the pages show only in some states.
const STATES = [
  'text-danger', 'text-success', 'dlux-warning-text', 'text-muted', 'text-primary', 'text-dark',
  'badge bg-light text-dark', 'badge bg-light text-primary', 'badge bg-warning text-dark', 'badge bg-info text-dark',
  'badge bg-primary', 'badge text-bg-primary', 'badge bg-success', 'badge bg-secondary', 'badge bg-danger',
  'badge bg-success-subtle text-success-emphasis', 'badge bg-warning-subtle text-warning-emphasis',
  'badge bg-danger-subtle text-danger-emphasis',
  'btn btn-outline-primary', 'btn btn-outline-secondary', 'btn btn-outline-success', 'btn btn-outline-danger',
  'btn btn-outline-dark', 'dlux-upd-digest',
  'dlux-notifications__badge dlux-notifications__badge--success',
  'dlux-notifications__badge dlux-notifications__badge--warning',
  'dlux-notifications__badge dlux-notifications__badge--error',
];
const TILES = [
  'forest', 'lime', 'sky', 'teal', 'aqua', 'indigo', 'violet', 'gold', 'bronze', 'blood', 'dark', 'silver',
];
// The sheets the samples need that the profile page does not load itself.
const SAMPLE_SHEETS = ['base/css/index_cards.css', 'tables/css/main.css', 'tables/css/pagination.css', 'system/css/options.css'];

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
      const base = document.querySelector('link[href*="/dlux/base/css/main.css"]').href.split('base/css/')[0];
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
      for (const tile of tiles) {
        const body = add(add(card, 'div', `card module-card module-${tile}`), 'div', 'card-body');
        add(body, 'span', `text-${tile}`, tile);
      }
      for (const pager of ['pagination dlux-table-pagination', 'pagination']) {
        const list = add(card, 'ul', pager);
        for (const state of ['active', '']) add(add(list, 'li', `page-item ${state}`), 'span', 'page-link', '1');
      }
      document.body.replaceChildren(card);
    }, { states: STATES, tiles: TILES, sheets: SAMPLE_SHEETS }));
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
