// Shared Django bootstrap for the functional tests.
//
// Boots a real server against a real (freshly seeded) database, because that is
// the only way to test the setup wizard honestly: its markup comes from Django
// templates and crispy-forms, so a hand-written DOM fixture would be a copy that
// drifts. Reuses settings.py / seed.py, the same pair the screenshot harness
// uses.

import { spawn, execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium as playwrightChromium } from 'playwright';
import { VIEWPORT, CREDENTIALS } from './routes.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');

// node --test runs each test FILE in its own process, in parallel. A fixed port
// means the second file's server cannot bind and every test in it fails in a
// way that looks like a product bug. Derive a per-process port instead.
export const PORT = Number(process.env.E2E_PORT || (8100 + (process.pid % 700)));
export const BASE = `http://127.0.0.1:${PORT}`;

async function waitUp(timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`${BASE}/accounts/login/`);
      if (r.ok) return true;
    } catch { /* not listening yet */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  return false;
}

/** Seed the database and start a server. `configured:false` leaves the setup
 *  wizard reachable — system_setup_view redirects away once it is true. */
export async function startServer({
  configured = true,
  scanlink = false,
  languageOverride = true,
  searchMode = 'icon',
  projectSettings = false,
  weather = false,
  ocrModels = false,
  ocrEnabled = false,
  ocrEngine = true,
  displayNameEmail = false,
  social = false,
  everySignIn = false,
  everyOption = false,
  everyChoice = false,
  signUpWithoutMail = false,
  captcha = false,
  storedSecrets = false,
  sidebarFolder = false,
  manyLogs = 0,
  volumes = false,
  labelRecords = false,
  downloads = false,
  secondLabels = false,
  publicTitlebar = false,
  optionsStyle = '',
  relayPort = 0,
  environment = {},
} = {}) {
  const args = [path.join(HERE, 'seed.py')];
  if (!configured) args.push('--unconfigured');
  if (scanlink) args.push('--scanlink');
  if (weather) args.push('--weather');
  if (ocrEnabled) args.push('--ocr-enabled');
  if (displayNameEmail) args.push('--display-name-email');
  if (social || everySignIn) args.push('--social');
  if (everySignIn) args.push('--every-sign-in');
  if (everyOption) args.push('--every-option');
  if (everyChoice) args.push('--every-choice');
  if (signUpWithoutMail) args.push('--sign-up-without-mail');
  if (captcha) args.push('--captcha');
  if (storedSecrets) args.push('--stored-secrets');
  if (sidebarFolder) args.push('--sidebar-folder');
  if (volumes || downloads || secondLabels || labelRecords) args.push('--volumes');
  if (labelRecords) args.push('--label-records');
  if (secondLabels) args.push('--second-labels');
  if (downloads) args.push('--downloads');
  if (manyLogs) args.push(`--many-logs=${manyLogs}`);
  if (optionsStyle) args.push(`--options-style=${optionsStyle}`);
  if (publicTitlebar) args.push('--public-titlebar');
  if (!languageOverride) args.push('--disable-language-override');
  if (searchMode === 'always') args.push('--always-search');
  execFileSync(PY, args, { cwd: HERE, stdio: 'pipe' });

  const proc = spawn(PY, ['-m', 'django', 'runserver', String(PORT), '--noreload'], {
    cwd: HERE,
    env: {
      ...process.env,
      PYTHONPATH: `..:.`,
      DJANGO_SETTINGS_MODULE: 'settings',
      // urls.py registers a sample project settings tile when this is set.
      DLUX_E2E_PROJECT_SETTINGS: projectSettings ? '1' : '',
      DLUX_E2E_WEATHER: weather ? '1' : '',
      DLUX_E2E_OCR_MODELS: ocrModels ? '1' : '',
      // urls.py answers for the OCR engine, whatever the venv has installed.
      DLUX_E2E_OCR_ENGINE: ocrEngine ? '1' : '0',
      // urls.py answers for the relay and the worker of a Google sign-in.
      DLUX_E2E_SOCIAL: everySignIn ? 'google,apple' : social ? 'google' : '',
      // An internal mail relay on this port, with no login for its provider.
      ...(relayPort ? {
        DLUX_E2E_RELAY_PORT: String(relayPort),
        SMTP_RELAY_HOST: 'smtp.provider.example', SMTP_RELAY_PORT: '587',
        SMTP_RELAY_USER: '', SMTP_RELAY_PASSWORD_SET: '',
      } : {}),
      DLUX_E2E_MAIL_BY_SMTP: signUpWithoutMail ? '1' : '',
      ...environment,
    },
    stdio: 'ignore',
  });

  if (!(await waitUp())) {
    proc.kill();
    throw new Error('django server did not come up');
  }
  return {
    proc,
    async stop() {
      proc.kill();
      await new Promise((r) => proc.on('exit', r));
    },
  };
}

