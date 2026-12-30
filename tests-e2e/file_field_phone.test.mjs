// The file field on a phone (helpers/filefield/css/main.css): a low card with the picture at the inline
// start, the texts beside it and the tools at the inline end, in every kind of field and place, while a
// wide screen has the tall one. The fields are in file_fields.py.
//
// Run:  node --test --test-concurrency=1 tests-e2e/file_field_phone.test.mjs

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { prefer } from './drag.mjs';

let server, browser, ctx, first, state;
before(async () => {
  server = await startServer({ scanlink: true, environment: { DLUX_E2E_FILE_FIELDS: '1' } });
  browser = await chromium.launch();
  ({ ctx, page: first } = await loggedInPage(browser));
  state = await ctx.storageState();
}, { timeout: 120000 });
after(async () => { await ctx?.close(); await browser?.close(); await server?.stop(); });

async function on({ width, language = 'en', theme = 'light', large = false, modes = large ? ['large-text'] : [], shown = 'cases', window: inWindow = false }, run) {
  await prefer(first, { language, theme });
  const phone = width < 768;
  const own = await browser.newContext({ viewport: { width, height: 780 }, storageState: state, hasTouch: phone, isMobile: phone, bypassCSP: true });
  if (modes.length) await own.addInitScript((chosen) => localStorage.setItem('accessibilityMode', JSON.stringify(chosen)), modes);
  const page = await own.newPage(), errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  try {
    await page.goto(`${BASE}/file-fields/?page=${inWindow ? 'document' : shown}`, { waitUntil: 'networkidle' });
    if (inWindow) {
      await page.evaluate((url) => document.body.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url, title: 'Files' } } })), `/file-fields/?page=${shown}&window=1`);
      await page.waitForSelector('#universalDynamicModal.show [data-e2e-files] [data-dlux-file-ready="true"]');
      await page.waitForTimeout(400);
    }
    if (shown === 'cases') await page.waitForFunction((inside) => document.querySelectorAll(`${inside} .has-picture`).length === 8, inWindow ? '#universalDynamicModal' : '#mainContent');
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await own.close(); }
}

