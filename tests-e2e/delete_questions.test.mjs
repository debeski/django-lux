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
