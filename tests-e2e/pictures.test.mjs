// Pictures on file cards: shown on the card, and a large photo is shrunk before it is sent.
//
// The first part runs the file card under a security policy that allows no blob: pictures,
// the second the real pages: the logo in System Settings and the Asset Manager.

import { test, describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, openWizard, chromium, BASE } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(HERE, '..');
const STATIC = path.join(ROOT, 'dlux', 'static');
const PY = path.join(ROOT, '.venv', 'bin', 'python');
const NONCE = 'page-nonce-123';
const POLICY = `default-src 'none'; script-src 'self' 'nonce-${NONCE}'; style-src 'self'; font-src 'self'; img-src 'self' data:`;
const python = (code) => execFileSync(PY, ['-c', code], {
  cwd: ROOT, maxBuffer: 64 * 1024 * 1024, env: { ...process.env, DJANGO_SETTINGS_MODULE: 'dlux.tests.settings', PYTHONPATH: ROOT },
});

/** A picture with a green top left quarter; `orientation` 6 is a phone held upright. */
const picture = ({ size = [3000, 2000], format = 'JPEG', orientation = 0, noise = true, quality = 95 }) => python(`
# A camera's quality: the browser's copy of the same size would not be smaller otherwise.
import io, sys
from PIL import Image
size = (${size.join(', ')})
image = ${noise ? "Image.effect_noise(size, 40).convert('RGB')" : "Image.new('RGB', size, (200, 30, 30))"}
image.paste((0, 160, 0), (0, 0, size[0] // 2, size[1] // 2))
exif = Image.Exif(); exif[0x010F] = 'HIDDEN-PLACE'
if ${orientation}: exif[0x0112] = ${orientation}
out = io.BytesIO(); image.save(out, '${format}', exif=exif, quality=${quality}); sys.stdout.buffer.write(out.getvalue())`);

/** Two reds, of which a plain screen shows only one, in the colours of a phone's screen, or for a printer. */
const reds = ({ mode = 'RGB', size = [2400, 1800], dpi = '(300, 300)' } = {}) => python(`
import io, struct, sys
from PIL import Image, ImageCms
profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
for at in range(132, 132 + 12 * int.from_bytes(profile[128:132], 'big'), 12):
    xyz = {b'rXYZ': (0.51512, 0.2412, -0.00105), b'gXYZ': (0.29198, 0.69225, 0.04189), b'bXYZ': (0.1571, 0.06657, 0.78407)}.get(bytes(profile[at:at + 4]))
    if xyz: struct.pack_into('>iii', profile, int.from_bytes(profile[at + 4:at + 8], 'big') + 8, *(round(part * 65536) for part in xyz))
profile = bytes(profile).replace('sRGB'.encode('utf-16-be'), 'P3P3'.encode('utf-16-be')).replace(b'sRGB', b'P3P3')
image = Image.effect_noise((${size.join(', ')}), 40).convert('RGB')
image.paste((255, 0, 0), (0, 0, 800, 800)); image.paste((240, 40, 30), (800, 0, 1600, 800))
out = io.BytesIO(); options = {'icc_profile': profile} if '${mode}' == 'RGB' else {}
image.convert('${mode}').save(out, 'JPEG', quality=95, dpi=${dpi}, **options); sys.stdout.buffer.write(out.getvalue())`);

/** What Pillow finds in the file the input would send. */
const looked = async (page, name) => {
  const bytes = await page.evaluate(async (field) => {
    const file = document.querySelector(`input[name="${field}"]`).files[0];
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.readAsDataURL(file);
    });
  }, name);
  return JSON.parse(execFileSync(PY, ['-c', `
import base64, io, json, sys
from PIL import Image, ImageCms
data = base64.b64decode(sys.stdin.read()); image = Image.open(io.BytesIO(data)); image.load()
print(json.dumps({'headers': data.count(b'JFIF'), 'size': image.size, 'mode': image.mode, 'dpi': [round(value) for value in image.info.get('dpi', ())],
                  'reds': [image.getpixel((image.width * part // 6, 50)) for part in (1, 3)]}))`], { cwd: ROOT, input: bytes }).toString());
};

const photo = (buffer, name = 'IMG_2041.jpg', mimeType = 'image/jpeg') => ({ name, mimeType, buffer });

/** What the input would send: size, type, name, drawn size, and whether the camera's notes are still in. */
const chosen = (page, name) => page.evaluate(async (field) => {
  const file = document.querySelector(`input[name="${field}"]`).files[0];
  if (!file) return null;
  const text = new TextDecoder('latin1').decode(await file.arrayBuffer());
  const drawn = await window.realCreateImageBitmap(file).catch(() => null);
  let corner = null;
  if (drawn) {
    const canvas = new OffscreenCanvas(drawn.width, drawn.height);
    const context = canvas.getContext('2d');
    context.drawImage(drawn, 0, 0);
    const [red, green] = context.getImageData(drawn.width - 20, 20, 1, 1).data;
    corner = green > 110 && red < 90 ? 'green' : 'other';
  }
  return {
    size: file.size, type: file.type, name: file.name, drawn: drawn && [drawn.width, drawn.height],
    topRight: corner, hidden: text.includes('HIDDEN-PLACE'),
  };
}, name);

