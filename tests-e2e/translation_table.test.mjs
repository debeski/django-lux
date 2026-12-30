// The translation table of the Languages step: its rows arrive as data and only one
// page of them is drawn, so what is written has to live outside the text boxes.
// Every test follows a text to the hidden field that is posted, or to the database.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, chromium, shownAgain, BASE } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');
const MODAL = '#universalDynamicModal';
const FORM = 'form.dlux-system-setup-form';
const TABLE = '[data-translation-matrix]';
const SEARCH = `${TABLE} [data-translation-search]`;
const PART = `${TABLE} [data-translation-part]`;
const STATUS = `${TABLE} [data-translation-status]`;
const NEXT = `${TABLE} [data-translation-pager="top"] [data-translation-page="1"]`;
const PREVIOUS = `${TABLE} [data-translation-pager="top"] [data-translation-page="-1"]`;
const NEXT_BELOW = `${TABLE} [data-translation-pager="bottom"] [data-translation-page="1"]`;
const PREVIOUS_BELOW = `${TABLE} [data-translation-pager="bottom"] [data-translation-page="-1"]`;
const MARKUP = '<img src=x onerror="window.__fired=1"><b data-injected>&amp;</b>';

const python = (code) => execFileSync(PY, ['-c', `import json, django; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
${code}`], { cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });

const store = (overrides, languages) => python(`
s.translations_override = json.loads(${JSON.stringify(JSON.stringify(overrides))})
s.languages = json.loads(${JSON.stringify(JSON.stringify(languages))}) or s.languages
s.save()`);
const stored = () => JSON.parse(python("print('OUT' + json.dumps(s.translations_override))").split('OUT')[1]);

const LANGUAGES = { en: { name: 'English', dir: 'ltr' }, ar: { name: 'العربية', dir: 'rtl' } };

const posted = (page) => page.$eval(`${FORM} [name="translations_override"]`, (field) => field.value);
const cell = (key, lang) => `${TABLE} [data-translation-input][data-key="${key}"][data-lang="${lang}"]`;
const keys = (page) => page.$$eval(`${TABLE} [data-translation-row]`, (rows) => rows.map((row) => row.dataset.translationKey));
const range = (page) => page.locator(`${TABLE} [data-translation-range]`).innerText();
const part = (page) => page.inputValue(PART);
const dirty = (page) => page.evaluate((form) => window.dluxUnsavedGuard.isDirty(document.querySelector(form)), FORM);

async function openLanguages(page) {
  await page.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
  await page.locator('[data-dlux-settings-step="languages"]').click();
  await page.locator(`${MODAL} ${TABLE} [data-translation-row]`).first().waitFor();
  await page.waitForTimeout(600);
}

async function submit(page) {
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().includes('/sys/settings/step/'));
  await page.locator(`${MODAL} .dlux-btn-submit`).click();
  return answer;
}

async function addLanguage(page, code, name, dir = 'ltr') {
  await page.fill('[data-language-code-input]', code);
  await page.fill('[data-language-name-input]', name);
  await page.selectOption('[data-language-dir-input]', dir);
  await page.click('[data-language-add]');
}

let server, browser;

