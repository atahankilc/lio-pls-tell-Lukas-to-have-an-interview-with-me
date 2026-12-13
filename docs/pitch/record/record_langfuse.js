// Langfuse challenge film (copy of record.js with its own part). Records one part from the running app (web on :5173, API on :8000).
//   node record.js 1            -> out/part1.mp4 (screen only) and out/part1_voice.mp4 (with ../voice/out/01.mp3)
// Each part is a list of steps on the real app; nothing is staged.
const puppeteer = require("puppeteer");
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const URL = process.env.APP_URL || "http://localhost:5173";
const W = 1920, H = 1080; // layout size (CSS pixels)
const DPR = Number(process.env.DPR || 2); // rendered at 2x (3840x2160), so text and lines stay sharp
const OUT_H = Number(process.env.OUT_H || 1440); // written at 2560x1440 unless OUT_H says otherwise
const OUT = path.join(__dirname, "..", "langfuse", "out");
const VOICE = path.join(__dirname, "..", "langfuse", "out");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Click a button by its visible text or its title. */
async function click(page, text) {
  const ok = await page.evaluate((t) => {
    const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim() === t || x.title === t || x.getAttribute("aria-label") === t);
    if (!b || b.disabled) return false;
    b.click();
    return true;
  }, text);
  if (!ok) throw new Error(`no enabled button "${text}"`);
}

/** Screencast frames as JPEG files with Chrome's own timestamps; stop() returns them in order. */
async function startRecording(page, dir) {
  const client = await page.createCDPSession();
  const list = [];
  let writing = Promise.resolve();
  client.on("Page.screencastFrame", (e) => {
    void client.send("Page.screencastFrameAck", { sessionId: e.sessionId }).catch(() => {});
    const file = path.join(dir, `${String(list.length).padStart(6, "0")}.jpg`);
    list.push({ file, ts: e.metadata.timestamp });
    writing = writing.then(() => fs.promises.writeFile(file, Buffer.from(e.data, "base64")));
  });
  await client.send("Page.startScreencast", { format: "jpeg", quality: 95, maxWidth: W * DPR, maxHeight: H * DPR });
  return {
    async stop() {
      await client.send("Page.stopScreencast");
      await writing;
      return list;
    },
  };
}

/** Wait until the opening curtain is gone and the timeline has history. */
async function ready(page) {
  await page.waitForFunction(() => {
    const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim() === "From the start");
    return b && !b.disabled && !document.querySelector(".opening");
  }, { timeout: 90000 });
  await sleep(2500);
}

/** Seek the replay to the first event at or after an ISO time, and play (dev build's window.__director). */
async function seekTo(page, iso) {
  const i = await page.evaluate((t) => {
    const d = window.__director;
    const at = Date.parse(t);
    const i = d.getHistory().events.findIndex((e) => Date.parse(e.ts) >= at);
    d.seekIndex(i, true);
    return i;
  }, iso);
  if (i < 0) throw new Error(`no event after ${iso}`);
}

/** Click the first element matching a CSS selector, scrolling it into view first. */
async function clickSel(page, sel) {
  const ok = await page.evaluate((q) => {
    const el = document.querySelector(q);
    if (!el) return false;
    el.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
    setTimeout(() => el.click(), 400);
    return true;
  }, sel);
  if (!ok) throw new Error(`nothing matches ${sel}`);
  await sleep(450);
}

/** Click the first button whose text starts with a prefix (tabs carry counts). */
async function tab(page, prefix) {
  await page.evaluate((t) => {
    const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim().startsWith(t));
    if (b) b.click();
  }, prefix);
  await sleep(400);
}

/** Scroll the first element matching a selector by dy pixels, smoothly. */
async function scrollIn(page, sel, dy) {
  await page.evaluate((q, d) => document.querySelector(q)?.scrollBy({ top: d, behavior: "smooth" }), sel, dy);
}

/** Open an agent's inspector by id (dev build's window.__open), or close it with null. */
async function agent(page, id) {
  if (id) await page.evaluate((a) => window.__open({ kind: "agent", id: a }), id);
  else await page.keyboard.press("Escape");
  await sleep(500);
}

