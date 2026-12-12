// Renders story.html (the personal opening and close) with headless Chrome and ffmpeg.
//   node render_story.js events <open|close>                -> story_<part>.events.json (sound cues, voice lines)
//   node render_story.js stills <open|close> 1,5,12.9       -> stills/<part>-t-<t>.png
//   node render_story.js video  <open|close> <out.mp4> [audio.wav]
const puppeteer = require("puppeteer-core");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");

const CHROME = process.env.CHROME || (process.platform === "darwin"
  ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  : "C:/Program Files/Google/Chrome/Application/chrome.exe");
const FFMPEG = process.env.FFMPEG || "ffmpeg";
const FPS = 30;

(async () => {
  const [mode, part, a1, a2] = process.argv.slice(2);
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ["--allow-file-access-from-files"] });
  const page = await browser.newPage();
  page.on("pageerror", e => console.error("page error:", e.message));
  await page.setViewport({ width: 1920, height: 1080, deviceScaleFactor: 1 });
  await page.goto("file://" + path.resolve(__dirname, "story.html") + `?part=${part}`);
  await page.evaluate(() => window.ready);
  if (mode === "events") {
    const ev = await page.evaluate(() => ({ events: window.EVENTS, times: window.TIMES }));
    fs.writeFileSync(path.join(__dirname, `story_${part}.events.json`), JSON.stringify(ev, null, 1));
  } else if (mode === "stills") {
    fs.mkdirSync(path.join(__dirname, "stills"), { recursive: true });
    for (const t of a1.split(",").map(Number)) {
      await page.evaluate(t => window.render(t), t);
      await page.screenshot({ path: path.join(__dirname, "stills", `${part}-t-${t}.png`) });
    }
  } else {
    const out = a1, audio = a2;
    const dur = await page.evaluate(() => window.DUR);
    const args = ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-i", "-"];
    if (audio) args.push("-i", audio);
    args.push("-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-r", String(FPS));
    if (audio) args.push("-c:a", "aac", "-b:a", "192k", "-shortest");
    args.push("-movflags", "+faststart", out);
    const ff = spawn(FFMPEG, args, { stdio: ["pipe", "ignore", "inherit"] });
    const N = Math.round(FPS * dur);
    for (let i = 0; i < N; i++) {
      await page.evaluate(t => window.render(t), i / FPS);
      const buf = await page.screenshot({ type: "jpeg", quality: 95 });
      if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once("drain", r));
      if (i % 150 === 0) console.log(`frame ${i}/${N}`);
    }
    ff.stdin.end();
    await new Promise(r => ff.on("close", r));
  }
  await browser.close();
})();
