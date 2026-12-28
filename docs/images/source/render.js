// READMEの図を書き出す：node docs/images/source/render.js（Playwright が要る）
const { chromium } = require('playwright'), path = require('path');
(async () => {
  const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: 1000, height: 1200 }, deviceScaleFactor: 1.6 });
  page.on('pageerror', e => { throw e });
  await page.goto('file://' + path.join(__dirname, 'index.html'));
  await page.evaluate(() => document.fonts.ready);
  for (const id of ['hero', 'why', 'flow', 'scope', 'setup', 'ask', 'when', 'split', 'data', 'parts'])
    await page.locator('#' + id).screenshot({ path: path.join(__dirname, '..', id + '.png'), omitBackground: true });
  await browser.close();
})();