/** A logged-in page, plus a live list of anything the console reported. A
 *  thrown exception in the wizard leaves the page looking plausible, so every
 *  test asserts this list is empty rather than trusting the rendered output. */
export async function loggedInPage(browser) {
  const ctx = await browser.newContext({ viewport: VIEWPORT, locale: 'en-US', timezoneId: 'UTC' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`THROWN: ${e}`));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`console: ${m.text()}`); });

  await page.goto(`${BASE}/accounts/login/`, { waitUntil: 'networkidle' });
  await page.fill('input[name="username"]', CREDENTIALS.username);
  await page.fill('input[name="password"]', CREDENTIALS.password);
  await Promise.all([
    page.waitForLoadState('networkidle'),
    page.click('button[type="submit"], input[type="submit"]'),
  ]);
  if (page.url().includes('/accounts/login/')) throw new Error('login failed');
  return { ctx, page, errors };
}

/** System Settings as stored, without what changes on every save: { 'group.key': value }. */
export function storedSettings() {
  const code = `
import json, django; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
print('SETTINGS' + json.dumps({f.name: getattr(s, f.attname) for f in s._meta.concrete_fields
    if f.name not in ('cache_revision', 'updated_at', 'modified_at')}, default=str))`;
  const out = execFileSync(PY, ['-c', code], {
    cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
  });
  const flat = {};
  const walk = (value, at) => {
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      Object.entries(value).forEach(([key, inner]) => walk(inner, at ? `${at}.${key}` : key));
    } else flat[at] = JSON.stringify(value);
  };
  walk(JSON.parse(out.split('SETTINGS')[1]), '');
  return flat;
}

/** Open the wizard, clearing the setup-language gate that precedes it. */
export async function openWizard(page) {
  await page.goto(`${BASE}/sys/setup/`, { waitUntil: 'networkidle' });
  const gate = await page.$('.dlux-setup-language-form [data-setup-language-start]');
  if (gate) {
    await gate.click();
  }
  await page.waitForSelector('.dlux-system-setup-form', { timeout: 10000 });
  // The click opens a new page whose scripts load one after another; the old page
  // is already idle, so waiting for "networkidle" at the click waits for nothing.
  await page.waitForFunction(() => window.DluxSetupPreview?.openPreview, null, { timeout: 10000 });
  await page.waitForLoadState('networkidle');
}

// Every page watches DjangoLux's texts: a script that asks for one the strings
// file no longer carries logs a console error, and the tests that keep the console
// clean name it. The file holds only the texts DjangoLux's scripts read
// (dlux/translations/client_keys.py), so a missing one means the list is stale.
const OWN_TEXTS = JSON.parse(execFileSync(PY, ['-c', [
  'import json, sys', "sys.path.insert(0, '..')",
  'from dlux.translations.strings import DLUX_STRINGS as S',
  'from dlux.translations.aliases import STRING_ALIASES as A',
  'print(json.dumps(sorted(set(A).union(*(set(t) for t in S.values() if isinstance(t, dict))))))',
].join('\n')], { cwd: HERE, encoding: 'utf8' }));

function watchTexts({ names }) {
  const own = new Set(names);
  const told = new Set();
  const wrap = (table) => {
    if (!table || typeof table !== 'object' || table.__dluxWatched) return table;
    return new Proxy(table, {
      get(target, key, receiver) {
        if (key === '__dluxWatched') return true;
        if (typeof key === 'string' && own.has(key) && !(key in target) && !told.has(key)) {
          told.add(key);
          console.error(`DjangoLux text not sent to the browser: ${key}`);
        }
        return Reflect.get(target, key, receiver);
      },
    });
  };
  let current;
  Object.defineProperty(window, 'DLUX_STRINGS', {
    configurable: true, get() { return current; }, set(value) { current = wrap(value); },
  });
}

async function watched(context) {
  await context.addInitScript(watchTexts, { names: OWN_TEXTS });
  return context;
}

export const chromium = {
  ...playwrightChromium,
  async launch(options) {
    const browser = await playwrightChromium.launch(options);
    const newContext = browser.newContext.bind(browser);
    const newPage = browser.newPage.bind(browser);
    browser.newContext = async (...args) => watched(await newContext(...args));
    browser.newPage = async (...args) => {
      const page = await newPage(...args);
      await watched(page.context());
      return page;
    };
    return browser;
  },
};

/** Do `action`, then wait until the page is shown again: by a load, or in place. */
export async function shownAgain(page, action) {
  await page.evaluate(() => {
    Array.from(document.getElementById('mainContent').children).forEach((child) => child.setAttribute('data-e2e-before', ''));
  });
  await action();
  await page.waitForFunction(() => document.readyState === 'complete' && document.querySelector('#mainContent > *')
    && !document.querySelector('[data-e2e-before]') && !document.documentElement.hasAttribute('data-dlux-inplace-busy')
    && !document.querySelector('.modal.show, .modal-backdrop'), null, { timeout: 30000 });
}
