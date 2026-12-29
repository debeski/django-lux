// Deleting a record, scope or group asks one question, in the language of the page, that names it.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const QUESTION = { en: 'Are you sure you want to delete “Contract 7”?', ar: 'هل أنت متأكد من حذف «Contract 7»؟' };
const PLAIN = { en: 'Are you sure you want to delete this record?', ar: 'هل أنت متأكد من حذف هذا السجل؟' };

let server;
let browser;
before(async () => { server = await startServer(); browser = await chromium.launch(); });
after(async () => { await browser?.close(); await server?.stop(); });

for (const language of ['en', 'ar']) {
  test(`the questions before a delete (${language})`, async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    try {
      await page.evaluate(async (value) => {
        await fetch('/sys/api/preferences/update/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name=csrf-token]').content },
          body: JSON.stringify({ language: value }),
        });
      }, language);
      await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
      const asked = [];
      page.on('dialog', async (dialog) => { asked.push(dialog.message()); await dialog.dismiss(); });
      const remove = (selector, event, data) => page.evaluate(([where, name, detail]) => {
        document.querySelector(where).dispatchEvent(new CustomEvent(name, { bubbles: true, cancelable: true, detail: { data: detail } }));
      }, [selector, event, data]);
      const record = { app: 'shop', model: 'contract', id: 7, name: 'Contract 7', url: '/nowhere/' };
      await remove('#mainContent', 'dlux:record:delete', record);
      await remove('#mainContent', 'dlux:record:delete', { ...record, name: '' });
      await remove('#scopeModalBody', 'dlux:scope:delete', record);
      await remove('#groupModalBody', 'dlux:group:delete', record);
      assert.deepEqual(asked, [QUESTION[language], PLAIN[language], QUESTION[language], QUESTION[language]]);
      assert.deepEqual(errors, []);
    } finally { await ctx.close(); }
  });
}

test("a row's own delete address: posted once agreed, then the page follows, or the refusal is told", async () => {
  const { ctx, page, errors } = await loggedInPage(browser);
  try {
    await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
    const said = [];
    let agree = true;
    page.on('dialog', (dialog) => { said.push([dialog.type(), dialog.message()]); return agree ? dialog.accept() : dialog.dismiss(); });
    const posts = [];
    const answers = {
      done: { contentType: 'application/json', body: '{"success": true}' },
      moved: { status: 302, headers: { Location: '/sys/users/' } },
      refused: { contentType: 'application/json', body: '{"success": false, "error": "An issued letter stays.", "related": {"Files": ["a.pdf"]}}' },
      forbidden: { status: 403, contentType: 'text/html', body: '<p>403</p>' },
    };
    await page.route('**/letters/*/delete/', (route) => {
      const request = route.request();
      posts.push([request.method(), !!request.headers()['x-csrftoken']]);
      return route.fulfill(answers[new URL(request.url()).pathname.split('/')[2]]);
    });
    const remove = async (kind) => {
      said.length = 0;
      posts.length = 0;
      await page.evaluate(() => { window.DluxInplace = { refresh: () => { window.e2eShownAgain = (window.e2eShownAgain || 0) + 1; } }; window.e2eShownAgain = 0; });
      await page.evaluate((name) => document.querySelector('#mainContent').dispatchEvent(new CustomEvent('dlux:record:delete', {
        bubbles: true, cancelable: true, detail: { data: { model: 'letter', id: 7, name: 'Contract 7', delete_url: `/letters/${name}/delete/` } } })), kind);
      await page.waitForTimeout(400);
      return { said: said.slice(1).map(([, text]) => text), posts: posts.slice(), again: await page.evaluate(() => window.e2eShownAgain) };
    };
    const posted = [['POST', true]];
    assert.deepEqual(await remove('done'), { said: [], posts: posted, again: 1 });
    assert.deepEqual(await remove('moved'), { said: [], posts: posted, again: 1 });
    assert.deepEqual(await remove('refused'), { said: ['An issued letter stays.\n\nFiles: a.pdf'], posts: posted, again: 0 });
    assert.deepEqual(await remove('forbidden'), { said: ['لا يمكن حذف هذا العنصر.'], posts: posted, again: 0 });
    agree = false;
    assert.deepEqual(await remove('done'), { said: [], posts: [], again: 0 });
    assert.deepEqual(errors.filter((text) => !text.includes('403')), []);
  } finally { await ctx.close(); }
});
