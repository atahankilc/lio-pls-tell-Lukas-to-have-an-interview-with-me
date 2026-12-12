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
      const end = Date.now() / 1000; // frame timestamps are seconds since the epoch
      await client.send("Page.stopScreencast");
      await writing;
      if (list.length) list.push({ file: list.at(-1).file, ts: end }); // a still page sends no frames: hold the last one until the end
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
  // 3. One case as a flow chart, walked left to right in step with the voice (03.mp3, +0.5 s lead-in):
  //    found and quoted -> mailed and answered -> a person's draft review -> a decision -> where it stands now.
  //    The cards are picked by kind and order on the case's own chart, never by id.
  3: {
    seconds: 44,
    url: "/?case=22", // a price-above-contract case the agents worked without a founder hint (D-063)
    ready: ".cv-flow .cf-card",
    async before(page) {
      await page.waitForFunction(() => !document.querySelector(".opening"), { timeout: 30000 }); // the opening curtain is gone
      await page.evaluate(() => {
        // the first reviewed draft, the mail it belongs to, the reply after it, then the first decision after the reply
        window.__pick = (name) => {
          const cards = [...document.querySelectorAll(".cv-flow button.cf-card")];
          const has = (c, ...k) => k.every((x) => c.classList.contains(x));
          const r = cards.findIndex((c) => has(c, "review"));
          const inn = cards.slice(r).find((c) => has(c, "mail", "in"));
          const after = cards.slice(cards.indexOf(inn));
          const ask = after.find((c) => has(c, "ask"));
          return {
            alert: cards.find((c) => has(c, "alert")),
            out: cards.slice(0, r).reverse().find((c) => has(c, "mail", "out")),
            review: cards[r],
            in: inn,
            stop: after.find((c) => has(c, "stop")), // a mail the checker stopped after the reply (falls back to none)
            ask,
            decision: cards.slice(cards.indexOf(ask)).find((c) => has(c, "decision")),
          }[name];
        };
        // glide the chart so the named cards sit in the middle of its visible part (right of the lane names); [] = the newest end
        window.__glide = (names, top, ms) => {
          const sc = document.querySelector(".cv-flow .cf-chart");
          const lanes = document.querySelector(".cv-flow .cf-name")?.getBoundingClientRect().width ?? 0;
          const box = sc.getBoundingClientRect();
          const els = names.map((n) => window.__pick(n));
          const maxL = sc.scrollWidth - sc.clientWidth;
          const maxT = sc.scrollHeight - sc.clientHeight;
          let toL = maxL;
          if (els.length) {
            const mid = (Math.min(...els.map((e) => e.getBoundingClientRect().left)) + Math.max(...els.map((e) => e.getBoundingClientRect().right))) / 2;
            toL = Math.max(0, Math.min(maxL, sc.scrollLeft + mid - box.left - (lanes + (sc.clientWidth - lanes) / 2)));
          }
          const toT = top === "bottom" ? maxT : top;
          const l0 = sc.scrollLeft, t0 = sc.scrollTop, s0 = performance.now();
          const ease = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
          return new Promise((done) => {
            const step = (now) => {
              const k = ease(Math.min(1, (now - s0) / ms));
              sc.scrollLeft = l0 + (toL - l0) * k;
              sc.scrollTop = t0 + (toT - t0) * k;
              if (k < 1) requestAnimationFrame(step);
              else done();
            };
            requestAnimationFrame(step);
          });
        };
        const sc = document.querySelector(".cv-flow .cf-chart");
        sc.scrollLeft = 0; // begin at the start of the case, without a long rewind on film
        sc.scrollTop = 0;
      });
      await sleep(800);
    },
    async start() {},
    async during(page) {
      const t0 = Date.now();
      const at = (s) => sleep(Math.max(0, s * 1000 - (Date.now() - t0))); // seconds of film (voice + 0.5 s)
      const glide = (names, top, ms) => page.evaluate((n, t, m) => window.__glide(n, t, m), names, top, ms);
      const open = (name) => page.evaluate((n) => window.__pick(n).click(), name);
      await at(1.2);
      await open("alert"); // "Zoom into one case": the finding and its quoted source in the Picked step
      await at(3.2);
      await glide(["out"], "bottom", 3800); // "...writes to the supplier from Atem's own inbox"
      await open("out"); // the mail as it was sent
      await at(9.2);
      await glide(["review", "in"], "bottom", 1400); // "...and chases until it has an answer"
      await open("in"); // the supplier's reply; "Suppliers answered 84 percent..."
      await at(15.1);
      await open("review"); // "nothing binding leaves without a person": the draft and the person's review
      await glide(["review"], "bottom", 1200);
      await at(18);
      await glide(["review", "in"], "bottom", 9500); // a slow drift forward while the voice explains the review
      await at(28);
      if (await page.evaluate(() => !!window.__pick("stop"))) {
        await glide(["stop"], "bottom", 1500); // "...and the mail checker checks for it"
        await open("stop");
      }
      await at(31.4);
      await glide(["ask", "decision"], "bottom", 1600); // "Decisions come as one question with a recommendation"
      await open("ask"); // the question, the options, the recommended one
      await at(35.4);
      await glide([], "bottom", 2200); // where the case stands now
      await tab(page, "The case"); // "...stop asking me": the button "Stop asking me on this case"
      await sleep(600);
      await page.evaluate(() => [...document.querySelectorAll(".cv-side button")].find((b) => b.textContent.trim().startsWith("Stop asking me"))?.scrollIntoView({ block: "center", behavior: "smooth" }));
      await at(39.6);
      await glide([], 0, 3800); // "...ask any agent what it is doing": up to every lane of the case
    },
  },
  // 4. Learning, one thing at a time on the voice's sentences (04.mp3, +0.5 s).
  4: {
    seconds: 54.5,
    voice: "04.mp3",
    async before(page) {
      await foldCards(page);
    },
    async start() {}, // 0-5 "While you watch, the agents keep working": the live world
    async during(page) {
      await sleep(5000);
      await tab(page, "Learned from you"); // 5-13 "They learn the customer": rules from people's edits and replies
      await sleep(4000);
      await scrollIn(page, ".hud-card .hud-body, .hud .hud-body", 350);
      await sleep(4000);
      await tab(page, "Learned from you"); // fold
      await agent(page, "owner-acme-sup-0011"); // 13-27 "They learn the suppliers": a case owner's knowledge
      await sleep(1500);
      await toHeading(page, "What it knows");
      await sleep(12500);
      await agent(page, null);
      await tab(page, "Jury"); // 27.5-39 "how to run our own company. Judges check every mail..."
      await sleep(11000);
      await tab(page, "Jury"); // fold
      await agent(page, "overseer"); // 39-55 "All of it lands in Langfuse ... the overseer reads it to manage the team"
      await sleep(5500);
      await toHeading(page, "How it got here");
      await sleep(5000);
      await toHeading(page, "Changes tried");
    },
  },
  // 6. What changed at Acme (06.mp3, +0.5 s): 0-10.9 the quote card (added in post), 10.9-18.1 the scorecard,
  // 18.1-end the vault (zoomed in post).
  6: {
    seconds: 27.5,
    voice: "06.mp3",
    async before(page) {
      await foldCards(page);
    },
    async start() {},
    async during(page) {
      await sleep(10900);
      await tab(page, "Now");
      await sleep(600);
      await page.evaluate(() => {
        const b = document.querySelector(".hud-left .hud-body");
        b?.scrollTo({ top: b.scrollHeight, behavior: "smooth" });
      });
      await sleep(6600);
      await tab(page, "Now"); // fold: the vault is in view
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
  // Current Chrome returns a Promise from scrollIntoView; an effect that returns it (CasesView's Picked step)
  // crashes React on the next pick ("destroy is not a function") and blanks the page. Keep the old void return.
  await page.evaluateOnNewDocument(() => {
    const s = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (...a) {
      s.apply(this, a);
    };
  });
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