describe('the table in the settings window', { concurrency: 1 }, () => {
  before(async () => {
    server = await startServer();
    browser = await chromium.launch();
  }, { timeout: 120000 });
  after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

  async function admin(run) {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await run(page);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  }

  test('opening draws one page, changes nothing and posts the stored texts', () => admin(async (page) => {
    store({ ar: { cancel: 'تراجع' }, en: { cancel: 'Stop', only_here: 'Mine' } }, LANGUAGES);
    await openLanguages(page);
    assert.equal(await part(page), 'document_files_app', 'the table does not open on the first part');
    await page.selectOption(PART, 'all');
    assert.equal((await keys(page)).length, 50);
    assert.match(await range(page), /^1 to 50 of \d{4}$/);
    assert.deepEqual(JSON.parse(await posted(page)), { ar: { cancel: 'تراجع' }, en: { cancel: 'Stop', only_here: 'Mine' } });
    assert.equal(await dirty(page), false);

    await page.selectOption(STATUS, 'override');
    assert.deepEqual(await keys(page), ['only_here', 'cancel']);
    assert.equal(await page.inputValue(cell('cancel', 'ar')), 'تراجع');
    assert.equal(await page.locator(NEXT).isDisabled(), true);
    await page.selectOption(STATUS, 'all');
    await page.selectOption(PART, 'runtime');
    assert.deepEqual(await keys(page), ['only_here']);
    await page.selectOption(PART, 'all');
    await page.click(NEXT);
    assert.match(await range(page), /^51 to 100 of /);
    await page.fill(SEARCH, 'cancel');
    assert.match(await range(page), /^1 to /);
    assert.equal(await dirty(page), false, 'looking through the table counted as a change');
  }));

  test('own texts outlive search, filters, parts and pages, and are saved', () => admin(async (page) => {
    store({}, LANGUAGES);
    await openLanguages(page);
    await page.fill(SEARCH, 'translation_matrix_key');
    const key = 'translation_matrix_key';
    const base = await page.getAttribute(cell(key, 'en'), 'placeholder');
    await page.fill(cell(key, 'en'), `  ${MARKUP} `);
    await page.fill(cell(key, 'ar'), 'نصي وحدي');
    assert.equal(await page.locator(cell(key, 'ar')).evaluate((input) => input.closest('td').dataset.source), 'override');

    await page.fill(SEARCH, 'nothing has this text');
    assert.deepEqual(await keys(page), []);
    assert.equal(await range(page), 'No matches found.');
    await page.fill(SEARCH, '');
    await page.selectOption(PART, 'dlux-email');
    await page.click(NEXT);
    await page.click(PREVIOUS);
    await page.fill(SEARCH, 'نصي وحدي');
    assert.ok((await keys(page)).includes(key), 'an own text is not found by its words');
    await page.fill(SEARCH, '');
    await page.selectOption(STATUS, 'override');
    assert.deepEqual(await keys(page), [key]);
    assert.equal(await page.inputValue(cell(key, 'en')), `  ${MARKUP} `);
    const own = { en: { [key]: MARKUP }, ar: { [key]: 'نصي وحدي' } };
    assert.equal(await posted(page), JSON.stringify(own));
    assert.equal(await dirty(page), true);

    await shownAgain(page, async () => assert.equal((await submit(page)).status(), 200));
    assert.deepEqual(stored(), own);
    await openLanguages(page);
    await page.selectOption(STATUS, 'override');
    assert.equal(await page.inputValue(cell(key, 'en')), MARKUP);
    assert.equal(await page.evaluate(() => Boolean(window.__fired || document.querySelector('[data-injected]'))), false);

    // The base text again, or none, is no text of its own; the row stays while it is written in.
    await page.fill(cell(key, 'en'), base);
    await page.fill(cell(key, 'ar'), '');
    assert.deepEqual(await keys(page), [key]);
    assert.equal(await posted(page), '{}');
  }));

  test('a language brings its column and takes it along, with its texts and direction', () => admin(async (page) => {
    store({ ar: { yes: 'أجل' } }, LANGUAGES);
    await openLanguages(page);
    await addLanguage(page, 'ur', 'اردو', 'rtl');
    await page.fill(SEARCH, 'yes');
    assert.deepEqual(await page.$$eval(`${TABLE} tr:has([data-key="yes"]) textarea`, (inputs) => inputs
      .map((input) => [input.dir, input.lang, input.getAttribute('aria-label')])),
    [['ltr', 'en', 'yes (en)'], ['rtl', 'ar', 'yes (ar)'], ['rtl', 'ur', 'yes (ur)']]);
    await page.fill(cell('yes', 'ur'), 'ہاں');
    assert.deepEqual(JSON.parse(await posted(page)), { ar: { yes: 'أجل' }, ur: { yes: 'ہاں' } });

    await page.click('[data-language-row][data-language-code="ur"] [data-language-remove]');
    assert.equal(await page.locator('[data-translation-lang-header="ur"]').count(), 0);
    assert.equal(await page.locator(cell('yes', 'ur')).count(), 0);
    assert.deepEqual(JSON.parse(await posted(page)), { ar: { yes: 'أجل' } });

    await addLanguage(page, 'ur', 'اردو', 'ltr');
    assert.equal(await page.inputValue(cell('yes', 'ur')), 'ہاں');
    await page.selectOption('[data-language-row][data-language-code="ur"] [data-language-dir]', 'rtl');
    assert.equal(await page.getAttribute(cell('yes', 'ur'), 'dir'), 'rtl');
    await page.fill('[data-language-row][data-language-code="ur"] [data-language-name]', 'Urdu');
    assert.equal((await page.innerText('[data-translation-lang-header="ur"]')).trim(), 'Urdu (ur)');
    assert.equal(await page.inputValue(cell('yes', 'ar')), 'أجل');
  }));

  test('a regional language reads and posts the texts of its base language', () => admin(async (page) => {
    store({ pt: { yes: 'Sim' } }, { ...LANGUAGES, 'pt-br': { name: 'Brasil', dir: 'ltr' } });
    await openLanguages(page);
    await page.selectOption(STATUS, 'override');
    assert.equal(await page.inputValue(cell('yes', 'pt')), 'Sim');
    assert.equal(await page.locator('[data-translation-lang-header="pt-br"]').count(), 1);
    assert.equal(await posted(page), '{"pt":{"yes":"Sim"}}');
    await page.click('[data-language-row][data-language-code="pt-br"] [data-language-remove]');
    assert.equal(await posted(page), '{}');
  }));

  test('a refused save keeps the texts, on the page and in the field', () => admin(async (page) => {
    store({ ar: { yes: 'أجل' } }, LANGUAGES);
    await openLanguages(page);
    await page.fill(SEARCH, 'yes');
    await page.fill(cell('yes', 'en'), 'Kept');
    await page.route('**/sys/settings/step/**', async (route) => {
      const body = route.request().postData();
      if (!body) return route.continue();
      return route.continue({ postData: body.replace(/(name="languages"\r\n\r\n)[^\r]*/, '$1{broken') });
    });
    const answer = await (await submit(page)).json();
    assert.equal(answer.success, false, 'the save was not refused, so this test proves nothing');
    await page.locator(`${MODAL} form[data-dlux-refused] ${TABLE} [data-translation-row]`).first().waitFor();
    await page.waitForTimeout(600);
    assert.deepEqual(JSON.parse(await posted(page)), { ar: { yes: 'أجل' }, en: { yes: 'Kept' } });
    await page.selectOption(STATUS, 'override');
    assert.equal(await page.inputValue(cell('yes', 'en')), 'Kept');
  }));

  test('the keyboard goes from the last text to the next rows and into them', () => admin(async (page) => {
    store({}, LANGUAGES);
    await openLanguages(page);
    await page.selectOption(PART, 'all');
    const focused = (selector) => page.evaluate((at) => document.activeElement.matches(at), selector);
    const onFirstText = () => page.evaluate((input) => document.activeElement === document.querySelector(input),
      `${TABLE} [data-translation-input]`);
    const first = (await keys(page))[0];
    await page.locator(`${TABLE} [data-translation-input]`).last().focus();
    await page.keyboard.press('Tab');
    assert.equal(await focused(NEXT_BELOW), true);
    await page.keyboard.press('Enter');
    assert.match(await range(page), /^51 to 100 of /);
    assert.equal(await focused(NEXT), true);
    await page.keyboard.press('Enter');
    assert.match(await range(page), /^101 to 150 of /);
    await page.keyboard.press('Tab');
    assert.equal(await onFirstText(), true, 'the first new text is not one Tab away');

    await page.locator(PREVIOUS_BELOW).focus();
    await page.keyboard.press('Space');
    await page.keyboard.press('Space');
    assert.equal((await keys(page))[0], first);
    assert.equal(await focused(NEXT), true, 'the button that switched itself off dropped the focus');
    assert.equal(await page.locator(PREVIOUS_BELOW).isDisabled(), true);
    await page.keyboard.press('Tab');
    assert.equal(await onFirstText(), true);

    await page.click(NEXT_BELOW);
    assert.equal(await focused(NEXT_BELOW), true, 'a mouse press moved the focus away');
    assert.equal(await page.getAttribute(`${TABLE} [data-translation-range]`, 'role'), 'status');
  }));

  const partNames = (page) => page.$$eval(`${TABLE} [data-translation-row]`,
    (rows) => rows.map((row) => row.querySelector('.dlux-translation-part')?.textContent ?? null));

  test('a search or a filter looks in every part, names it, and gives the part back', () => admin(async (page) => {
    store({ en: { sidebar_reorder: 'Quagga' } }, LANGUAGES);
    await openLanguages(page);
    await page.selectOption(PART, 'dlux-weather');
    assert.ok((await keys(page)).every((key) => /(^|_)weather/.test(key)));
    assert.deepEqual([...new Set(await partNames(page))], [null], 'a row names the part that is chosen anyway');

    await page.fill(SEARCH, 'quagga');
    assert.equal(await part(page), 'all');
    assert.deepEqual(await keys(page), ['sidebar_reorder']);
    assert.deepEqual(await partNames(page), ['Sidebar']);
    const described = await page.locator(cell('sidebar_reorder', 'en'))
      .evaluate((input) => document.getElementById(input.getAttribute('aria-describedby')).textContent);
    assert.equal(described, 'Sidebar');
    await page.fill(SEARCH, '');
    assert.equal(await part(page), 'dlux-weather');

    await page.selectOption(STATUS, 'override');
    assert.deepEqual(await keys(page), ['sidebar_reorder']);
    await page.fill(SEARCH, 'quagga');
    await page.selectOption(STATUS, 'all');
    assert.equal(await part(page), 'all', 'the search went on, but the part came back');
    await page.fill(SEARCH, '');
    assert.equal(await part(page), 'dlux-weather');

    // A part chosen while searching narrows the hits, and stays.
    await page.fill(SEARCH, 'password');
    const everywhere = new Set(await partNames(page));
    assert.ok(everywhere.size > 1, 'the hits are all in one part, so this proves nothing');
    await page.selectOption(PART, 'dlux-email');
    await page.fill(SEARCH, 'passwor');
    assert.equal(await part(page), 'dlux-email');
    assert.ok((await keys(page)).length && (await keys(page)).every((key) => key.includes('email')));
    // The whole text replaced at once: the part has no hit for it, others have.
    await page.fill(SEARCH, 'weather');
    assert.equal(await part(page), 'all', 'the search stayed in a part without a hit');
    assert.ok((await keys(page)).length > 1);
    await page.selectOption(PART, 'dlux-weather');
    await page.selectOption(STATUS, 'override');
    await page.fill(SEARCH, 'quagga');
    assert.deepEqual(await keys(page), ['sidebar_reorder']);
    await page.selectOption(STATUS, 'all');
    await page.selectOption(PART, 'dlux-email');
    await page.fill(SEARCH, 'password');
    assert.equal(await part(page), 'dlux-email');
    await page.fill(SEARCH, '');
    assert.equal(await part(page), 'dlux-email');
    assert.equal(await dirty(page), false, 'choosing a part counted as a change');
  }));

  const prefer = (page, language, theme) => page.evaluate((values) => fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.cookie.match(/csrftoken=([^;]+)/)[1] },
    body: JSON.stringify(values),
  }).then((answer) => answer.status), { language, theme });

  // Letters choose an entry of a closed list. Arrow keys open the system's own list on a Mac,
  // which a headless browser does not draw; keyboard.type() sends no key for Arabic letters.
  async function typeName(page, letters) {
    const keyboard = await page.context().newCDPSession(page);
    for (const letter of letters) {
      await keyboard.send('Input.dispatchKeyEvent', { type: 'keyDown', key: letter, text: letter });
      await keyboard.send('Input.dispatchKeyEvent', { type: 'keyUp', key: letter });
    }
    await keyboard.detach();
  }

  for (const [language, theme] of [['en', 'light'], ['en', 'dark'], ['ar', 'light'], ['ar', 'dark']]) {
    for (const width of [1280, 768, 390]) {
      test(`the parts by keyboard, ${language}, ${theme}, ${width}px`, () => admin(async (page) => {
        store({}, LANGUAGES);
        await page.setViewportSize({ width, height: 844 });
        assert.equal(await prefer(page, language, theme), 200);
        await openLanguages(page);
        assert.equal(await page.evaluate(() => document.documentElement.dir), language === 'ar' ? 'rtl' : 'ltr');

        const { labels, groups, last } = await page.$eval(PART, (select) => ({
          labels: Array.from(select.options, (option) => option.text),
          groups: Array.from(select.querySelectorAll('optgroup'), (group) => group.label),
          last: select.options[select.options.length - 1].value,
        }));
        assert.equal(new Set(labels).size, labels.length);
        assert.deepEqual(groups, [language === 'ar' ? 'المشروع' : 'Project', 'DjangoLux']);
        assert.equal(last, 'all');
        if (language === 'ar') {
          assert.deepEqual(labels.slice(1).filter((label) => !/[\u0600-\u06ff]/.test(label)), []);
        }

        await page.locator(`${TABLE} [data-translation-search]`).focus();
        await page.keyboard.press('Shift+Tab');
        assert.equal(await page.evaluate((at) => document.activeElement.matches(at), PART), true);
        await typeName(page, language === 'ar' ? 'الشريط' : 'sideb');
        assert.equal(await part(page), 'dlux-sidebar');
        assert.ok((await keys(page)).every((key) => key.includes('sidebar')), 'the rows are not those of the part');

        // Nothing is cut off, and a row is one block under its key where the
        // table's box is narrow. The search finds the longest keys, which break nowhere by themselves.
        const stacks = width < 1280;
        const measure = () => page.$eval(TABLE, (table) => {
          const wrap = table.querySelector('.dlux-translation-table-wrap');
          const box = wrap.getBoundingClientRect();
          const row = table.querySelector('[data-translation-row]');
          const key = row.querySelector('th').getBoundingClientRect();
          return {
            wide: wrap.scrollWidth - wrap.clientWidth,
            outside: Array.from(table.querySelectorAll('textarea[data-key], .dlux-translation-key')).filter((node) => {
              const at = node.getBoundingClientRect();
              return at.left < box.left - 1 || at.right > box.right + 1;
            }).length,
            stacked: Array.from(row.querySelectorAll('textarea')).every((input) => input.getBoundingClientRect().top >= key.bottom - 1),
            inputWidth: row.querySelector('textarea').getBoundingClientRect().width / box.width,
            languages: Array.from(row.querySelectorAll('.dlux-translation-lang')).map((name) => name.getClientRects().length),
          };
        });
        const shape = await measure();
        assert.ok(shape.wide <= 0, `the table is ${shape.wide}px wider than its box`);
        assert.equal(shape.outside, 0);
        assert.equal(shape.stacked, stacks);
        assert.deepEqual(shape.languages, stacks ? [1, 1] : [0, 0]);
        if (stacks) assert.ok(shape.inputWidth > 0.85, `a text box has ${shape.inputWidth} of the width`);
        assert.notEqual(await page.$eval(PART, (select) => getComputedStyle(select.parentElement, '::after').content), 'none',
          'the list box of the parts looks like a text field');

        await page.fill(SEARCH, 'email_status_relay');
        assert.ok((await keys(page)).some((key) => key.length > 50), 'no long key is drawn');
        const long = await measure();
        assert.ok(long.wide <= 0, `with long keys the table is ${long.wide}px wider than its box`);
        assert.equal(long.outside, 0);
      }));
    }
  }
});

