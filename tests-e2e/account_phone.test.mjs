// The account pages, a person's record and the forms of an account on a phone
// (users/css/account_phone.css): what stands high, what fits, what a finger can press.
//
// Run:  node --test --test-concurrency=1 tests-e2e/account_phone.test.mjs

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PROFILE = '/accounts/profile/', SECURITY = `${PROFILE}?section=security`, DEVICES = `${PROFILE}?section=devices`;
const WINDOW = '#universalDynamicModal';
let server, browser, state, other;

const inDjango = (code) => execFileSync(path.join(HERE, '../.venv/bin/python'), ['-c', `import django; django.setup()\n${code}`],
  { cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });

before(async () => {
  server = await startServer({ social: true, environment: { DLUX_E2E_EMAIL_2FA: '1' } });
  browser = await chromium.launch();
  const { ctx } = await loggedInPage(browser);
  state = await ctx.storageState();
  await ctx.close();
  // After the sign-in: the account asks for a code from here on.
  other = inDjango(`
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.utils import timezone
from dlux.models import ClientApp, LinkedDevice, SocialIdentity
User = get_user_model()
me, other = User.objects.get(username='visual'), User.objects.get(username='member')
for user, first, last in ((me, 'Mariam', 'Al-Haddad'), (other, 'Salem', 'Omar')):
    user.first_name, user.last_name = first, last
    user.save()
    user.profile.phone, user.profile.tagline = '+218912345678', 'Head of the reading room'
    user.profile.is_email_2fa_enabled = user == me
    user.profile.save()
    LinkedDevice.objects.create(user=user, app=ClientApp.objects.get(), device_uid='d', name='Tablet in the reading room',
        model='Pixel 12', system='Android 18', app_version='1.4.0', token_hash=str(user.pk) * 64, expires_at=timezone.now() + timedelta(days=9))
SocialIdentity.objects.create(user=other, provider='google', subject='salem', email='salem@example.net')
print('id', other.pk)`).match(/id (\d+)/)[1];
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

async function on(width, language, address, run) {
  const phone = width < 768;
  const ctx = await browser.newContext({ viewport: { width, height: width === 320 ? 640 : 780 }, storageState: state, hasTouch: phone, isMobile: phone });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error' && !/status of 4/.test(message.text())) errors.push(message.text()); });
  try {
    await page.goto(BASE + address, { waitUntil: 'networkidle' });
    if (await page.getAttribute('html', 'lang') !== language) {
      await page.evaluate((value) => window.updatePreferences({ language: value }), language);
      await page.reload({ waitUntil: 'networkidle' });
    }
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

async function openWindow(page, address, ready) {
  await page.evaluate((url) => {
    const button = Object.assign(document.createElement('button'), { type: 'button' });
    button.dataset.dynamicModal = url;
    document.getElementById('mainContent').append(button);
    button.click();
    button.remove();
  }, address);
  await page.waitForSelector(`${WINDOW}.show ${ready}`);
  await page.waitForTimeout(400);
}
const edit = async (page) => {
  await page.click('[data-dynamic-modal*="/profile/edit/"]');
  await page.waitForSelector(`${WINDOW}.show input[name="email"]`);
  await page.waitForTimeout(400);
};

/** What is too small or outside, in `root`: buttons under 44 by 40, text under 12px, boxes over the side. */
const faults = (page, root) => page.evaluate((selector) => {
  const found = [], seen = (node) => node.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  for (const top of document.querySelectorAll(selector)) {
    for (const node of top.querySelectorAll('*')) {
      if (!seen(node) || node.closest('.visually-hidden, .dlux-reveal__toggle, .dlux-file-input')) continue;
      const box = node.getBoundingClientRect(), name = `${node.tagName}.${node.className} "${node.textContent.trim().slice(0, 20)}"`;
      if (!box.width || !box.height) continue;
      if (box.left < -0.5 || box.right > window.innerWidth + 0.5) found.push(`outside: ${name}`);
      // A tool of the file field is drawn smaller than what a finger has.
      const drawn = getComputedStyle(node), reach = node.matches('.dlux-file-tool') ? getComputedStyle(node, '::after') : drawn;
      const [wide, high] = ['width', 'height'].map((side) => reach === drawn ? box[side] : box[side] * parseFloat(reach[side]) / parseFloat(drawn[side]));
      if (node.matches('a, button') && (Math.max(wide, high) < 43.5 || Math.min(wide, high) < 39.5)) found.push(`small ${box.width}x${box.height}: ${name}`);
      const text = Array.from(node.childNodes).some((child) => child.nodeType === 3 && child.textContent.trim());
      if (text && parseFloat(getComputedStyle(node).fontSize) < 11.9) found.push(`text ${getComputedStyle(node).fontSize}: ${name}`);
    }
  }
  if (document.documentElement.scrollWidth > window.innerWidth) found.push('the page is wider than the screen');
  return found;
}, root);

const lines = (page, selector) => page.$$eval(selector, (nodes) => new Set(nodes.filter((node) => node.checkVisibility()).map((node) => { const box = node.getBoundingClientRect(); return Math.round(box.top + box.height / 2); })).size);

for (const language of ['en', 'ar']) {
  for (const width of [320, 390]) {
    test(`the person stands high, the facts are lines, the buttons share one (${language}, ${width})`, () => on(width, language, PROFILE, async (page) => {
      const seen = await page.evaluate(() => {
        const box = (selector) => document.querySelector(selector).getBoundingClientRect();
        const picture = box('.profile-img-container'), name = box('.dlux-account-person h3'), card = box('.dlux-account-person');
        const actions = Array.from(document.querySelectorAll('.dlux-account-actions .btn'), (button) => button.getBoundingClientRect());
        const rtl = document.documentElement.dir === 'rtl';
        return { picture: picture.width, beside: name.top < picture.bottom && (rtl ? name.right <= picture.left : name.left >= picture.right),
          centred: Math.abs((name.top + box('.dlux-profile-tagline').bottom) / 2 - (picture.top + picture.bottom) / 2),
          first: box('.dlux-account-facts .info-label').top, facts: Array.from(document.querySelectorAll('.dlux-account-facts .info-value'), (value) => value.getBoundingClientRect().height),
          atEnd: rtl ? actions.at(-1).left - card.left : card.right - actions.at(-1).right, bottom: card.bottom,
          frame: getComputedStyle(document.querySelector('.glass-profile')).backgroundColor, words: document.querySelector('.dlux-account-actions').innerText.trim().split(/\s*\n\s*/) };
      });
      assert.ok(seen.picture <= 64 && seen.beside && seen.centred <= 6, JSON.stringify(seen));
      assert.ok(seen.first < 330, `the first fact at ${seen.first}`);
      assert.ok(seen.facts[0] < 24 && seen.facts[1] < 24, JSON.stringify(seen.facts));
      assert.ok(seen.atEnd < 16, `${seen.atEnd} left at the end`);
      assert.equal(seen.frame, 'rgba(0, 0, 0, 0)');
      assert.equal(await lines(page, '.dlux-account-actions .btn'), 1);
      const sections = await page.$$eval('.dlux-account-sections .nav-link', (all) => all.map((link) => [link.getBoundingClientRect().width, link.getClientRects().length, link.scrollWidth <= link.clientWidth, link.offsetHeight]));
      assert.ok(sections.every(([wide, , fits, high]) => Math.abs(wide - sections[0][0]) < 1 && fits && high <= 41), JSON.stringify(sections));
      assert.deepEqual(seen.words, language === 'en' ? ['Report', 'Edit', 'Password'] : ['تقرير', 'تعديل', 'كلمة المرور']);
      if (width === 390) assert.ok(seen.bottom < 780, `the whole card ends at ${seen.bottom}`);
    }));
  }

  test(`Security and Devices: one frame each, buttons for a finger beside the words (${language})`, async () => {
    for (const width of [320, 390]) {
      for (const address of [PROFILE, SECURITY, DEVICES]) {
        await on(width, language, address, async (page) => {
          assert.deepEqual(await faults(page, '.glass-profile'), [], `${width} ${address}`);
          const rows = await page.$$eval('.security-method-row, .profile-session-row', (all) => all.map((row) => {
            const box = row.getBoundingClientRect(), buttons = Array.from(row.querySelectorAll('.btn'), (button) => button.getBoundingClientRect());
            const end = buttons.at(-1), rtl = document.documentElement.dir === 'rtl';
            return { side: parseFloat(getComputedStyle(row).borderInlineStartWidth), wide: Math.max(...buttons.map((button) => button.width)) / box.width,
              gap: rtl ? end.left - box.left : box.right - end.right, same: new Set(buttons.map((button) => Math.round(button.top))).size };
          }));
          rows.forEach((row) => assert.ok(row.side === 0 && row.wide < 0.6 && row.gap < 1 && row.same === 1, JSON.stringify([width, address, row])));
          if (address !== PROFILE) assert.ok(rows.length >= 2);
        });
      }
    }
  });

  test(`the form of the profile: a low picture, the buttons pinned, saving last (${language})`, async () => {
    for (const width of [320, 390]) {
      await on(width, language, PROFILE, async (page) => {
        await edit(page);
        assert.deepEqual(await faults(page, `${WINDOW} .modal-content`), []);
        const seen = await page.evaluate((selector) => {
          const root = document.querySelector(selector), body = root.querySelector('.modal-body'), footer = root.querySelector('.modal-footer');
          const small = Array.from(body.querySelectorAll('input')).filter((input) => input.checkVisibility() && parseFloat(getComputedStyle(input).fontSize) < 16).map((input) => input.name);
          const card = body.querySelector('.dlux-file-card').getBoundingClientRect().height, email = body.querySelector('[name="first_name"]').getBoundingClientRect().width;
          body.scrollTop = body.scrollHeight;
          const last = Array.from(body.querySelectorAll('input')).at(-1).getBoundingClientRect();
          return { small, card, wide: email / window.innerWidth, buttons: Array.from(footer.querySelectorAll('button'), (button) => button.type),
            free: footer.getBoundingClientRect().top - last.bottom, end: window.innerHeight - footer.getBoundingClientRect().bottom };
        }, WINDOW);
        assert.deepEqual([seen.small, seen.buttons], [[], ['button', 'submit']]);
        assert.equal(await lines(page, `${WINDOW} .modal-footer button`), 1);
        assert.ok(seen.card < 125 && seen.wide > 0.85 && seen.free >= 0 && seen.end >= 0, JSON.stringify([width, seen]));
      });
    }
  });

  test(`a refused save shows its first error, with the focus in the field (${language})`, () => on(320, language, PROFILE, async (page) => {
    await edit(page);
    await page.fill(`${WINDOW} [name="email"]`, 'other@example.com');
    await page.evaluate((selector) => { document.querySelector(`${selector} .modal-body`).scrollTop = 0; }, WINDOW);
    await page.click(`${WINDOW} .modal-footer [type="submit"]`);
    await page.waitForSelector(`${WINDOW} .is-invalid`);
    await page.waitForTimeout(300);
    const seen = await page.evaluate((selector) => {
      const body = document.querySelector(`${selector} .modal-body`).getBoundingClientRect(), field = document.querySelector(`${selector} .is-invalid`);
      const error = Array.from(document.querySelectorAll(`${selector} .invalid-feedback`)).find((node) => node.checkVisibility()).getBoundingClientRect();
      return { field: field.name, focus: document.activeElement === field, above: field.getBoundingClientRect().top - body.top, below: body.bottom - error.bottom };
    }, WINDOW);
    assert.deepEqual([seen.field, seen.focus], ['current_password', true]);
    assert.ok(seen.above >= 0 && seen.below >= 0, JSON.stringify(seen));
  }));

  test(`what others see of a person, and the form an administrator opens (${language})`, () => on(320, language, '/sys/users/', async (page) => {
    await openWindow(page, `/sys/users/${other}/modal/`, '.info-label');
    const facts = await page.$$eval(`${WINDOW} .dlux-account-facts > * > *`, (rows) => rows.map((row) => ({ height: row.getBoundingClientRect().height, side: getComputedStyle(row).borderInlineStartWidth, fill: getComputedStyle(row).backgroundColor })));
    assert.ok(facts.length >= 9 && facts.filter((row) => row.height < 40).length >= 6, JSON.stringify(facts));
    assert.ok(facts.every((row) => row.side === '0px' && row.fill === 'rgba(0, 0, 0, 0)'));
    assert.equal(await page.$eval(`${WINDOW} .profile-session-row`, (row) => getComputedStyle(row).display), 'grid');
    const away = await page.$eval(`${WINDOW} [data-dlux-account-row]`, (row) => { const box = row.getBoundingClientRect(), button = row.querySelector('.btn').getBoundingClientRect(); return document.documentElement.dir === 'rtl' ? button.left - box.left : box.right - button.right; });
    assert.ok(away < 1, `${away} from the inline end`);
    assert.match(await page.innerText(`${WINDOW} .modal-footer`), language === 'en' ? /^\s*Report\s+Close/ : /^\s*تقرير\s+إغلاق/);
    assert.deepEqual(await faults(page, `${WINDOW} .modal-content`), []);
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    await openWindow(page, `/sys/modals/users/${other}/`, 'input[name="email"]');
    assert.deepEqual(await faults(page, `${WINDOW} .modal-content`), []);
    const active = await page.$eval(`${WINDOW} label[for="id_is_active"]`, (label) => label.getBoundingClientRect().height);
    assert.ok(active >= 39.5, `${active}`);
  }));
}

test('the switches of the password window are as large as a finger, and beside their words', () => on(390, 'en', SECURITY, async (page) => {
  await page.click('.glass-card [data-bs-target="#resetPasswordModal"]');
  await page.waitForSelector('#resetPasswordModal.show');
  await page.waitForTimeout(400);
  assert.equal(await page.innerText('#resetPasswordModal [name="change_password"]'), 'Change');
  const missed = await page.$$eval('#resetPasswordModal .form-check-input', (inputs) => inputs.filter((input) => {
    const box = input.getBoundingClientRect(), words = input.closest('.dlux-settings-toggle-field').firstElementChild.getBoundingClientRect();
    const hit = (up) => document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2 + up) === input;
    return box.width < 43.5 || !hit(-19) || !hit(19) || box.left < words.right;
  }).map((input) => input.name));
  assert.deepEqual(missed, []);
}));

test('reached in place, the page has its phone layout, and the end of it is free', () => on(390, 'en', '/accounts/overview/', async (page) => {
  await page.evaluate(() => { window.e2eKept = true; });
  await page.click('[data-dlux-account-tab="user_profile"]');
  await page.waitForFunction(() => document.querySelector('.profile-img-container')?.getBoundingClientRect().width === 60 && !document.documentElement.hasAttribute('data-dlux-inplace-busy'));
  await page.click('[data-dlux-account-section="devices"]');
  await page.waitForSelector('.profile-session-row');
  assert.equal(await page.evaluate(() => window.e2eKept), true);
  const free = await page.evaluate(() => {
    window.scrollTo(0, document.scrollingElement.scrollHeight);
    const last = Array.from(document.querySelectorAll('.profile-session-row .btn')).at(-1);
    return document.querySelector('.dlux-footer').getBoundingClientRect().top - last.getBoundingClientRect().bottom;
  });
  assert.ok(free >= 0, `under the footer: ${free}`);
}));

test('an address in Security stays in one piece on the smallest phone', () => on(320, 'en', SECURITY, async (page) => {
  assert.equal(await page.$eval('[data-dlux-connected-accounts] bdi', (address) => address.getClientRects().length && Math.round(address.getBoundingClientRect().height / parseFloat(getComputedStyle(address).lineHeight))), 1);
}));

test('a pill under a field gets its own room', () => on(390, 'en', PROFILE, async (page) => {
  await edit(page);
  const gap = await page.evaluate((selector) => {
    const field = document.querySelector(`${selector} [name="first_name"]`), next = document.querySelector(`${selector} label[for="id_last_name"]`);
    const pill = Object.assign(document.createElement('span'), { textContent: 'pill' });
    pill.style.cssText = 'display:block;height:28px';
    field.after(pill);
    return next.getBoundingClientRect().top - pill.getBoundingClientRect().bottom;
  }, WINDOW);
  assert.ok(gap >= 4, `${gap}`);
}));

for (const language of ['en', 'ar']) {
  test(`with Large Text nothing leaves the screen (${language})`, async () => {
    for (const address of [PROFILE, SECURITY, DEVICES]) {
      await on(320, language, address, async (page) => {
        await page.evaluate(() => document.documentElement.classList.add('accessibility-large-text'));
        await page.waitForTimeout(200);
        const over = await page.evaluate(() => Array.from(document.querySelectorAll('.glass-profile .btn, .glass-profile h5, .glass-profile .info-value, .security-method-row > :first-child')).filter((node) => {
          const box = node.getBoundingClientRect(), card = node.closest('.glass-card, .dlux-account-person').getBoundingClientRect();
          return node.checkVisibility() && box.width && (box.left < card.left || box.right > card.right || node.scrollWidth > node.clientWidth + 1);
        }).map((node) => `${node.className} ${node.textContent.trim()}`));
        assert.deepEqual(over, [], address);
        const high = await page.$$eval('.dlux-account-sections .nav-link', (all) => all.map((link) => link.offsetHeight));
        assert.ok(Math.max(...high) <= 41, `a section on two lines: ${high}`);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1), false, address);
      });
    }
    await on(320, language, '/sys/users/', async (page) => {
      await page.evaluate(() => document.documentElement.classList.add('accessibility-large-text'));
      await openWindow(page, `/sys/users/${other}/modal/`, '.info-label');
      assert.deepEqual(await faults(page, `${WINDOW} .modal-content`), []);
      const over = await page.$$eval(`${WINDOW} .badge`, (badges) => badges.filter((badge) => {
        const box = badge.getBoundingClientRect(), row = (badge.closest('.profile-session-main, .info-value') || badge.parentElement).getBoundingClientRect();
        return box.left < row.left - 0.5 || box.right > row.right + 0.5;
      }).map((badge) => badge.textContent.trim()));
      assert.deepEqual(over, []);
      assert.equal(await lines(page, `${WINDOW} .modal-footer .btn`), 1);
    });
  });
}

test('turned sideways and back, the form has its buttons where they belong', () => on(844, 'en', PROFILE, async (page) => {
  const seen = () => page.evaluate((selector) => {
    const footer = document.querySelector(`${selector} .modal-footer`), buttons = Array.from(document.querySelectorAll(`${selector} form button[type="submit"], ${selector} form .dynamic-back-btn, ${selector} form [data-bs-dismiss], ${selector} .modal-footer button`));
    return { pinned: footer.checkVisibility(), types: buttons.map((button) => button.type), inside: buttons.every((button) => footer.contains(button)), below: Math.max(...buttons.map((button) => button.getBoundingClientRect().bottom)) };
  }, WINDOW);
  const turn = async (width, height) => { await page.setViewportSize({ width, height }); await page.waitForTimeout(200); };
  await turn(844, 390);
  await edit(page);
  await page.fill(`${WINDOW} [name="first_name"]`, 'Maryam');
  const sideways = await seen();
  assert.deepEqual([sideways.pinned, sideways.types], [false, ['submit', 'button']]);
  for (let round = 0; round < 2; round += 1) {
    await turn(390, 780);
    const upright = await seen();
    assert.deepEqual([upright.pinned, upright.inside, upright.types], [true, true, ['button', 'submit']]);
    assert.ok(upright.below <= 780, `${upright.below}`);
    await turn(844, 390);
    assert.deepEqual((await seen()).types, sideways.types);
    assert.equal((await seen()).pinned, false);
  }
  await turn(390, 780);
  assert.equal(await page.inputValue(`${WINDOW} [name="first_name"]`), 'Maryam');
  await page.click(`${WINDOW} .modal-footer [type="submit"]`);
  await page.waitForFunction((selector) => !document.querySelector(selector).classList.contains('show'), WINDOW);
}));

test('the words over a two-factor code can be read', () => on(390, 'en', SECURITY, async (page) => {
  const [text, card] = await page.evaluate(() => {
    const words = document.getElementById('otp-instruction'), window_ = words.closest('.modal');
    window_.classList.add('d-block');
    return [getComputedStyle(words).color, getComputedStyle(words.closest('.modal-content')).backgroundColor];
  });
  const light = (colour) => { const [r, g, b] = colour.match(/[\d.]+/g).map(Number); return (r + g + b) / 3; };
  assert.ok(light(card) - light(text) > 100, `${text} on ${card}`);
}));

test('a wide screen keeps its layout', () => on(1280, 'en', PROFILE, async (page) => {
  const seen = await page.evaluate(() => {
    const box = (selector) => document.querySelector(selector).getBoundingClientRect();
    return { picture: box('.profile-img-container').width, after: box('.profile-img-container').left > box('.dlux-account-facts').right, padding: getComputedStyle(document.querySelector('.glass-profile')).paddingTop };
  });
  assert.deepEqual(seen, { picture: 200, after: true, padding: '32px' });
  assert.match(await page.innerText('.dlux-account-actions'), /User Report\s+Edit\s+Change Password/);
  await edit(page);
  assert.equal(await page.locator(`${WINDOW} .modal-body [type="submit"]`).count(), 1);
  assert.equal(await page.locator(`${WINDOW} .modal-footer`).isVisible(), false);
}));

test('a password that is due has one frame, and a button for a finger', async () => {
  const due = (value) => inDjango(`
from dlux.models import Profile
profile = Profile.objects.get(user__username='visual')
profile.preferences = {**(profile.preferences or {}), 'force_password_change': ${value ? 'True' : 'False'}}
profile.save()`);
  due(true);
  try {
    await on(390, 'en', PROFILE, async (page) => {
      const seen = await page.evaluate(() => {
        const card = document.querySelector('.glass-profile'), alert = card.querySelector('.alert').getBoundingClientRect(), button = card.querySelector('.alert .btn').getBoundingClientRect();
        return { frame: getComputedStyle(card).backgroundColor, wide: alert.width, button: button.height, end: alert.right - button.right };
      });
      assert.equal(seen.frame, 'rgba(0, 0, 0, 0)');
      assert.ok(seen.wide > 360 && seen.button >= 39.5 && seen.end < 20, JSON.stringify(seen));
    });
  } finally { due(false); }
});

test('a phone number in a form keeps its plus sign in front in Arabic', async () => {
  for (const [width, language, direction] of [[390, 'ar', 'ltr'], [1280, 'ar', 'ltr'], [1280, 'en', 'ltr']]) {
    await on(width, language, '/accounts/overview/', async (page) => {
      await openWindow(page, `/sys/modals/users/${other}/`, 'input[name="phone"]');
      const seen = await page.$eval('input[name="phone"]', (input) => {
        const { direction: way, textAlign } = getComputedStyle(input);
        return [way, textAlign];
      });
      assert.deepEqual(seen, [direction, language === 'ar' ? 'right' : 'start'], `${width} ${language}`);
    });
  }
});
