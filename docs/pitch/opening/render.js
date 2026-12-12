// node render.js stills 1,5,12.9,...   -> stills/t-<t>.png
// node render.js video <out.mp4> <captions 0|1> [audio.wav]
const puppeteer = require("puppeteer-core");
const ffmpeg = require("ffmpeg-static");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");

const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const FPS = 30, DUR = Number(process.env.DUR || 30);
const SCENE = process.env.SCENE || "scene.html";

(async () => {
  const [mode, a1, a2, a3] = process.argv.slice(2);
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ["--allow-file-access-from-files"] });
  const page = await browser.newPage();
  await page.setViewport({ width: 1920, height: 1080, deviceScaleFactor: 1 });
  await page.goto("file:///" + path.resolve(__dirname, SCENE).replace(/\\/g, "/"));
  await page.evaluate(() => window.ready);

  if (mode === "events") {
    const ev = await page.evaluate(() => ({ events: window.EVENTS, times: window.TIMES }));
    fs.writeFileSync(path.join(__dirname, "events.json"), JSON.stringify(ev));
  } else if (mode === "stills") {
    fs.mkdirSync(path.join(__dirname, "stills"), { recursive: true });
    for (const t of a1.split(",").map(Number)) {
      await page.evaluate(t => window.render(t), t);
      await page.screenshot({ path: path.join(__dirname, "stills", `t-${t}.png`) });
    }
  } else {
    const out = a1, captions = a2 === "1", audio = a3;
    await page.evaluate(v => window.setCaptions(v), captions);
    const args = ["-y", "-f", "image2pipe", "-framerate", String(FPS), "-i", "-"];
    if (audio) args.push("-i", audio);
    args.push("-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-r", String(FPS));
    if (audio) args.push("-c:a", "aac", "-b:a", "192k", "-shortest");
    args.push("-movflags", "+faststart", out);
    const ff = spawn(ffmpeg, args, { stdio: ["pipe", "ignore", "inherit"] });
    const N = FPS * DUR;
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