describe('the table in the first setup', { concurrency: 1 }, () => {
  before(async () => {
    server = await startServer({ configured: false });
    browser = await chromium.launch();
  }, { timeout: 120000 });
  after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

  const openStepOf = async (page, selector) => {
    const index = await page.evaluate((inside) => [...document.querySelectorAll('.wizard-step')]
      .findIndex((step) => step.querySelector(inside)), selector);
    await page.click(`[data-dlux-wizard-step-target="${index}"]`);
  };

  test('going back to the page brings typed texts back, and leaves other parts of the form alone', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      page.on('dialog', (dialog) => dialog.accept());
      await openWizard(page);
      const areas = () => page.$$eval(`${FORM} textarea.d-none:not([data-translation-typed])`,
        (all) => all.map((area) => area.value));
      const before = await areas();
      assert.ok(before.length, 'the builders keep no data in the form, so this test proves nothing');
      const leaveAndReturn = async () => {
        await page.goto(`${BASE}/accounts/login/`);
        await page.goBack({ waitUntil: 'load' });
        await page.waitForFunction(() => window.DluxSetupPreview?.openPreview);
        await page.locator(`${TABLE} [data-translation-row]`).first().waitFor({ state: 'attached' });
        await openStepOf(page, TABLE);
      };

      await openStepOf(page, TABLE);
      const first = await part(page);
      await page.selectOption(PART, 'dlux-security');
      await page.fill(cell('2fa_code', 'en'), 'Typed');
      await page.fill(cell('2fa_code', 'ar'), '');
      await leaveAndReturn();
      assert.equal(await posted(page), '{"en":{"2fa_code":"Typed"}}');
      assert.equal(await part(page), first);
      await page.selectOption(PART, 'dlux-security');
      assert.equal(await page.inputValue(cell('2fa_code', 'en')), 'Typed');
      assert.equal(await page.inputValue(cell('2fa_code', 'ar')), '');
      assert.deepEqual(await areas(), before, 'texts of the table landed in the data of a builder');

      await leaveAndReturn();
      assert.equal(await posted(page), '{"en":{"2fa_code":"Typed"}}');
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('the buttons of the table and of the wizard have names of their own', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openWizard(page);
      await openStepOf(page, TABLE);
      const count = (name) => page.getByRole('button', { name, exact: true }).count();
      assert.deepEqual([await count('Next'), await count('Previous')], [1, 1]);
      assert.deepEqual([await count('Next rows'), await count('Previous rows')], [2, 2]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('a settings file fills the table and typing goes on from it', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openWizard(page);
      const own = { ar: { yes: 'أجل' }, fr: { yes: 'Oui' } };
      await openStepOf(page, TABLE);
      await page.selectOption(PART, 'dlux-security');
      await page.fill(cell('2fa_code', 'en'), 'Typed before the file');
      await page.setInputFiles('[data-settings-import-file]', {
        name: 'texts.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify({
          languages: { ...LANGUAGES, fr: { name: 'Français', dir: 'ltr' } }, translations_override: own,
        })),
      });
      await page.locator('[data-settings-import-loaded]').waitFor({ timeout: 15000 });
      await page.waitForFunction(() => window.DluxSetupPreview?.openPreview);
      await page.waitForLoadState('networkidle');
      assert.deepEqual(JSON.parse(await posted(page)), own);

      await openStepOf(page, TABLE);
      await page.selectOption(STATUS, 'override');
      assert.deepEqual(await keys(page), ['yes']);
      await page.fill(cell('yes', 'en'), 'Aye');
      assert.deepEqual(JSON.parse(await posted(page)), { ...own, en: { yes: 'Aye' } });
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('the copy of a form that did not go through brings the texts back', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openWizard(page);
      const own = { en: { cancel: 'Stop' }, fr: { cancel: 'Arrêter' } };
      await page.evaluate((values) => sessionStorage.setItem('dlux.systemSetupState:/sys/setup/', JSON.stringify({
        surface: '/sys/setup/', values,
      })), {
        languages: JSON.stringify({ ...LANGUAGES, fr: { name: 'Français', dir: 'ltr' } }),
        translations_override: JSON.stringify(own),
      });
      await page.reload({ waitUntil: 'networkidle' });
      await page.waitForTimeout(500);
      assert.deepEqual(JSON.parse(await posted(page)), own);
      assert.equal(await page.locator('[data-translation-lang-header="fr"]').count(), 1);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});
