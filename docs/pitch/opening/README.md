# Pitch video: the 30-second opening

The opening of the Atem pitch film (section 1 of `../pitch-script.md`), written as code and drawn on a canvas
frame by frame, with a generated soundtrack. An office full of people passes a problem from desk to desk, out loud
("Hm. Not mine.", "Isn't that logistics?", "Give it to the lead."), until it lands on the team lead; then every
problem goes straight to her, faster and faster, until she slumps. Everything freezes, she takes a breath, and we go into her laptop: the screen opens into Atem's world (the product's isometric UI), where
the same problems fly to the agents as cases.

| File | What it does |
|---|---|
| `scene.html` | The animation. `render(t)` draws the frame at time `t` (0–30 s). Open `scene.html?t=12` to see one frame. |
| `audio.py` | The soundtrack (numpy): office murmur, the spoken lines, paper thrown onto her desk, her sighs, the freeze, the breath, the pad. Writes `mix_bed.wav` (office lines, no narrator) and `mix_vo.wav` (with the narrator). |
| `voice.ps1` | Scratch voices with the Windows voices, only to time the cut: the narrator (`vo/breath.wav`, `vo/atem.wav`) and every office line in `events.json` (`vo/say_*.wav`). |
| `render.js` | Drives headless Chrome through every frame and pipes them to ffmpeg. `node render.js events` writes `events.json`, the scene's sound cues. |

Timing lives only in `scene.html`: `audio.py` reads the cues and `T_*` times from `events.json`.

## Run (Windows)

```
cd docs/pitch/opening
npm install
node render.js events
powershell -File voice.ps1
python audio.py
mkdir out
npm run stills        # a few frames in stills/
npm run video         # two MP4s in out/
```

Needs Node, Python with numpy, and Chrome at `C:/Program Files/Google/Chrome/Application/chrome.exe`
(change `CHROME` in `render.js` elsewhere). Outputs, voice files and `node_modules` are gitignored.

## Content rules

Every alert, number, remark and supplier tag in the scene is a generic example, not data from the customer portal.
Keep it that way: this repository is public.
