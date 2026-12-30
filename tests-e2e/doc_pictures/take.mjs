// Takes the pictures in docs/images/ again, all of them or the ones named.
//
//   node tests-e2e/doc_pictures/take.mjs                 every picture
//   node tests-e2e/doc_pictures/take.mjs library-books   one, or several by name
//   node tests-e2e/doc_pictures/take.mjs --list          the names
//
// The list is in pictures.mjs. Each invented site gets its own database, folder and
// port, and the sites run side by side.

import { spawn, execFile, execFileSync } from 'node:child_process';
import { promisify } from 'node:util';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { PICTURES, SITES, SIZES, papers, quiet } from './pictures.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(HERE, '..', '..');
const PY = path.join(ROOT, '.venv', 'bin', 'python');
const IMAGES = path.join(ROOT, 'docs', 'images');
const STATE = path.join(HERE, 'state');
const PASSWORD = 'pictures-only-pw';
const FIRST_PORT = Number(process.env.E2E_PORT || 8860);
const AT_ONCE = Number(process.env.DOC_SITES_AT_ONCE || 3);
// The clock of picture_settings.py.
const NOW = new Date('2026-11-18T10:24:00Z');
const run = promisify(execFile);

const args = process.argv.slice(2);
if (args.includes('--list')) {
  PICTURES.forEach((picture) => console.log(`${picture.name}${picture.retake ? `  (retake ${picture.retake})` : ''}`));
  process.exit(0);
}
const unknown = args.filter((name) => !PICTURES.some((picture) => picture.name === name));
if (unknown.length) { console.error(`No such picture: ${unknown.join(', ')}. See --list.`); process.exit(1); }
const wanted = args.length ? PICTURES.filter((picture) => args.includes(picture.name)) : PICTURES;

async function serve(site, port) {
  const env = {
    ...process.env, PYTHONPATH: [ROOT, HERE].join(path.delimiter), DJANGO_SETTINGS_MODULE: 'picture_settings',
    DOC_PROJECT: SITES[site].project, DOC_SITE: site,
  };
  await run(PY, ['seed_site.py', ...(SITES[site].arguments || [])], { cwd: HERE, env });
  const log = fs.openSync(path.join(STATE, site, 'server.log'), 'w');
  const server = spawn(PY, ['-m', 'django', 'runserver', String(port), '--noreload', '--insecure'], { cwd: HERE, env, stdio: ['ignore', log, log] });
  for (let tries = 0; tries < 120; tries += 1) {
    try { if ((await fetch(`http://127.0.0.1:${port}/accounts/login/`)).ok) return server; } catch { /* not up yet */ }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  server.kill();
  throw new Error(`the ${site} site did not start; see ${path.join(STATE, site, 'server.log')}`);
}

async function open(browser, base, { size = 'desktop', signedIn = true } = {}, state) {
  const context = await browser.newContext({
    baseURL: base, ...SIZES[size], locale: 'en-US', timezoneId: 'UTC', bypassCSP: true, reducedMotion: 'reduce',
    // An office computer behind a proxy, not the test browser on this one.
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    extraHTTPHeaders: { 'X-Forwarded-For': '203.0.113.10' },
    storageState: signedIn ? state : undefined,
  });
  await context.clock.setFixedTime(NOW);
  await context.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => {
      const still = document.createElement('style');
      still.textContent = '*, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important; }';
      document.head.append(still);
    });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  return page;
}

async function signIn(browser, base, username) {
  const page = await open(browser, base, { signedIn: false });
  await page.goto('/accounts/login/');
  await page.fill('input[name="username"]', username);
  await page.fill('input[name="password"]', PASSWORD);
  await Promise.all([page.waitForURL((url) => !url.pathname.startsWith('/accounts/login')), page.click('button[type="submit"]')]);
  const state = await page.context().storageState();
  await page.context().close();
  return state;
}

async function prefer(page, values) {
  await page.goto('/accounts/profile/');
  const status = await page.evaluate(async (body) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify(body),
  })).status, values);
  if (status !== 200) throw new Error(`preferences answered ${status}`);
}

const failed = [];
const taken = [];