/** Every card of the page or window: its size, its tools, its texts, and what is wrong with it. */
const cards = (page, inside = '#mainContent [data-e2e-files]') => page.evaluate((where) => {
  const zoom = document.documentElement.classList.contains('accessibility-large-text') ? 1.5 : 1;
  const rtl = document.documentElement.dir === 'rtl';
  return Object.fromEntries(Array.from(document.querySelectorAll(`${where} .dlux-file-card`), (card) => {
    const wrong = [], box = card.getBoundingClientRect(), of = (name) => card.querySelector(`.dlux-file-${name}`);
    const seen = (node) => node.checkVisibility({ visibilityProperty: true });
    const name = card.parentElement.querySelector('input[type="file"]').name.replace('_upload', '');
    const parts = ['icon', 'tag', 'name', 'meta'].map(of).filter(seen);
    const tools = Array.from(card.querySelectorAll('.dlux-file-tool')).filter(seen);
    const boxes = [...parts, ...tools].map((node) => [node, node.getBoundingClientRect()]);
    boxes.forEach(([node, one], at) => {
      if (one.left < box.left || one.right > box.right || one.top < box.top || one.bottom > box.bottom) wrong.push(`${node.className} leaves the card`);
      if (one.width < 1 || one.height < 1) wrong.push(`${node.className} has no room`);
      boxes.slice(at + 1).forEach(([other, two]) => {
        if (Math.min(one.right, two.right) - Math.max(one.left, two.left) > 0.5 && Math.min(one.bottom, two.bottom) - Math.max(one.top, two.top) > 0.5) wrong.push(`${node.className} lies on ${other.className}`);
      });
    });
    parts.filter((part) => !part.matches('.dlux-file-icon, .has-file .dlux-file-name')).forEach((part) => { if (part.scrollWidth > part.clientWidth + 1) wrong.push(`${part.className} is cut`); });
    tools.forEach((tool) => {
      const one = tool.getBoundingClientRect();
      if (one.width < 35.9 || one.height < 35.9) wrong.push(`${tool.className} is ${one.width} by ${one.height}`);
      tool.scrollIntoView({ block: 'center' });
      // Drawn 36px, and a finger has at least 40 by 40 (less a rounded pixel), whatever edge the theme draws.
      const now = tool.getBoundingClientRect(), x = (now.left + now.right) / 2, y = (now.top + now.bottom) / 2, far = 19;
      const missed = [[0, 0], [-far, 0], [far, 0], [0, -far], [0, far]].filter(([right, down]) => !tool.contains(document.elementFromPoint(x + right, y + down)));
      if (missed.length) wrong.push(`${tool.className} cannot be pressed at ${missed.join(' and ')}`);
    });
    if (box.left < 0 || box.right > innerWidth) wrong.push('wider than the screen');
    const picture = card.querySelector('.has-picture > :is(img, canvas)'), drawn = picture?.getBoundingClientRect();
    const start = (node) => { const one = node.getBoundingClientRect(); return rtl ? box.right - one.right : one.left - box.left; };
    const rows = new Set(boxes.slice(parts.length).map(([, one]) => Math.round(one.top))).size;
    const words = document.createRange(), letters = of('name').firstChild;
    const at = letters.data.search(/\S/);
    words.setStart(letters, at);
    words.setEnd(letters, at + 3);
    const begun = words.getBoundingClientRect(), all = document.createRange();
    all.setStart(letters, at);
    all.setEnd(letters, letters.data.trimEnd().length);
    const last = tools.at(-1)?.getBoundingClientRect(), own = of('name').getBoundingClientRect();
    return [name, {
      wrong, height: Math.round(box.height / zoom), width: Math.round(box.width / zoom), tools: tools.length, rows,
      label: seen(of('tag')), icon: Math.round(of('icon').getBoundingClientRect().width / zoom), beside: start(of('name')) >= start(of('icon')) + of('icon').getBoundingClientRect().width + 8,
      end: last ? Math.round(rtl ? last.left - box.left : box.right - last.right) : null,
      level: last ? last.top < own.bottom && own.top < last.bottom : null, lines: Math.round(own.height / zoom / 16.2), cut: of('name').scrollWidth > of('name').clientWidth, dots: getComputedStyle(of('name')).overflowY, title: of('name').title,
      begins: begun.left >= own.left - 1 && begun.right <= own.right + 1, atSide: Math.abs(all.getBoundingClientRect()[rtl ? 'right' : 'left'] - own[rtl ? 'right' : 'left']) < 2,
      under: last ? last.top >= own.bottom - 1 : null, tagLines: Math.round(of('tag').getBoundingClientRect().height / zoom / 15.6),
      apart: Math.round((of('meta').getBoundingClientRect().top - own.bottom) / zoom), picture: picture ? [drawn.width, drawn.height].map((side) => Math.round(side / zoom)) : null,
      ratio: picture ? Math.round((drawn.width / drawn.height) / ((picture.naturalWidth || picture.width) / (picture.naturalHeight || picture.height)) * 100) / 100 : null,
    }];
  }));
}, inside);
const faults = (all) => Object.entries(all).filter(([, card]) => card.wrong.length).map(([name, card]) => `${name}: ${card.wrong}`);
const noScroll = async (page) => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page is wider than the screen');

