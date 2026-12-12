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

# The personal version: `story.html` (opening and close)

A paper-cutout film of the two of us: our heads, cut from photos, on drawn bodies in a drawn office.
`story.html?part=open` (28 s): Melike asks a happy question, the check turns up a task nobody owns, a follow-up
nobody sent, a penalty clause nobody read, a renewal in four days, then a rush of problems; freeze on our faces at
their lowest, "Okay. Let's take a breath." `story.html?part=close` (15.8 s): the same question the next morning, confetti,
the cards turn green, "We're good.", the name. The beats are in `../pitch-script.md`, sections 0 and 9.

| File | What it does |
|---|---|
| `tools/seg.swift` | Apple Vision (macOS): person mask and face boxes of one photo. |
| `tools/heads.py` | Cuts each head from its photo as a sticker (white rim) into `heads/`, with `heads.json` (face centre, size). |
| `story.html` | The film. `render(t)`; open `story.html?part=open&t=12` for one frame. |
| `render_story.js` | `events <part>`, `stills <part> 1,5,9`, `video <part> <out.mp4> [audio.wav]` (headless Chrome + ffmpeg). |
| `story_voice.py` | The spoken lines with ElevenLabs (a voice for each of us, Sarah narrates) into `vo_story/`. |
| `story_audio.py` | The soundtrack (plucks, birds, ticking, pops, the phone, the freeze, the breath) under the voices. |

Our photos, the heads and the voices are gitignored: this repository is public.

```
# heads (photos in ../IMG_*.HEIC): sips -> upright PNG, then
swiftc -O tools/seg.swift -o /tmp/seg && /tmp/seg <photo.png> <name>.png <name>.json   # per photo
python tools/heads.py <seg_dir> <upright_png_dir> heads
npm install
node render_story.js events open && python story_voice.py open && python story_audio.py open
node render_story.js video open out/story-open.mp4 story_open.wav      # same with "close"
```

To use our own voices, record a line and save it as `vo_story/own/<id>.wav` (ids in `story_<part>.events.json`,
e.g. `open_0` is Melike's first line), then run `story_audio.py` and the video step again.