/** Take one picture. A file the page asked for and did not get spoils it, so it is taken again. */
async function take(browser, base, state, picture, tries = 3) {
  const page = await open(browser, base, picture, state);
  const lost = [];
  // Options asks for a ScanLink app on the reader's own computer, and there is none here.
  page.on('requestfailed', (request) => { if (request.url().startsWith(base) && request.failure()?.errorText !== 'net::ERR_ABORTED') lost.push(`${request.failure()?.errorText} ${request.url()}`); });
  page.on('response', (response) => { if (response.status() >= 400) lost.push(`${response.status()} ${response.url()}`); });
  try {
    await page.goto(picture.path);
    await quiet(page);
    await picture.do?.(page);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(400);
    if (lost.length) throw new Error(`the page lost ${lost.length} file(s), first ${lost[0]}`);
    // A window without its rounded edge, where the page behind shows through.
    const box = picture.part && await page.locator(picture.part).first().boundingBox();
    const clip = box && { x: box.x + 3, y: box.y + 3, width: box.width - 6, height: box.height - 6 };
    await page.screenshot({ ...(clip && { clip }), path: path.join(STATE, 'png', `${picture.name}.png`), animations: 'disabled', caret: 'hide' });
    taken.push(picture.name);
    console.log(`taken  ${picture.name}`);
  } catch (error) {
    if (tries > 1) {
      console.log(`again  ${picture.name}: ${error.message.split('\n')[0]}`);
      await take(browser, base, state, picture, tries - 1);
      return;
    }
    await page.screenshot({ path: path.join(STATE, 'failed', `${picture.name}.png`) }).catch(() => {});
    failed.push(`${picture.name}: ${error.message.split('\n')[0]}`);
  } finally {
    await page.context().close();
  }
}

async function takeSite(browser, site, port, pictures) {
  const base = `http://127.0.0.1:${port}`;
  const server = await serve(site, port);
  try {
    const state = await signIn(browser, base, SITES[site].username);
    // Pictures in the same theme and language side by side; a change of either is for the whole account.
    const groups = Map.groupBy(pictures, (picture) => JSON.stringify(picture.signedIn === false ? {} : {
      theme: SITES[site].theme, language: SITES[site].language, ...picture.preferences,
    }));
    for (const [values, group] of groups) {
      if (!SITES[site].arguments && values !== '{}') {
        const page = await open(browser, base, {}, state);
        await prefer(page, JSON.parse(values));
        await page.context().close();
      }
      const left = [...group];
      await Promise.all(Array.from({ length: 3 }, async () => {
        while (left.length) await take(browser, base, state, left.shift());
      }));
    }
  } finally {
    server.kill();
  }
}

/** The PDFs of the engineering office, printed by the browser. */
async function print(browser) {
  const page = await browser.newPage();
  for (const [name, html] of Object.entries(papers())) {
    await page.setContent(html);
    await page.pdf({ path: path.join(STATE, 'papers', `${name}.pdf`), format: 'A4', printBackground: true });
  }
  await page.close();
}

['png', 'papers', 'failed'].forEach((folder) => fs.mkdirSync(path.join(STATE, folder), { recursive: true }));
fs.mkdirSync(IMAGES, { recursive: true });
const browser = await chromium.launch();
try {
  await print(browser);
  const sites = [...new Set(wanted.map((picture) => picture.site))];
  const queue = sites.map((site, n) => [site, FIRST_PORT + n]);
  await Promise.all(Array.from({ length: AT_ONCE }, async () => {
    for (let next = queue.shift(); next; next = queue.shift()) {
      const [site, port] = next;
      await takeSite(browser, site, port, wanted.filter((picture) => picture.site === site)).catch((error) => failed.push(`${site}: ${error.message}`));
    }
  }));
} finally {
  await browser.close();
}

execFileSync(PY, ['-c', `
import sys
from pathlib import Path
from PIL import Image
source, target = Path(sys.argv[1]), Path(sys.argv[2])
for name in sys.argv[3:]:
    Image.open(source / f'{name}.png').convert('RGB').save(target / f'{name}.webp', 'WEBP', quality=84, method=6)
files = list(target.glob('*.webp'))
print(f'{len(files)} pictures, {sum(file.stat().st_size for file in files) / 1024:.0f} KB in docs/images')
`, path.join(STATE, 'png'), IMAGES, ...taken], { stdio: 'inherit' });
if (failed.length) { console.error(failed.join('\n')); process.exit(1); }