for (const [language, theme] of [['en', 'light'], ['ar', 'dark']]) {
  test(`every kind of field is low, whole and within reach (${language})`, async () => {
    for (const width of [320, 390, 767]) {
      await on({ width, language, theme }, async (page) => {
        const all = await cards(page);
        assert.deepEqual(faults(all), [], `${width}`);
        await noScroll(page);
        assert.equal(Object.keys(all).length, 22);
        for (const [name, card] of Object.entries(all)) {
          const about = `${width} ${name} ${JSON.stringify(card)}`;
          // It was 153 to 221 before, without any of these.
          assert.ok(card.height <= (/^long|note/.test(name) ? 135 : width === 320 ? 130 : 118), about);
          assert.ok(card.beside && card.icon >= 50 && card.rows === 1 && card.end < 14, about);
          if (card.ratio) assert.ok(Math.abs(card.ratio - 1) < 0.06, `the picture is cut or bent: ${about}`);
          if (card.title) assert.deepEqual([card.lines, card.dots], [1, 'visible'], about);
          assert.ok(card.begins, `the name starts with its first letters: ${about}`);
          assert.ok(card.cut || card.atSide, `the name stands on the side of the other lines: ${about}`);
          if (!/^long/.test(name)) assert.ok(card.tagLines <= 1, `the label is not squeezed: ${about}`);
        }
        assert.ok(all.wide.picture[0] > 105, `a wide logo can be recognised: ${JSON.stringify(all.wide)}`);
        assert.deepEqual([all.required.tools, all.current.tools, all.library.tools, all.all.tools], [2, 4, 4, 5]);
        if (width < 767) assert.ok(all.library.under && all.all.under, 'beside a logo four tools stand under its name, not between the lines');
        for (const name of ['above_wide', 'above_scan']) assert.ok(!all[name].cut && (width > 320 || all[name].under), `a name keeps its room beside a wide logo: ${width} ${JSON.stringify(all[name])}`);
        assert.ok(all.empty.height < 100 && all.off.height < 115 && (width === 320 || all.current.height < 100));
        assert.match(all.latin.title, /^Annual_maintenance_contract_for_the_northern_district \(signed\)\.pdf$/);
        assert.equal(all.empty.title, '');
      });
    }
  });

  test(`with its label above, one or two tools stand beside the file name and more of them over it (${language})`, () => on({ width: 390, language, theme }, async (page) => {
    const all = await cards(page);
    for (const [name, beside] of Object.entries({ above_empty: true, above_note: true, above_current: false, above_long: false, above_photo: false })) {
      assert.ok(!all[name].label && all[name].level === beside && all[name].height < 100, `${name} ${JSON.stringify(all[name])}`);
    }
    for (const name of ['above_empty', 'above_note']) assert.ok(all[name].apart <= 3, `the name and the note are read as one: ${name} ${JSON.stringify(all[name])}`);
    assert.ok(all.above_empty.height < all.empty.height - 10, 'no empty line for the label');
    assert.ok(!all.above_current.cut && !all.current.cut, 'the name of a file is readable in full');
    assert.ok(all.current.label && !all.current.level, 'a label on the card has the line of the tools');
  }));

  test(`in a column, in a row, in a table and in a window (${language})`, async () => {
    for (const width of [320, 390]) {
      await on({ width, language, theme, shown: 'places' }, async (page) => {
        const all = await cards(page);
        assert.deepEqual(faults(all), [], `${width}`);
        await noScroll(page);
        for (const name of ['inline', 'row']) assert.ok(all[name].width > 200, `a box as wide as its content: ${JSON.stringify(all[name])}`);
        assert.equal(all.grid.width, all.grid_empty.width);
        Object.entries(all).forEach(([name, card]) => assert.ok(card.icon >= 50, `${width} ${name} ${JSON.stringify(card)}`));
        assert.ok(width === 320 || all.half.rows === 1, JSON.stringify(all.half));
        assert.ok(all.half.height < 235 && all.cell.height < 130, JSON.stringify(all));
      });
      await on({ width, language, theme, window: true }, async (page) => {
        const all = await cards(page, '#universalDynamicModal');
        assert.deepEqual(faults(all), [], `${width} in a window`);
        assert.ok(Object.values(all).every((card) => card.height <= 135));
      });
    }
  });

  test(`Large Text keeps all of it on the card (${language})`, async () => {
    for (const width of [320, 390]) {
      for (const shown of ['cases', 'places']) {
        await on({ width, language, theme, large: true, shown }, async (page) => {
          const all = await cards(page);
          assert.deepEqual(faults(all), [], `${width} ${shown}`);
          await noScroll(page);
          if (width === 390 && shown === 'cases') Object.entries(all).forEach(([name, card]) => assert.ok(card.rows === 1 && card.height < 150, `${name} ${JSON.stringify(card)}`));
        });
      }
    }
  });
}

test('a chosen file, one that is too large and one that is refused', () => on({ width: 390 }, async (page) => {
  const name = 'Photo of the front gate of the district office, taken on the day of the opening.pdf';
  await page.setInputFiles('input[name="photo"]', { name, mimeType: 'application/pdf', buffer: Buffer.alloc(2 * 1024 * 1024, 7) });
  const all = await cards(page), box = (selector) => page.locator(selector).boundingBox();
  assert.deepEqual(faults(all), []);
  assert.deepEqual([all.photo.title, all.photo.lines, all.photo.height < 100], [name, 1, true]);
  for (const [field, error] of [['photo', '[data-dlux-file-client-error]'], ['refused', '[data-dlux-file-server-error]']]) {
    const [card, words] = [await box(`[data-case="${field}"] .dlux-file-card`), await box(`[data-case="${field}"] ${error}`)];
    assert.ok(words.y >= card.y + card.height && words.height > 0, `${field}: the reason stands under the card`);
    assert.notEqual(await page.$eval(`[data-case="${field}"] .dlux-file-card`, (node) => getComputedStyle(node).borderColor),
      await page.$eval('[data-case="empty"] .dlux-file-card', (node) => getComputedStyle(node).borderColor));
  }
  await page.click('[data-case="photo"] [data-dlux-file-clear]');
  assert.equal((await cards(page)).photo.title, 'photo.png', 'back to the stored one');
}));

