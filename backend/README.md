# Fix It All (backend)

Send a photo of the thing that's broken on WhatsApp. Get the fix back as short videos, one per step, played out on **your own photo**.

- Steps come from the user's own text, or from an LLM that looks at the photo (refusing gas, wiring, brakes and other jobs for a pro). With no LLM key, a bare problem gets one quick clip.
- FastPAN2 (`reactor/fast-pan2`) renders each step starting from your photo, then from the last frame of the previous step, so the series reads as one continuous repair.

## Run

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate   # needs Python 3.10+
pip install -r requirements.txt
cp .env.example .env        # fill in keys

# 1. test without WhatsApp
python cli.py sink.jpg "sink drains really slowly"

# 2. web page (also the big-screen demo)
uvicorn server:app --port 8000     # open http://localhost:8000

# 3. WhatsApp
ngrok http 8000                    # put the https URL in .env as PUBLIC_BASE_URL, restart uvicorn
```

Twilio console > Messaging > Try it out > Send a WhatsApp message: join the sandbox from your phone, then set
"When a message comes in" to `https://<your-ngrok>/whatsapp` (POST).

## Files

| File | What it does |
|---|---|
| `reactor.py` | FastPAN2 client: upload, submit, poll, download |
| `planner.py` | Photo + text -> safe steps + one standalone video prompt per step (`make_plan` picks user steps, LLM or quick mode) |
| `pipeline.py` | Crop photo to 16:9, plan, render steps chained by last frame, stitch |
| `server.py` | Twilio WhatsApp webhook + web API + media hosting |
| `cli.py` | Run one job from the terminal |

Videos are illustrations. The written steps are the instructions.
