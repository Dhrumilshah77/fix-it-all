# Fix It All

Snap a photo of the thing that's broken. Get the fix, step by step, as short videos played out on your own photo.
Built on IFM's FastPAN2 world model (Reactor) for the PAN 2 World Model Build Day.

- `backend/`: Python. Gemini (free) reads the photo and writes safe steps; FastPAN2 renders one clip per step, each starting from the last frame of the one before.
- `app/`: Expo iOS app (runs in Expo Go).

## Run (3 terminals on the Mac)

1. Backend
   cd backend && python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   # .env needs REACTOR_API_KEY and GEMINI_API_KEY (free: aistudio.google.com/apikey)
   uvicorn server:app --host 0.0.0.0 --port 8000

2. Public URL for the phone
   brew install cloudflared
   cloudflared tunnel --url http://localhost:8000      # copy the https://....trycloudflare.com URL

3. App
   cd app && echo "EXPO_PUBLIC_API_URL=https://....trycloudflare.com" > .env
   npm install
   npx expo start            # scan the QR with the iPhone camera, opens in Expo Go
                             # if the venue Wi-Fi blocks it: npx expo start --tunnel

Long-press the "Fix It All" title in the app to change the server URL.
Optional: brew install ffmpeg (adds the all-steps-in-one video).
