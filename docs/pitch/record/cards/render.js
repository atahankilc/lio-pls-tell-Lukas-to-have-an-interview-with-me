// Renders a card (HTML in this folder) to a transparent PNG at 2560x1440: node render.js five
const puppeteer = require("../node_modules/puppeteer");
const path = require("path");
(async () => {
  const name = process.argv[2];
  const b = await puppeteer.launch({ executablePath: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", defaultViewport: { width: 1920, height: 1080, deviceScaleFactor: 4 / 3 } });
  const p = await b.newPage();
  await p.goto("file://" + path.join(__dirname, `${name}.html`), { waitUntil: "load" });
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: path.join(__dirname, "..", "out", `card_${name}.png`), omitBackground: true });
  await b.close();
})();
