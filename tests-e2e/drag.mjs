// Dragging with the browser's own input, for the tests of lists that are put in order.

const frames = (page) => page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));

/** A point of an element; x and y go from 0 to 1. */
export async function centre(locator, y = 0.5, x = 0.5) {
  const box = await locator.boundingBox();
  return { x: box.x + box.width * x, y: box.y + box.height * y };
}

/** Take `from` with the mouse and hold it over a point of `to`. */
export async function hold(page, from, to, [x, y]) {
  const start = await centre(from);
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  const end = await centre(to, y, x);
  await page.mouse.move(end.x, end.y, { steps: 6 });
  await frames(page);
}

export async function drag(page, from, to, at) {
  await hold(page, from, to, at);
  await page.mouse.up();
}

/** One finger, through the browser's own input: it scrolls the page unless the page says no. */
export async function finger(on) {
  const cdp = await on.context().newCDPSession(on);
  const send = (type, points) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points });
  return {
    async slide(from, to, { rest = 0, lift = true, stay = 0 } = {}) {
      await send('touchStart', [from]);
      if (rest) await on.waitForTimeout(rest);
      for (let step = 1; step <= 8; step += 1) {
        await send('touchMove', [{ x: from.x + ((to.x - from.x) * step) / 8, y: from.y + ((to.y - from.y) * step) / 8 }]);
        await on.waitForTimeout(20);
      }
      if (stay) await on.waitForTimeout(stay);
      if (lift) await send('touchEnd', []);
    },
    lift: () => send('touchEnd', []),
    cancel: () => send('touchCancel', []),
  };
}

/** What the live regions of the page say, once one of them says `text`. */
export const said = (page, text) => page.waitForFunction((wanted) => Array.from(document.querySelectorAll('.dlux-sortable-live'))
  .some((region) => region.textContent === wanted), text, { timeout: 3000 });

/** Nothing of a drag is left on the page. */
export const nothingLeft = (page) => page.evaluate(() => ({
  classes: document.querySelectorAll('.dlux-sortable-active, .dlux-sortable-dragging, .dlux-sortable-target').length,
  drawn: Array.from(document.querySelectorAll('.dlux-sortable-line, .dlux-sortable-chip')).filter((part) => !part.hidden).length,
}));
export const CLEAN = { classes: 0, drawn: 0 };

/** Save preferences of the signed-in person, as the pages do. */
export const prefer = (page, preferences) => page.evaluate(async (values) => (await fetch('/sys/api/preferences/update/', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
  body: JSON.stringify(values),
})).status, preferences);

/** A phone of the same person: a touch screen, 390 by 780. */
export const phoneOf = async (browser, ctx) => browser.newContext({
  viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState(),
});
