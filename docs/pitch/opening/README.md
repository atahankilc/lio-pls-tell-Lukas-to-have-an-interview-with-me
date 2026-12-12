# Pitch video: the 30-second opening

The opening of the Atem pitch film (section 1 of `../pitch-script.md`), written as code: an isometric scene in
the style of the product's world UI, drawn on a canvas frame by frame, with a generated soundtrack.

| File | What it does |
|---|---|
| `scene.html` | The animation. `render(t)` draws the frame at time `t` (0–30 s). Open `scene.html?t=12` to see one frame. |
| `audio.py` | The soundtrack (numpy): clock, card pops, keyboards, the freeze, the breath, the pad. Writes `mix_bed.wav` (no voice) and `mix_vo.wav` (with the scratch voice). |
| `voice.ps1` | Scratch voice-over with the Windows voice, only to time the cut. Writes `vo/breath.wav` and `vo/atem.wav`. |
| `render.js` | Drives headless Chrome through every frame and pipes them to ffmpeg. |

Timing is shared by hand between `scene.html` and `audio.py` (the `T_*` constants at the top of both).

## Run (Windows)

```
cd docs/pitch/opening
npm install
powershell -File voice.ps1
python audio.py
mkdir out
npm run stills        # a few frames in stills/
npm run video         # two MP4s in out/
```

Needs Node, Python with numpy, and Chrome at `C:/Program Files/Google/Chrome/Application/chrome.exe`
(change `CHROME` in `render.js` elsewhere). Outputs, voice files and `node_modules` are gitignored.

## Content rules

Every alert, number and supplier tag in the scene is a generic example, not data from the customer portal.
Keep it that way: this repository is public.
