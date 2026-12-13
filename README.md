# Fix It All

Snap a photo of the thing that's broken. Get the fix, step by step, as short videos played out on your own photo.
Built on IFM's FastPAN2 world model (Reactor) for the PAN 2 World Model Build Day.

- `backend/`: Python. FastPAN2 renders one clip per step, each starting from the last frame of the one before.
- `app/`: Expo iOS app (runs in Expo Go). The backend also serves a web page at `/` for the big screen.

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

"Or watch a fix people struggle with" plays saved runs instantly: a slow sink, a running toilet, a sink trap, a sagging cabinet door and more. They're listed in `backend/examples.json` by job id. Jobs live in the git-ignored `backend/jobs/` folder, so a fresh clone shows no examples until you run some fixes and add their ids there.

## Run (3 terminals on the Mac)

1. Backend (Python 3.10 or newer; macOS's built-in `python3` is 3.9)
   cd backend && python3.11 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env   # REACTOR_API_KEY required; GEMINI_API_KEY optional (free: aistudio.google.com/apikey)
   uvicorn server:app --host 0.0.0.0 --port 8000   # web page: http://localhost:8000

2. Public URL for the phone
   brew install cloudflared
   cloudflared tunnel --url http://localhost:8000      # copy the https://....trycloudflare.com URL

3. App
   cd app && echo "EXPO_PUBLIC_API_URL=https://....trycloudflare.com" > .env
   npm install
   npx expo start            # scan the QR with the iPhone camera, opens in Expo Go
                             # if the venue Wi-Fi blocks it: npx expo start --tunnel

Long-press the "Fix It All" title in the app to change the server URL.
On the iOS Simulator use `EXPO_PUBLIC_API_URL=http://127.0.0.1:8000` and `npx expo start --ios`.
Tests (offline, no keys): `cd backend && python -m unittest test_planner test_pipeline`.
Optional: brew install ffmpeg (adds the all-steps-in-one video).