const card = (page, name) => page.evaluate((field) => {
  const input = document.querySelector(`input[name="${field}"]`);
  const widget = input.closest('[data-dlux-file-widget]');
  const holder = widget.querySelector('[data-dlux-file-icon]');
  const shown = holder.querySelector('canvas, img');
  const box = shown?.getBoundingClientRect();
  return {
    picture: shown ? shown.tagName : '',
    ratio: box ? Math.round((box.width / box.height) * 100) / 100 : 0,
    height: box ? Math.round(box.height) : 0,
    icon: getComputedStyle(holder.querySelector('i')).display !== 'none',
    name: widget.querySelector('[data-dlux-file-name]').textContent.trim(),
    refused: input.validationMessage,
    alarm: widget.classList.contains('is-invalid') || !widget.querySelector('[data-dlux-file-client-error]').hidden,
  };
}, name);

/** Every large photo takes a moment to decode, as on a phone. */
const slowDecoding = () => {
  const real = window.createImageBitmap.bind(window);
  window.createImageBitmap = async (file, ...rest) => {
    if (file.size > 300 * 1024) await new Promise((resolve) => { setTimeout(resolve, 700); });
    return real(file, ...rest);
  };
};

/** Large photos wait in decoding while `e2eHold` is set, however busy the computer is. */
const heldDecoding = () => {
  const real = window.createImageBitmap.bind(window);
  window.e2eWaiting = 0;
  window.createImageBitmap = async (file, ...rest) => {
    if (file.size > 300 * 1024 && window.e2eHold) {
      window.e2eWaiting += 1;
      while (window.e2eHold) await new Promise((resolve) => { setTimeout(resolve, 20); });
    }
    return real(file, ...rest);
  };
};

