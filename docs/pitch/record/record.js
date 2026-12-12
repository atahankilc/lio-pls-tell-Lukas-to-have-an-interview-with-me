// Records one part of the pitch film from the running app (web on :5173, API on :8000).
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
const OUT = path.join(__dirname, "out");
const VOICE = path.join(__dirname, "..", "voice", "out");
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
    return b && !b.disabled;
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
  // 1. Day zero: the company replayed from its first event, at 4x.
  1: {
    seconds: 20,
    voice: "01.mp3",
    async before(page) {
      await foldCards(page); // the cards show today's live figures, not the replayed moment
      await click(page, "4x");
    },
    async start(page) {
      await click(page, "From the start");
    },
  },
  // 2. Time-lapse: the first day in four cuts, each starting at a real moment of the event log (UTC).
  2: {
    seconds: 35.5, // the voice ends at 34.9 s
    voice: "02.mp3",
    async before(page) {
      await foldCards(page);
      await click(page, "4x");
      await click(page, "From the start");
      await sleep(20000); // part 1 covers these seconds
      await page.click(".tl-play"); // pause
    },
    async start(page) {
      await click(page, "60x");
      await page.click(".tl-play"); // play: files read, suppliers appear, first cases and mail
    },
    async during(page) {
      // cut on the voice's sentences (ffmpeg silencedetect on 02.mp3, +0.5 s lead-in)
      await sleep(17500); // "...every problem becomes a case with an owner"
      await seekTo(page, "2026-12-12T07:19:40Z"); // a portal sync brings new files
      await sleep(5500);
      await click(page, "4x");
      await seekTo(page, "2026-12-12T12:32:58Z"); // "Nobody designed this org chart": Vera arrives, then hires four case owners (12:33:02-12:33:27, ~7 s at 4x)
      await sleep(8000);
      await click(page, "60x");
      await seekTo(page, "2026-12-12T19:44:40Z"); // "By the evening..."
    },
  },
  // 3a. One case as a flow chart: found, quoted, mailed, answered, reviewed by a person (voice 03.mp3, 0-17.5 s).
  "3a": {
    seconds: 17.5,
    voice: "03.mp3",
    url: "/?case=22", // a price-above-contract case the agents worked without a founder hint (D-063)
    ready: ".cv-flow .cf-card",
    async start(page) {
      await clickSel(page, ".cv-flow-tools button"); // ← Start
    },
    async during(page) {
      await sleep(1500);
      await clickSel(page, ".cf-card.alert"); // Problem found: the Picked step shows the quoted source
      await sleep(4500);
      await clickSel(page, ".cf-name.lane-supplier"); // only what involves the supplier: our mail, their reply
      await sleep(4500);
      await clickSel(page, ".cf-name.lane-supplier"); // all lanes again
      await clickSel(page, ".cf-card.review"); // "nothing binding leaves without a person": a person's draft review
    },
  },
  // 3b. Human in the loop, shown on the case and the right card (voice 03.mp3 from 17.5 s).
  "3b": {
    seconds: 26,
    url: "/?case=22",
    ready: ".cv-flow .cf-card",
    async start(page) {
      await clickSel(page, ".cf-card.review"); // a draft a person reviewed, with the case beside it
    },
    async during(page) {
      await sleep(6500);
      await clickSel(page, ".cf-card.decision"); // one question, a recommendation
      await sleep(5500);
      await tab(page, "Map");
      await sleep(800);
      await tab(page, "Learned from you"); // the rules taken from people's edits and replies
      await sleep(6000);
      await tab(page, "For you");
      await sleep(400);
      await clickSel(page, ".fy-rules-head").catch(() => {}); // what the team may do alone, and "stop asking me" scopes
    },
  },
  // 4. Learning: the rules, the jury, an agent's record (voice 04.mp3).
  4: {
    seconds: 55,
    async start(page) {
      await tab(page, "For you");
      await tab(page, "Learned from you");
    },
    async during(page) {
      await sleep(6000);
      await scrollIn(page, ".hud-card.right .hud-body, .hud-right .hud-body", 400);
      await sleep(8000);
      await tab(page, "Jury"); // judges, gauges, trusted vs in training
      await sleep(14000);
      await page.evaluate(() => [...document.querySelectorAll(".news-item button")].find((b) => /Vera|overseer/i.test(b.textContent))?.click() || document.querySelector(".news-item button")?.click());
      await sleep(8000);
      await scrollIn(page, ".inspector", 700);
      await sleep(8000);
      await scrollIn(page, ".inspector", 700);
    },
  },
  // 6. What changed at Acme: the funnel, the scorecard, the vault (voice 06.mp3).
  6: {
    seconds: 27.5,
    async start(page) {
      await tab(page, "Now");
    },
    async during(page) {
      await sleep(9000);
      await scrollIn(page, ".hud-card, .hud-body", 500);
      await sleep(9000);
      await scrollIn(page, ".hud-card, .hud-body", 500);
    },
  },
  // Background for the text overlays of sections 5, 7 and 8: the live world, cards folded.
  bg: {
    seconds: 80,
    async before(page) {
      await foldCards(page);
    },
    async start() {},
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