test('a cut name keeps its beginning, also in the letters of the other language', async () => {
  const names = ['Contract_111_annual_maintenance_of_the_northern_district_2026-12-20.pdf', 'خطاب_إلى_مكتب_المنطقة_بشأن_عقد_الصيانة_السنوي_والملاحق_2026-12-20.pdf'];
  for (const language of ['en', 'ar']) {
    await on({ width: 390, language }, async (page) => {
      for (const [at, field] of ['current', 'longname'].entries()) await page.setInputFiles(`input[name="${field}"]`, { name: names[at], mimeType: 'application/pdf', buffer: Buffer.from('x') });
      const all = await cards(page);
      assert.deepEqual([all.current, all.longname].map((card) => [card.cut, card.begins]), [[true, true], [true, true]], language);
      // Safari cuts at the end of the element's direction, so the name has one of its own.
      const own = await page.$$eval('[data-case="current"] .dlux-file-name, [data-case="longname"] .dlux-file-name', (all) => all.map((name) => [getComputedStyle(name).direction, getComputedStyle(name).textAlign]));
      const side = language === 'ar' ? 'right' : 'left';
      assert.deepEqual(own, [['ltr', side], ['rtl', side]]);
    });
  }
});

test('the width of the card is asked in rem', () => on({ width: 390 }, async (page) => {
  // With Large Text Safari answers px with the enlarged width of the card and Chromium with the plain one.
  const asked = await page.evaluate(() => {
    const found = [], walk = (rules) => Array.from(rules).forEach((rule) => { if (rule.containerName === 'dlux-file-card') found.push(rule.containerQuery); else if (rule.cssRules) walk(rule.cssRules); });
    Array.from(document.styleSheets).filter((sheet) => sheet.href?.includes('filefield')).forEach((sheet) => walk(sheet.cssRules));
    return found;
  });
  assert.ok(asked.length >= 5 && asked.every((limit) => /^\(max-width: [\d.]+rem\)$/.test(limit)), asked.join(' '));
}));

test('the library of a picker opens under the low card and closes on a choice', () => on({ width: 320 }, async (page) => {
  await page.click('[data-case="all"] [data-dlux-file-library]');
  const [card, library] = await Promise.all(['.dlux-file-card', '.dlux-file-library'].map((part) => page.locator(`[data-case="all"] ${part}`).boundingBox()));
  assert.ok(library.y >= card.y + card.height && library.x >= 0 && library.x + library.width <= 320, JSON.stringify([card, library]));
  await page.click('[data-case="all"] [data-asset-name="Seal of the northern district"]');
  await page.waitForFunction(() => document.querySelector('[data-case="all"] [data-dlux-file-name]').title === 'Seal of the northern district');
  assert.deepEqual(faults(await cards(page)), []);
}));

test('the label is a line of text in every theme, not a pill', async () => {
  for (const theme of ['light', 'mono', 'dark', 'gothic', 'neon', 'aether', 'prism', 'retro']) {
    await on({ width: 390, theme }, async (page) => {
      const tag = await page.$eval('[data-case="empty"] .dlux-file-tag', (node) => { const own = getComputedStyle(node); return [own.backgroundColor, own.backgroundImage, own.boxShadow, own.borderTopWidth, own.paddingLeft]; });
      const edge = await page.$eval('[data-case="empty"] .dlux-file-tool-upload', (node) => getComputedStyle(node).borderTopWidth);
      assert.equal(edge, ['gothic', 'neon'].includes(theme) ? '1px' : '0px', `${theme}: the tools keep their edge`);
      assert.deepEqual(tag, ['rgba(0, 0, 0, 0)', 'none', 'none', '0px', '0px'], theme);
    });
  }
});

test('a finger has as much of a tool in every theme and in High Contrast', async () => {
  for (const [theme, modes] of [['neon', []], ['gothic', []], ['aether', []], ['light', ['high-contrast']], ['dark', ['high-contrast']], ['neon', ['high-contrast', 'large-text']]]) {
    await on({ width: 390, theme, modes }, async (page) => assert.deepEqual(faults(await cards(page)), [], `${theme} ${modes}`));
  }
});