describe('a file card under a strict policy', { concurrency: 1 }, () => {
  let server;
  let browser;
  let address;
  const files = {};

  before(async () => {
    files.sideways = picture({ orientation: 6 });
    files.small = picture({ size: [300, 200] });
    files.png = picture({ size: [1500, 1000], format: 'PNG' });
    files.stored = picture({ size: [400, 200], noise: false });
    files.fits = picture({ size: [880, 880] });
    files.light = picture({ size: [3100, 2200], quality: 30 });
    files.clear = python(`
import io, sys
from PIL import Image
image = Image.effect_noise((2000, 1200), 60).convert('RGBA'); image.paste((0, 0, 0, 0), (0, 0, 2000, 600))
out = io.BytesIO(); image.save(out, 'PNG'); sys.stdout.buffer.write(out.getvalue())`);
    const cards = python(`
import django; django.setup()
from types import SimpleNamespace
from dlux.widgets import DluxFileInput
def card(name, value=None, **options):
    attrs = options.pop('attrs', {})
    widget = DluxFileInput(field_label=name, **options)
    widget.is_required = False
    return widget.render(name, value, {'id': 'id_' + name, **attrs})
stored = SimpleNamespace(url='/stored/12/', name='portraits/stored.jpg')
paper = SimpleNamespace(url='/stored/paper.pdf', name='papers/paper.pdf')
drawing = SimpleNamespace(url='/stored/drawing.svg', name='papers/drawing.svg')
print(card('photo', picture_edge=900, attrs={'data-max-file-bytes': 1024 * 1024}))
print(card('shown', picture_edge=0))
print(card('large', picture_edge=3000))
print(card('plain'))
print(card('stored', stored, picture_edge=900))
print(card('paper', paper, picture_edge=900))
print(card('drawing', drawing, picture_edge=900))
`).toString();
    const html = `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/static/bootstrap/bootstrap.min.css">
<link rel="stylesheet" href="/static/dlux/helpers/filefield/css/main.css">
<link rel="stylesheet" href="/project.css"></head>
<body><form>${cards}</form><script src="/static/dlux/helpers/filefield/js/main.js" nonce="${NONCE}"></script></body></html>`;
    server = http.createServer((req, res) => {
      const url = req.url.split('?')[0];
      if (url === '/') {
        res.writeHead(200, { 'Content-Type': 'text/html', 'Content-Security-Policy': POLICY });
        return res.end(html);
      }
      if (url === '/project.css') {
        // As a project with pictures of its own on the cards has it.
        res.writeHead(200, { 'Content-Type': 'text/css' });
        return res.end('[data-dlux-file-icon] > img { display: none; }');
      }
      if (url === '/stored/12/') {
        res.writeHead(200, { 'Content-Type': 'image/jpeg' });
        return res.end(files.stored);
      }
      if (url.startsWith('/stored/')) files.paperAsked = true;
      const file = path.join(STATIC, url.replace(/^\/static\//, '/'));
      if (!url.startsWith('/static/') || !file.startsWith(STATIC) || !fs.existsSync(file)) {
        res.writeHead(404);
        return res.end();
      }
      res.writeHead(200, { 'Content-Type': file.endsWith('.css') ? 'text/css' : 'application/javascript' });
      return res.end(fs.readFileSync(file));
    });
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    address = `http://127.0.0.1:${server.address().port}/`;
    browser = await chromium.launch();
  }, { timeout: 120000 });

  after(async () => {
    await browser?.close();
    await new Promise((resolve) => server.close(resolve));
  });

  async function open(change = () => {}) {
    const page = await browser.newPage({ viewport: { width: 420, height: 900 } });
    page.problems = [];
    page.on('pageerror', (e) => page.problems.push(`THROWN: ${e}`));
    await page.addInitScript(() => {
      window.realCreateImageBitmap = window.createImageBitmap.bind(window);
      window.blocked = [];
      document.addEventListener('securitypolicyviolation', (e) => window.blocked.push(`${e.effectiveDirective} ${e.blockedURI}`));
    });
    await page.addInitScript(change);
    await page.goto(address, { waitUntil: 'networkidle' });
    return page;
  }

  async function close(page) {
    const blocked = await page.evaluate(() => window.blocked);
    await page.close();
    assert.deepEqual(blocked, []);
    assert.deepEqual(page.problems, []);
  }

  const waitForPicture = (page, name) => page.waitForFunction((field) => document.querySelector(`input[name="${field}"]`)
    .closest('[data-dlux-file-widget]').querySelector('.has-picture'), name, { timeout: 15000 });

  test('a large photo is sent small and upright, and shows on the card', async () => {
    const page = await open();
    assert.ok(files.sideways.length > 1024 * 1024, 'the photo is over the limit of the field');
    await page.setInputFiles('input[name=photo]', photo(files.sideways));
    await waitForPicture(page, 'photo');
    const sent = await chosen(page, 'photo');
    assert.deepEqual([sent.drawn, sent.type, sent.name, sent.hidden], [[600, 900], 'image/jpeg', 'IMG_2041.jpg', false]);
    assert.equal(sent.topRight, 'green', 'turned the way the phone was held');
    assert.ok(sent.size < 1024 * 1024);
    const shown = await card(page, 'photo');
    assert.deepEqual([shown.picture, shown.ratio, shown.icon, shown.name, shown.refused], ['CANVAS', 0.67, false, 'IMG_2041.jpg', '']);
    assert.ok(shown.height > 40 && shown.height <= 48, `${shown.height}px high`);
    await page.click('[data-dlux-file-widget]:has(input[name=photo]) [data-dlux-file-clear]');
    assert.deepEqual([(await card(page, 'photo')).picture, (await card(page, 'photo')).icon], ['', true]);
    await close(page);
  });

  test('the change event still comes once, and a dropped photo is shrunk too', async () => {
    const page = await open();
    await page.evaluate(() => {
      window.changes = 0;
      document.addEventListener('change', () => { window.changes += 1; });
    });
    const data = await page.evaluateHandle((bytes) => {
      const transfer = new DataTransfer();
      transfer.items.add(new File([Uint8Array.from(atob(bytes), (c) => c.charCodeAt(0))], 'dropped.jpg', { type: 'image/jpeg' }));
      return transfer;
    }, files.sideways.toString('base64'));
    await page.dispatchEvent('[data-dlux-file-widget]:has(input[name=photo]) [data-dlux-file-drop]', 'drop', { dataTransfer: data });
    await waitForPicture(page, 'photo');
    assert.deepEqual((await chosen(page, 'photo')).drawn, [600, 900]);
    assert.equal(await page.evaluate(() => window.changes), 1);
    await close(page);
  });

  test('what needs no shrinking is sent as it is', async () => {
    const page = await open();
    for (const [field, file] of [
      ['photo', photo(files.small)], ['photo', photo(files.png, 'logo.png', 'image/png')],
      ['shown', photo(files.sideways)], ['plain', photo(files.sideways)], ['photo', photo(files.fits)],
      // Longer than the card asks for, but the browser's copy of it would be the heavier file.
      ['large', photo(files.light)],
    ]) {
      await page.setInputFiles(`input[name=${field}]`, file);
      if (field === 'plain') await page.waitForTimeout(500);
      else await waitForPicture(page, field);
      const sent = await chosen(page, field);
      assert.deepEqual([sent.size, sent.hidden], [file.buffer.length, true], `${field} ${file.name}`);
      assert.equal((await card(page, field)).picture, field === 'plain' ? '' : 'CANVAS');
      await page.setInputFiles(`input[name=${field}]`, []);
    }
    await close(page);
  });

  test('a see-through picture called .jpg is sent as it is', async () => {
    const page = await open();
    assert.ok(files.clear.length > 300 * 1024);
    await page.setInputFiles('input[name=photo]', photo(files.clear, 'logo.jpg'));
    await waitForPicture(page, 'photo');
    assert.equal((await chosen(page, 'photo')).size, files.clear.length);
    await close(page);
  });

  test('the smaller copy prints as large and keeps the colours of a phone\'s screen', async () => {
    const page = await open();
    await page.setInputFiles('input[name=photo]', photo(reds()));
    await waitForPicture(page, 'photo');
    const sent = await looked(page, 'photo');
    assert.deepEqual([sent.size, sent.mode, sent.dpi, sent.headers], [[900, 675], 'RGB', [113, 113], 1]);
    const [first, second] = sent.reds;
    assert.ok(first[1] < 12 && second[1] > 28 && second[1] < 52, `two reds: ${JSON.stringify(sent.reds)}`);

    // A photo the browser itself wrote, whose profile has another name.
    await page.evaluate(async () => {
      const canvas = new OffscreenCanvas(3000, 2000);
      const context = canvas.getContext('2d', { colorSpace: 'display-p3' });
      const noise = context.createImageData(3000, 2000);
      noise.data.forEach((_value, at) => { noise.data[at] = at % 4 === 3 ? 255 : Math.random() * 255; });
      context.putImageData(noise, 0, 0);
      context.fillStyle = 'color(display-p3 1 0 0)';
      context.fillRect(0, 0, 1000, 800);
      context.fillStyle = 'color(display-p3 0.94 0.157 0.118)';
      context.fillRect(1000, 0, 1000, 800);
      const files = new DataTransfer();
      files.items.add(new File([await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.95 })], 'own.jpg', { type: 'image/jpeg' }));
      const input = document.querySelector('input[name=stored]');
      input.files = files.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await page.waitForFunction(() => document.querySelector('input[name=stored]').closest('[data-dlux-file-widget]').querySelector('.has-picture canvas'));
    const again = await looked(page, 'stored');
    assert.equal(again.size[0], 900);
    assert.ok(again.reds[0][1] < 12 && again.reds[1][1] > 28, `two reds: ${JSON.stringify(again.reds)}`);
    await close(page);
  });

  test('a print size only the camera\'s note gives is kept too', async () => {
    const page = await open();
    for (const [order, unit, dots, expected] of [['>', 2, 300, 90], ['<', 2, 300, 90], ['>', 3, 100, 76], ['>', 2, 0, 0], ['>', 2, 70000, 0]]) {
      await page.setInputFiles('input[name=photo]', photo(python(`
import io, sys
from PIL import Image
exif = Image.Exif(); exif.endian = '${order}'; exif[0x011A] = float(${dots}); exif[0x0128] = ${unit}
out = io.BytesIO(); Image.effect_noise((3000, 2000), 40).convert('RGB').save(out, 'JPEG', quality=95, exif=exif)
data = out.getvalue(); sys.stdout.buffer.write(data[:2] + data[4 + int.from_bytes(data[4:6], 'big'):])`)));
      await waitForPicture(page, 'photo');
      const sent = await looked(page, 'photo');
      assert.deepEqual([sent.size, sent.dpi], [[900, 600], expected ? [expected, expected] : []], `${dots} in unit ${unit}`);
    }
    await close(page);
  });

  test('a photo for a printer, or with two densities, is sent as it is', async () => {
    const page = await open();
    for (const file of [reds({ mode: 'CMYK' }), reds({ dpi: '(300, 150)' })]) {
      await page.setInputFiles('input[name=stored]', photo(file));
      await page.waitForFunction(() => document.querySelector('input[name=stored]').closest('[data-dlux-file-widget]').querySelector('.has-picture canvas'));
      assert.equal((await chosen(page, 'stored')).size, file.length);
      await page.setInputFiles('input[name=stored]', []);
    }
    await close(page);
  });

  test('while a photo is being shrunk the card waits without an alarm', async () => {
    const page = await open(slowDecoding);
    await waitForPicture(page, 'stored');
    await page.setInputFiles('input[name=stored]', photo(files.sideways));
    let now = await card(page, 'stored');
    assert.deepEqual([now.name, now.picture, now.icon], ['IMG_2041.jpg', '', true], 'not the old picture under the new name');
    await waitForPicture(page, 'stored');

    await page.setInputFiles('input[name=photo]', photo(files.sideways, 'first.jpg'));
    now = await card(page, 'photo');
    assert.deepEqual([now.alarm, now.refused], [false, 'The photo is being prepared. Try again in a moment.']);
    // The end of the first one says nothing about the second.
    await page.waitForTimeout(400);
    await page.setInputFiles('input[name=photo]', photo(files.sideways, 'second.jpg'));
    await page.waitForTimeout(500);
    now = await card(page, 'photo');
    assert.deepEqual([now.alarm, now.refused], [false, 'The photo is being prepared. Try again in a moment.']);
    await waitForPicture(page, 'photo');
    now = await card(page, 'photo');
    assert.deepEqual([now.name, now.alarm, now.refused], ['second.jpg', false, '']);
    await close(page);
  });

  test('of two files dropped on a card for one the first is taken', async () => {
    const page = await open();
    const data = await page.evaluateHandle(() => {
      const transfer = new DataTransfer();
      for (const name of ['first.txt', 'second.txt']) transfer.items.add(new File(['x'], name));
      return transfer;
    });
    const drop = (field) => page.dispatchEvent(`[data-dlux-file-widget]:has(input[name=${field}]) [data-dlux-file-drop]`, 'drop', { dataTransfer: data });
    const names = (field) => page.$eval(`input[name=${field}]`, (input) => [...input.files].map(({ name }) => name));
    await drop('plain');
    assert.deepEqual(await names('plain'), ['first.txt']);
    await page.$eval('input[name=shown]', (input) => { input.multiple = true; });
    await drop('shown');
    assert.deepEqual(await names('shown'), ['first.txt', 'second.txt']);
    await close(page);
  });

  test('a form saved at once does not send a photo over the limit', async () => {
    const page = await open();
    const now = await page.evaluate(async (bytes) => {
      const input = document.querySelector('input[name=photo]');
      const transfer = new DataTransfer();
      transfer.items.add(new File([Uint8Array.from(atob(bytes), (c) => c.charCodeAt(0))], 'IMG_1.jpg', { type: 'image/jpeg' }));
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      return input.form.checkValidity();
    }, files.sideways.toString('base64'));
    assert.equal(now, false);
    await waitForPicture(page, 'photo');
    assert.equal(await page.evaluate(() => document.querySelector('input[name=photo]').form.checkValidity()), true);
    assert.equal((await card(page, 'photo')).refused, '');
    await close(page);
  });

  test('a file that is no picture keeps the icon, and the size limit holds', async () => {
    const page = await open();
    await page.setInputFiles('input[name=photo]', photo(Buffer.alloc(2 * 1024 * 1024, 1), 'letter.pdf', 'application/pdf'));
    await page.waitForFunction(() => document.querySelector('input[name=photo]').validationMessage);
    const shown = await card(page, 'photo');
    assert.deepEqual([shown.picture, shown.icon], ['', true]);
    await page.setInputFiles('input[name=photo]', photo(Buffer.from('not a photo'.repeat(60000)), 'broken.jpg'));
    await page.waitForFunction(() => !document.querySelector('input[name=photo]').validationMessage);
    assert.equal((await card(page, 'photo')).picture, '');
    await close(page);
  });

  test('a stored picture shows until it is cleared or replaced; a stored PDF is not fetched', async () => {
    const page = await open();
    await waitForPicture(page, 'stored');
    let shown = await card(page, 'stored');
    assert.deepEqual([shown.picture, shown.ratio, shown.icon], ['IMG', 2, false]);
    await page.click('[data-dlux-file-widget]:has(input[name=stored]) [data-dlux-file-clear]');
    shown = await card(page, 'stored');
    assert.deepEqual([shown.picture, shown.icon], ['', true]);
    await page.setInputFiles('input[name=stored]', photo(files.sideways));
    await waitForPicture(page, 'stored');
    assert.equal((await card(page, 'stored')).picture, 'CANVAS');
    shown = await card(page, 'paper');
    assert.deepEqual([shown.picture, shown.icon, files.paperAsked], ['', true, undefined]);
    shown = await card(page, 'drawing');
    assert.deepEqual([shown.picture, shown.icon], ['', true]);
    await close(page);
  });

  test('a photo chosen while the first is being shrunk is the one that is sent', async () => {
    const page = await open(slowDecoding);
    await page.setInputFiles('input[name=photo]', photo(files.sideways, 'first.jpg'));
    await page.waitForTimeout(100);
    await page.setInputFiles('input[name=photo]', photo(files.small, 'second.jpg'));
    await page.waitForTimeout(1200);
    assert.deepEqual([(await chosen(page, 'photo')).name, (await card(page, 'photo')).name], ['second.jpg', 'second.jpg']);
    assert.equal((await card(page, 'photo')).ratio, 1.5);
    await close(page);
  });

  test('a browser that cannot shrink or turn a photo sends it as it is', async () => {
    const cannot = await open(() => { delete window.createImageBitmap; });
    await cannot.setInputFiles('input[name=photo]', photo(files.sideways));
    await cannot.waitForFunction(() => document.querySelector('input[name=photo]').validationMessage);
    assert.equal((await chosen(cannot, 'photo')).size, files.sideways.length);
    await close(cannot);

    const ignores = await open(() => {
      // The probe is the only file this small: answer as a browser that ignores its orientation.
      const real = window.createImageBitmap.bind(window);
      window.createImageBitmap = (file, ...rest) => (file.size < 1000 ? real(new ImageData(2, 1)) : real(file, ...rest));
    });
    await ignores.setInputFiles('input[name=photo]', photo(files.sideways));
    await ignores.waitForFunction(() => document.querySelector('input[name=photo]').validationMessage);
    await waitForPicture(ignores, 'photo');
    assert.equal((await chosen(ignores, 'photo')).size, files.sideways.length);
    await close(ignores);

    // A browser that hides its fingerprint reads noise back from a canvas.
    const hides = await open(() => {
      const real = CanvasRenderingContext2D.prototype.getImageData;
      CanvasRenderingContext2D.prototype.getImageData = function (...where) {
        const data = real.apply(this, where);
        for (let index = 0; index < data.data.length; index += 1) data.data[index] = (index * 89) % 256;
        return data;
      };
    });
    await hides.setInputFiles('input[name=photo]', photo(files.sideways));
    await hides.waitForFunction(() => document.querySelector('input[name=photo]').validationMessage);
    await waitForPicture(hides, 'photo');
    assert.equal((await chosen(hides, 'photo')).size, files.sideways.length);
    await close(hides);
  });
});

describe('a logo in the setup wizard', { concurrency: 1 }, () => {
  let server;
  let browser;

  before(async () => {
    server = await startServer({ configured: false });
    browser = await chromium.launch();
  }, { timeout: 120000 });

  after(async () => {
    await browser?.close();
    await server?.stop();
  });

  test('a large logo is shrunk before it is sent and shows on its card', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openWizard(page);
      const large = picture({ size: [4600, 3000], orientation: 6 });
      const upload = page.waitForRequest((request) => request.url().includes('assets/upload'));
      await page.locator('[name="logo_upload"]').setInputFiles(photo(large, 'logo.jpg'));
      const sent = Number((await (await upload).allHeaders())['content-length']);
      assert.ok(sent < large.length * 0.8, `${sent} of ${large.length}`);
      await page.waitForFunction(() => document.querySelector('[name="logo_asset"]')?.value);
      const shown = page.locator('[data-asset-picker]:has([name="logo_asset"]) .has-picture img');
      await shown.waitFor();
      const [width, height, address] = await shown.evaluate((img) => [img.naturalWidth, img.naturalHeight, new URL(img.src).pathname]);
      assert.deepEqual([width, height], [2504, 3840]);
      assert.match(address, /\.jpg$/);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('what is chosen while a photo is being shrunk takes its place', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    const picker = '[data-asset-picker]:has([name="logo_asset"])';
    const upload = page.locator('[name="logo_upload"]');
    const now = () => page.$eval(picker, (widget) => ({
      asset: widget.querySelector('[name="logo_asset"]').value,
      name: widget.querySelector('[data-dlux-file-name]').textContent.trim(),
      files: widget.querySelector('[name="logo_upload"]').files.length,
    }));
    const selected = async (name) => {
      await page.waitForFunction(([where, title]) => {
        const widget = document.querySelector(where);
        return widget.querySelector('[name="logo_asset"]').value && widget.querySelector('[data-dlux-file-name]').textContent.trim() === title;
      }, [picker, name]);
      return (await now()).asset;
    };
    const sent = [];
    page.on('response', async (response) => {
      if (response.url().includes('assets/upload')) sent.push(response.json().then(({ assets }) => assets[0].title));
    });
    try {
      await openWizard(page);
      await page.evaluate(heldDecoding);
      // Both are being shrunk at once, and then `between` happens, before either is done.
      const chooseTwo = async (first, next, between = async () => {}) => {
        await page.evaluate(() => { window.e2eHold = true; window.e2eWaiting = 0; });
        for (const [at, file] of [first, next].entries()) {
          await upload.setInputFiles(file);
          await page.waitForFunction((count) => window.e2eWaiting === count, at + 1);
        }
        await between();
        await page.evaluate(() => { window.e2eHold = false; });
      };
      await chooseTwo(photo(picture({ size: [1500, 1000] }), 'first.jpg'), photo(picture({ size: [1500, 1001] }), 'second.jpg'));
      const second = await selected('second');
      await page.waitForTimeout(500);
      assert.deepEqual([await Promise.all(sent), await now()], [['second'], { asset: second, name: 'second', files: 0 }]);

      // Clear goes back to what was there before, also when two were chosen one after the other.
      await chooseTwo(photo(picture({ size: [1500, 1002] }), 'third.jpg'), photo(picture({ size: [1500, 1003] }), 'fourth.jpg'),
        () => page.locator(`${picker} [data-dlux-file-clear]`).click());
      await page.waitForTimeout(1500);
      assert.deepEqual([await Promise.all(sent), await now()], [['second'], { asset: second, name: 'second', files: 0 }]);

      // The answer to an upload that was under way does not take the place of a later choice either.
      let release;
      const held = new Promise((resolve) => { release = resolve; });
      await page.route('**/assets/upload/', async (route) => { await held; await route.continue(); }, { times: 1 });
      const asked = page.waitForRequest((request) => request.url().includes('assets/upload'));
      await upload.setInputFiles(photo(picture({ size: [200, 100] }), 'fifth.jpg'));
      await asked;
      await page.locator(`${picker} [data-dlux-file-library]`).click();
      await page.locator(`${picker} [data-asset-picker-option][data-asset-id="${second}"]`).click();
      release();
      await page.locator(`${picker} [data-asset-picker-option]`, { hasText: 'fifth' }).waitFor({ state: 'attached' });
      assert.deepEqual([await Promise.all(sent), await now()], [['second', 'fifth'], { asset: second, name: 'second', files: 0 }]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});

describe('the asset manager', { concurrency: 1 }, () => {
  let server;
  let browser;

  before(async () => {
    server = await startServer({ configured: true });
    browser = await chromium.launch();
  }, { timeout: 120000 });

  after(async () => {
    await browser?.close();
    await server?.stop();
  });

  const openManager = async (page) => {
    await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
      detail: { data: { url: '/sys/assets/', title: 'Assets' } },
    })));
    await page.waitForSelector('.modal.show [data-managed-image-upload-trigger]:visible');
  };
  const uploads = (page) => {
    const seen = [];
    page.on('response', async (response) => {
      if (response.request().method() !== 'POST' || !response.url().includes('/sys/assets/')) return;
      seen.push(response.json().then(({ assets = [] }) => assets.map(({ title }) => title)));
    });
    return seen;
  };

  test('Clear in the settings window goes back to what the card held before', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.click('.dlux-system-settings-tile[data-dlux-settings-step="branding"]');
      const picker = page.locator('#universalDynamicModal [data-asset-picker]:has([name="logo_asset"])');
      const [upload, clear] = [picker.locator('[name="logo_upload"]'), picker.locator('[data-dlux-file-clear]')];
      await upload.waitFor({ state: 'attached' });
      await page.waitForTimeout(400);
      const now = () => picker.evaluate((widget) => ({
        asset: widget.querySelector('[name="logo_asset"]').value,
        name: widget.dataset.initialName,
        files: widget.querySelector('[name="logo_upload"]').files.length,
        cleared: widget.querySelector('[data-asset-picker-clear-value]').checked,
        fits: widget.closest('form').checkValidity(),
      }));
      let sent = 0;
      page.on('request', (request) => { if (request.url().includes('assets/upload')) sent += 1; });
      await upload.setInputFiles(photo(picture({ size: [200, 100] }), 'first.jpg'));
      await page.waitForFunction(() => document.querySelector('#universalDynamicModal [name="logo_asset"]').value);
      const first = await now();
      assert.deepEqual([first.name, first.files, first.cleared, sent], ['first', 0, false, 1]);

      // While the next one is under way, and after one that is refused.
      const reached = page.waitForRequest((request) => request.url().includes('assets/upload'));
      await page.route('**/assets/upload/', async (route) => { await page.waitForTimeout(600); await route.continue(); }, { times: 1 });
      await upload.setInputFiles(photo(picture({ size: [201, 100] }), 'second.jpg'));
      await reached;
      await clear.click();
      assert.deepEqual(await now(), first);
      await page.waitForTimeout(1500);
      assert.deepEqual([await now(), sent], [first, 2]);
      await upload.setInputFiles(photo(Buffer.from('no picture'), 'third.jpg'));
      await page.waitForFunction(() => !document.querySelector('#universalDynamicModal form').checkValidity());
      await clear.click();
      await page.waitForTimeout(500);
      assert.deepEqual([await now(), sent], [first, 3]);

      // A card that was cleared is cleared again.
      await clear.click();
      const empty = await now();
      assert.deepEqual([empty.asset, empty.name, empty.cleared], ['', '', true]);
      await page.evaluate(slowDecoding);
      await upload.setInputFiles(photo(picture({ size: [1500, 1000] }), 'fourth.jpg'));
      await clear.click();
      await page.waitForTimeout(1200);
      assert.deepEqual([await now(), sent], [empty, 3]);
      assert.deepEqual(errors.filter((error) => !/400/.test(error)), []);
    } finally { await ctx.close(); }
  });

  test('settings are not saved with a logo over the limit that is still being shrunk', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await page.click('.dlux-system-settings-tile[data-dlux-settings-step="branding"]');
      const picker = page.locator('#universalDynamicModal [data-asset-picker]:has([name="logo_asset"])');
      const upload = picker.locator('[name="logo_upload"]');
      await upload.waitFor({ state: 'attached' });
      await page.waitForTimeout(400);
      assert.equal(await upload.getAttribute('data-max-file-bytes'), String(10 * 1024 * 1024));
      await page.evaluate(slowDecoding);
      const posts = [];
      page.on('request', (request) => {
        // The live preview posts the form too.
        if (request.method() === 'POST' && !request.url().includes('/preview/')) posts.push(new URL(request.url()).pathname);
      });
      // Bytes after the end of a JPEG belong to the file and draw nothing.
      const heavy = Buffer.concat([picture({ size: [4200, 1200] }), Buffer.alloc(10 * 1024 * 1024)]);
      await upload.setInputFiles(photo(heavy, 'heavy.jpg'));
      const state = () => picker.evaluate((widget) => [
        widget.querySelector('[name="logo_upload"]').validationMessage, widget.classList.contains('is-invalid')]);
      assert.deepEqual(await state(), ['The photo is being prepared. Try again in a moment.', false]);
      await page.locator('#universalDynamicModal .dlux-btn-submit').click();
      await page.waitForFunction(() => document.querySelector('#universalDynamicModal [name="logo_asset"]').value);
      assert.deepEqual([posts, await state(), await picker.getAttribute('data-initial-name')], [['/sys/assets/upload/'], ['', false], 'heavy']);
      const answer = page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('/sys/settings/step/'));
      await page.locator('#universalDynamicModal .dlux-btn-submit').click();
      await answer;
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('settings saved right after a photo was chosen store it once', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      const modal = page.locator('#universalDynamicModal');
      // The answer to the save takes longer than the shrinking.
      await page.route('**/sys/settings/step/**', async (route) => {
        if (route.request().method() === 'POST') await page.waitForTimeout(1500);
        await route.continue();
      });
      for (const wait of [0, 1200]) {
        const saved = [];
        page.on('request', (request) => { if (request.method() === 'POST') saved.push(new URL(request.url()).pathname); });
        await page.evaluate(slowDecoding);
        await page.click('.dlux-system-settings-tile[data-dlux-settings-step="branding"]');
        const upload = modal.locator('[name="logo_upload"]');
        await upload.waitFor({ state: 'attached' });
        await page.waitForTimeout(400);
        await upload.setInputFiles(photo(picture({ size: [4200, 1300 + wait] }), `saved${wait}.jpg`));
        await page.waitForTimeout(wait);
        const answer = page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('/sys/settings/step/'));
        await modal.locator('.dlux-btn-submit').click();
        await answer;
        await page.waitForTimeout(500);
        assert.equal(saved.filter((where) => where.includes('assets/upload')).length, wait ? 1 : 0);
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
        await openManager(page);
        const titles = await page.locator('.modal.show [data-managed-image-title]').allTextContents();
        assert.equal(titles.filter((title) => title.trim() === `saved${wait}`).length, 1, titles.join());
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      }
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('while photos are being shrunk the button is busy and nothing else can be chosen', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await openManager(page);
      await page.evaluate(slowDecoding);
      const seen = uploads(page);
      await page.setInputFiles('[data-managed-image-input]', [
        photo(picture({ size: [4000, 1000] }), 'first.jpg'), photo(picture({ size: [4000, 1100] }), 'second.jpg'),
      ]);
      const button = page.locator('.modal.show [data-managed-image-upload-trigger]:visible').first();
      assert.deepEqual([await button.getAttribute('aria-busy'), await button.isDisabled()], ['true', true]);
      assert.equal(await page.$eval('[data-managed-image-input]', (input) => input.inert), true);
      assert.equal(seen.length, 0);
      for (let tries = 0; !seen.length && tries < 60; tries += 1) await page.waitForTimeout(250);
      assert.deepEqual(await Promise.all(seen), [['first', 'second']]);
      await page.waitForFunction(() => !document.querySelector('[data-managed-image-input]')?.inert);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('photos are not lost when the window is closed or shows another tab meanwhile', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      for (const leave of ['tab', 'close']) {
        await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
        await openManager(page);
        await page.evaluate(slowDecoding);
        const seen = uploads(page);
        await page.setInputFiles('[data-managed-image-input]', photo(picture({ size: [4000, 1001 + leave.length] }), `${leave}.jpg`));
        if (leave === 'tab') await page.locator('.modal.show [data-dlux-modal-nav] a:not(.active):not([aria-current="page"])').first().click();
        else await page.locator('.modal.show .btn-close').first().click();
        for (let tries = 0; !seen.length && tries < 60; tries += 1) await page.waitForTimeout(250);
        assert.deepEqual(await Promise.all(seen), [[leave]]);
      }

      // Back on the list before the answer is there, it shows the photo.
      await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
      await openManager(page);
      await page.evaluate(slowDecoding);
      await page.setInputFiles('[data-managed-image-input]', photo(picture({ size: [4000, 1010] }), 'back.jpg'));
      await page.evaluate(() => document.addEventListener('dlux:managed-assets-uploaded', (event) => {
        window.told = event.detail.assets.map(({ title }) => title);
      }));
      const tabs = page.locator('.modal.show [data-dlux-modal-nav] a');
      await tabs.nth(1).click();
      await page.waitForFunction(() => !document.querySelector('.modal.show [data-managed-image-input]'));
      await tabs.first().click();
      await page.waitForFunction(() => [...document.querySelectorAll('.modal.show [data-managed-image-title]')].some((title) => title.textContent.trim() === 'back'));
      assert.deepEqual(await page.evaluate(() => window.told), ['back'], 'the pickers of the page hear of it too');

      // A refusal is said, also when the window is gone.
      const said = new Promise((resolve) => { page.once('dialog', async (dialog) => { await dialog.accept(); resolve(dialog.message()); }); });
      await page.setInputFiles('[data-managed-image-input]', [
        photo(picture({ size: [4000, 1011] }), 'good.jpg'), photo(Buffer.from('no picture'), 'bad.jpg')]);
      await page.locator('.modal.show .btn-close').first().click();
      assert.match(await said, /not a valid image/);
      errors.splice(0, errors.length, ...errors.filter((error) => !/400/.test(error)));
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });

  test('the photos of a batch are shrunk before they are sent and stored clean', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
        detail: { data: { url: '/sys/assets/', title: 'Assets' } },
      })));
      await page.waitForSelector('[data-managed-image-input]', { state: 'attached' });
      const large = picture({ size: [4600, 3000], orientation: 6 });
      const small = picture({ size: [200, 100], format: 'PNG' });
      const answer = page.waitForResponse((response) => response.request().method() === 'POST' && response.url().includes('/sys/assets/'));
      await page.setInputFiles('[data-managed-image-input]', [photo(large, 'one.jpg'), photo(small, 'two.png', 'image/png')]);
      const response = await answer;
      const sent = Number((await response.request().allHeaders())['content-length']);
      assert.ok(sent < (large.length + small.length) * 0.8, `${sent} of ${large.length + small.length}`);
      const { assets } = await response.json();
      const stored = await page.evaluate((list) => Promise.all(list.map(async ({ title, url }) => {
        const blob = await (await fetch(url)).blob();
        const drawn = await createImageBitmap(blob);
        const text = new TextDecoder('latin1').decode(await blob.arrayBuffer());
        return [title, drawn.width, drawn.height, text.includes('HIDDEN-PLACE')];
      })), assets);
      assert.deepEqual(stored, [['one', 2504, 3840, false], ['two', 200, 100, false]]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
});