/** Scroll the inspector smoothly until a section heading is at the top. */
async function toHeading(page, text) {
  await page.evaluate((t) => {
    const h = [...document.querySelectorAll(".inspector h3")].find((x) => x.textContent.trim().startsWith(t));
    h?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, text);
}

/** Open or fold a HUD card tab: clicking the open tab folds it. */
async function openTab(page, prefix) {
  await page.evaluate((t) => {
    const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim().startsWith(t));
    if (b && b.getAttribute("aria-selected") !== "true" && !b.classList.contains("on")) b.click();
    else if (b && b.closest("[aria-expanded='false'], .folded")) b.click();
  }, prefix);
  await sleep(400);
}

/** Fold the top-left and top-right HUD cards (clicking the open tab folds its card). */
async function foldCards(page) {
  await page.evaluate(() => {
    for (const t of ["Now", "For you"]) {
      const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim().startsWith(t));
      if (b) b.click();
    }
  });
  await sleep(600);
}

const PARTS = {
  // Langfuse challenge film, on ../langfuse/out/lf.mp3 (59.5 s)
  lf: {
    seconds: 60.5,
    voice: "lf.mp3",
    async before(page) { await foldCards(page); },
    async start() {},
    async during(page) {
      await sleep(5500);                                   // 0-6 intro: the live company
      await agent(page, "owner-acme-sup-0011");            // 6-19 one trace per turn: turns, cost, tokens
      await sleep(800);
      await toHeading(page, "Turns");
      await sleep(6000);
      await toHeading(page, "Performance");
      await sleep(5500);
      await agent(page, null);
      await tab(page, "Jury");                             // 19-42 code checks and calibrated judges
      await sleep(10000);
      await scrollIn(page, ".hud-card .hud-body, .hud .hud-body", 400);
      await sleep(11500);
      await tab(page, "Jury");
      await agent(page, "overseer");                       // 42-56 the overseer closes the loop
      await sleep(3000);
      await toHeading(page, "How it got here");
      await sleep(5000);
      await toHeading(page, "Changes tried");
      await sleep(5500);
      await agent(page, null);                             // 56-60 back to the world
    },
  },
};

(async () => {
  const n = process.argv[2];
  const part = PARTS[n];
  if (!part) throw new Error(`unknown part ${n}; known: ${Object.keys(PARTS).join(", ")}`);
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: process.env.HEADFUL ? false : true,
    defaultViewport: { width: W, height: H, deviceScaleFactor: DPR },
    args: [`--window-size=${W},${H}`, "--enable-gpu", "--use-angle=metal", "--ignore-gpu-blocklist", "--hide-scrollbars"],
  });
  const page = await browser.newPage();
  await page.goto(URL + (part.url || ""), { waitUntil: "networkidle2" });
  if (part.ready) {
    await page.waitForSelector(part.ready, { timeout: 90000 });
    await sleep(2500);
  } else await ready(page);
  if (part.before) await part.before(page);
  const frames = path.join(OUT, `part${n}_frames`);
  fs.rmSync(frames, { recursive: true, force: true });
  fs.mkdirSync(frames);
  const rec = await startRecording(page, frames);
  await part.start(page);
  const t0 = Date.now();
  if (part.during) await part.during(page);
  await sleep(Math.max(0, part.seconds * 1000 - (Date.now() - t0)));
  const list = await rec.stop();
  await browser.close();

  // every frame lasts until the next one came: the film keeps the real timing, however unevenly frames arrived
  const mp4 = path.join(OUT, `part${n}.mp4`);
  const concat = path.join(frames, "list.txt");
  fs.writeFileSync(concat, list.map((f, i) => `file '${f.file}'\nduration ${((list[i + 1]?.ts ?? f.ts + 1 / 30) - f.ts).toFixed(4)}`).join("\n") + `\nfile '${list.at(-1).file}'\n`);
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat, "-vf", `fps=30,scale=-2:${OUT_H}:flags=lanczos`, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", "-preset", "slow", mp4]);
  fs.rmSync(frames, { recursive: true, force: true });
  if (part.voice && fs.existsSync(path.join(VOICE, part.voice))) {
    execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", mp4, "-i", path.join(VOICE, part.voice), "-c:v", "copy", "-c:a", "aac", "-af", "adelay=500|500", path.join(OUT, `part${n}_voice.mp4`)]);
  }
  console.log(`out/part${n}.mp4`);
})().catch((e) => {
  console.error(e.message);
  process.exit(1);
});