test('the size a project gives a picture is the size it has, also a wide one', async () => {
  for (const width of [320, 390]) {
    for (const [rule, least, size, shape = 1.5] of [['height: 6rem; object-fit: cover; max-width: 100%', 128, 86], ...(width === 390 ? [['height: 6rem; aspect-ratio: 5 / 3; object-fit: cover; max-width: 100%', 143, 86, 5 / 3]] : []), ['max-block-size: 160px', 112, 74], ['max-height: 6rem', 112, 74]]) {
      await on({ width }, async (page) => {
        await page.addStyleTag({ content: `[data-e2e-files] [data-dlux-file-icon] > img { ${rule}; } ${rule.includes('cover') ? '.e2e-bare { width: auto; padding: 0; }' : ''}` });
        // One project draws the picture itself, without the class of the card.
        if (rule.includes('cover')) await page.$$eval('.has-picture', (all) => all.forEach((icon) => icon.classList.replace('has-picture', 'e2e-bare')));
        const [wide, high] = await page.$eval('[data-case="photo"] img', (node) => [node.getBoundingClientRect().width, node.getBoundingClientRect().height]);
        assert.ok(wide >= least && high >= size && Math.abs(wide / high - shape) < 0.03, `${width} ${rule}: ${wide} by ${high}`);
        assert.deepEqual(faults(await cards(page)), [], `${width} ${rule}`);
      });
    }
  }
});

test('what a project says about the card still counts', () => on({ width: 390 }, async (page) => {
  await page.addStyleTag({ content: `.dlux-file-card { min-height: 180px; } .dlux-file-body { opacity: .5; }
    .mine .dlux-file-icon.has-picture > img { max-block-size: 90px; } [data-dlux-file-icon] > img { border-radius: 0; }` });
  const seen = await page.$eval('[data-case="tall"]', (node) => {
    node.classList.add('mine');
    return [Math.round(node.querySelector('.dlux-file-card').getBoundingClientRect().height), Math.round(node.querySelector('img').getBoundingClientRect().height), getComputedStyle(node.querySelector('.dlux-file-body')).display];
  });
  assert.deepEqual(seen, [180, 90, 'grid']);
}));

/** Measured on the commit before the phone form: height of the card, then the place and size of each part. */
const WIDE = {
  768: {
    current: '170 | 14 14 86 29 | 598 14 31 31 | 335 55 50 50 | 257 113 205 18 | 289 139 142 17',
    wide: '211 | 14 14 47 29 | 637 14 31 31 | 154 55 411 91 | 332 154 57 18 | 289 180 142 17',
    above_photo: '211 | 14 14 54 29 | 637 14 31 31 | 294 55 131 91 | 326 154 67 18 | 289 180 142 17',
    all: '211 | 14 14 47 29 | 598 14 31 31 | 154 55 411 91 | 328 154 65 18 | 289 180 142 17',
  },
  1280: {
    current: '170 | 14 14 86 29 | 927 14 31 31 | 499 55 50 50 | 422 113 205 18 | 453 139 142 17',
    wide: '211 | 14 14 47 29 | 966 14 31 31 | 319 55 411 91 | 496 154 57 18 | 453 180 142 17',
    above_photo: '211 | 14 14 54 29 | 966 14 31 31 | 459 55 131 91 | 491 154 67 18 | 453 180 142 17',
    all: '211 | 14 14 47 29 | 927 14 31 31 | 319 55 411 91 | 492 154 65 18 | 453 180 142 17',
  },
};

test('a wide screen has the tall card as it was', async () => {
  for (const width of [768, 1280]) {
    await on({ width }, async (page) => {
      const drawn = await page.evaluate(() => Object.fromEntries(['current', 'wide', 'above_photo', 'all'].map((name) => {
        const card = document.querySelector(`[data-case="${name}"] .dlux-file-card`);
        // The width it was measured with, whatever the sidebar leaves.
        card.parentElement.style.width = `${{ 768: 720, 1280: 1049 }[innerWidth]}px`;
        const box = card.getBoundingClientRect();
        return [name, [Math.round(box.height), ...['tag', 'tool-upload', 'icon', 'name', 'meta'].map((part) => {
          const one = card.querySelector(`.dlux-file-${part}`).getBoundingClientRect();
          return [one.left - box.left, one.top - box.top, one.width, one.height].map(Math.round).join(' ');
        })].join(' | ')];
      })));
      assert.deepEqual(drawn, WIDE[width]);
    });
  }
});
