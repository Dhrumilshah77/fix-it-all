## Contributors

- [Ayush Ojha](https://github.com/ayushozha)
- [Dhrumil Shah](https://github.com/Dhrumilshah77)

# Fix It All

https://fix-it-all-about.wasmer.app/

Snap a photo of the thing that's broken. Get the fix, step by step, as short videos played out on your own photo.
Built on IFM's FastPAN2 world model (Reactor) for the PAN 2 World Model Build Day.

[![Watch the Fix It All trailer](docs/readme/trailer.jpg)](https://fix-it-all-about.wasmer.app/trailer.html)

**[Watch the trailer](https://fix-it-all-about.wasmer.app/trailer.html)** (1:50) · [Download it](https://fix-it-all-about.wasmer.app/media/trailer.mp4) · [About page](https://fix-it-all-about.wasmer.app)

## See it work

Every clip below was made by FastPAN2 from a single photo. The app plays each step as soon as it's rendered.

### A jar lid that won't open

<img src="docs/readme/jar.gif" alt="FastPAN2 video: the lid is warmed under hot running water, wiped dry with a napkin, then twisted open" width="560">

| What you need and what it costs | Every step, on your own jar |
|---|---|
| <img src="docs/readme/jar_save.jpg" alt="Savings card: hot tap water and a napkin, $0 to $6, with Home Depot, Walmart and Amazon links" width="300"> | <img src="docs/readme/jar_steps.jpg" alt="Step cards with a video for each step" width="300"> |

### A bike chain that came off

<img src="docs/readme/bike.gif" alt="FastPAN2 video: the chain is laid on the top teeth, the pedal is turned forwards, and the chain is back on" width="560">

| Skip the bike shop: save about $8 | Every step, on your own bike |
|---|---|
| <img src="docs/readme/bike_save.jpg" alt="Savings card for the bike: a rag and chain lube, with Home Depot, Walmart and Amazon links" width="300"> | <img src="docs/readme/bike_steps.jpg" alt="Step 1: lay the chain on the top teeth, with its video" width="300"> |

### The home screen

<img src="docs/readme/home.jpg" alt="Home screen: take or pick a photo, or paste a link, then Fix it. Below, saved fixes to watch" width="300">

## How it works

- `backend/`: Python. FastPAN2 renders one clip per step, each starting from the last frame of the one before.
- `app/`: Expo iOS app (runs in Expo Go). The backend also serves a web page at `/` for the big screen, and the about page at `/about`.

How the steps are chosen:

| You type | Key needed | What happens |
|---|---|---|
| Your own steps, one per line (or `a, then b` / `a, b, c`) | Reactor only | One clip per step, in your order |
| Only the problem ("lid is stuck") | Reactor only | Quick fix: one 10 s clip from your photo to the fixed result |
| Only the problem, with `GEMINI_API_KEY` set | Reactor + Gemini (free) | Gemini reads the photo and writes 3 to 5 safe steps |
| Only the problem, with `XAI_API_KEY` set | Reactor + Grok, Gemini as fallback | Grok writes the steps; if it fails (bad key, quota, junk reply) Gemini, then Anthropic, takes over. Order: `LLM_ORDER` |

Every job also gets a **"Don't do this"** clip: FastPAN2 branches from the same frame as the riskiest step and
simulates the wrong way (rushed, forced) and what goes wrong. With Gemini, it names the specific mistake. Turn it off with `SHOW_MISTAKE=0`.

The app shows the fix live on your own picture: the photo becomes the stage, and each step's clip plays in place as soon as FastPAN2 finishes it (every clip starts from your photo, or from the last frame of the step before). Every video prompt also tells FastPAN2 to keep the room, background, lighting and camera exactly as in the photo. FastPAN2 only makes 1248×704 video, so a portrait or square photo is not cropped: all of it sits in the middle of the frame, with a blurred copy filling the sides.

Instead of a photo you can paste an image link, in the app or on the web page: a direct image link, a Google Images link, a `data:image/…` link, or a page link that has a preview image. The server downloads it; links to private or local addresses are refused.

Every fix shows what you save: what a plumber, handyman or bike shop usually charges, what doing it yourself costs, and the cheapest things to buy, each with Home Depot, Walmart and Amazon search links. The LLM estimates the prices (they're labelled as estimates), and the links are store searches built from the product words, so they always open real listings. This runs beside the first clip, so it adds no wait.

"Or watch a fix people struggle with" plays saved runs instantly: a stuck zipper, a jar lid, a bike chain, a slow sink, a running toilet, a tight bottle cap, a sink trap and a crooked picture. They're listed in `backend/examples.json` by job id, in the order shown. Jobs live in the git-ignored `backend/jobs/` folder, so a fresh clone shows no examples until you run some fixes and add their ids there.

For a live demo, `backend/replays.json` lists saved jobs to replay when someone uploads a matching photo (matched by an image hash, so a re-saved or recompressed copy still matches). Set `REPLAY_SECONDS` to turn it on; an entry's own `seconds` sets how long that replay takes.

## Run (3 terminals on the Mac)

1. Backend (Python 3.10 or newer; macOS's built-in `python3` is 3.9)

   ```bash
   cd backend && python3.11 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env   # REACTOR_API_KEY required; GEMINI_API_KEY optional (free: aistudio.google.com/apikey)
   uvicorn server:app --host 0.0.0.0 --port 8000   # web page: http://localhost:8000
   ```

2. Public URL for the phone

   ```bash
   brew install cloudflared
   cloudflared tunnel --url http://localhost:8000      # copy the https://....trycloudflare.com URL
   ```

3. App

   ```bash
   cd app && echo "EXPO_PUBLIC_API_URL=https://....trycloudflare.com" > .env
   npm install
   npx expo start            # scan the QR with the iPhone camera, opens in Expo Go
                             # if the venue Wi-Fi blocks it: npx expo start --tunnel
   ```

Long-press the "Fix It All" title in the app to change the server URL.
On the iOS Simulator use `EXPO_PUBLIC_API_URL=http://127.0.0.1:8000` and `npx expo start --ios`.
Tests (offline, no keys): `cd backend && python -m unittest test_planner test_pipeline`.
Optional: `brew install ffmpeg` (adds the all-steps-in-one video).


