"""WhatsApp bot (Twilio) + a web fallback page, both on the same pipeline.

Run:  uvicorn server:app --port 8000
Then expose it publicly (ngrok http 8000 / cloudflared) and set PUBLIC_BASE_URL in .env.
Twilio sandbox "When a message comes in" -> {PUBLIC_BASE_URL}/whatsapp  (HTTP POST)
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).parent / ".env")
import pipeline  # noqa: E402

pipeline.JOBS_DIR.mkdir(exist_ok=True)
app = FastAPI(title="Fix It All")
app.mount("/media", StaticFiles(directory=pipeline.JOBS_DIR), name="media")
ABOUT_SHOTS = Path(__file__).parent / "about"  # app screenshots for the about page
ABOUT_SHOTS.mkdir(exist_ok=True)
app.mount("/about-shots", StaticFiles(directory=ABOUT_SHOTS), name="about-shots")

SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
WA_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")  # Twilio sandbox number
JOBS: dict[str, list] = {}  # job_id -> list of events (for the web page)


def base_url():
    return os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")


def twiml(text):
    return Response(f"<Response><Message>{escape(text)}</Message></Response>", media_type="application/xml")


def wa_send(to, body, media_rel=None):
    data = {"From": WA_FROM, "To": to, "Body": body[:1500]}
    if media_rel:
        data["MediaUrl"] = f"{base_url()}/media/{media_rel}"
    r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{SID}/Messages.json",
                      data=data, auth=(SID, TOKEN), timeout=30)
    if not r.ok:
        print("[twilio] send failed:", r.status_code, r.text[:300])


def whatsapp_events(to):
    def on_event(kind, d):
        if kind == "received" and d.get("portrait"):
            wa_send(to, "Tip: landscape photos work best. I kept all of yours and blurred the sides.")
        elif kind == "plan":
            if not d.get("safe", True):
                wa_send(to, f"I'd rather not show this one. {d.get('refusal_reason') or ''}")
                return
            lines = [f"*{d.get('object', 'Your item')}*: {d.get('problem', '')}"]
            if d.get("tools_needed"):
                lines.append("You'll need: " + ", ".join(d["tools_needed"]))
            lines += [f"{i}. {s['title']}: {s['instruction']}" for i, s in enumerate(d["steps"], 1)]
            lines.append("Making a video for each step on YOUR photo. First one in about a minute.")
            wa_send(to, "\n".join(lines))
        elif kind == "clip":
            s = d["step"]
            wa_send(to, f"Step {d['index']}/{d['total']}: {s['title']}\n{s['instruction']}", d["rel"])
        elif kind == "mistake":
            wa_send(to, f"Don't do this (step {d['step']}): {d['title']}\n{d['why']}", d["rel"])
        elif kind == "done" and d.get("full_rel"):
            wa_send(to, "All steps in one video. Videos are illustrations: follow the written steps.", d["full_rel"])
    return on_event


def run_whatsapp_job(to, media_url, media_type, text):
    job_id = uuid.uuid4().hex[:10]
    job = pipeline.JOBS_DIR / job_id
    job.mkdir(parents=True, exist_ok=True)
    ext = ".png" if "png" in (media_type or "") else ".jpg"
    photo = job / f"photo{ext}"
    try:
        r = requests.get(media_url, auth=(SID, TOKEN), timeout=60)
        r.raise_for_status()
        photo.write_bytes(r.content)
        pipeline.run(photo, text, on_event=whatsapp_events(to), job_id=job_id)
    except Exception as e:  # tell the user instead of going silent
        print("[job] error:", repr(e))
        wa_send(to, "Something went wrong making your videos. Please try again in a minute.")


@app.post("/whatsapp")
async def whatsapp(request: Request):
    f = await request.form()
    sender, text = f.get("From", ""), (f.get("Body") or "").strip()
    if int(f.get("NumMedia", 0) or 0) == 0:
        return twiml("Hi! Send me a photo of the thing that's broken, with a short note like "
                     "'sink drains slowly' or 'bike chain fell off'. I'll show you how to fix it, step by step, on your own photo.")
    threading.Thread(target=run_whatsapp_job, daemon=True,
                     args=(sender, f.get("MediaUrl0"), f.get("MediaContentType0"), text)).start()
    return twiml("Got it. Looking at your photo and working out the fix...")


# ---------- web fallback (also good for the big screen) ----------

@app.post("/api/jobs")
async def create_job(photo: Optional[UploadFile] = File(None), photo_url: str = Form(""), problem: str = Form("")):
    photo = photo if photo and photo.filename else None  # browsers send an empty part when no file is picked
    if not photo and not photo_url.strip():
        return JSONResponse({"error": "Send a photo or paste an image link."}, status_code=400)
    job_id = uuid.uuid4().hex[:10]
    job = pipeline.JOBS_DIR / job_id
    job.mkdir(parents=True, exist_ok=True)
    if photo:
        path = job / f"photo{Path(photo.filename or 'x.jpg').suffix or '.jpg'}"
        path.write_bytes(await photo.read())
    else:
        try:
            path = pipeline.fetch_photo(photo_url, job)
        except Exception as e:
            return JSONResponse({"error": f"Could not use that link. {e}"}, status_code=400)
    JOBS[job_id] = []

    def on_event(kind, d):
        d = {k: v for k, v in d.items() if k not in ("clips",)}
        JOBS[job_id].append({"kind": kind, "data": d})

    def work():
        try:
            saved = replay_for(path)
            if saved:
                for delay, ev in pipeline.paced(pipeline.saved_events(saved["job"]), saved["seconds"]):
                    time.sleep(delay)
                    JOBS[job_id].append(ev)
                return
            pipeline.run(path, problem, on_event=on_event, job_id=job_id)
        except Exception as e:
            JOBS[job_id].append({"kind": "error", "data": {"message": str(e)}})

    threading.Thread(target=work, daemon=True).start()
    return {"job_id": job_id}


REPLAYS = Path(__file__).parent / "replays.json"  # saved jobs to replay for a matching photo: [{title, job, seconds?}]
REPLAY_SECONDS = float(os.environ.get("REPLAY_SECONDS", "0") or 0)  # 0 turns replays off


def replay_for(path) -> Optional[dict]:
    """For a demo: if replays are on and the upload looks like a saved job's photo, return {job, seconds}.
    An entry's own "seconds" overrides REPLAY_SECONDS."""
    if REPLAY_SECONDS <= 0 or not REPLAYS.exists():
        return None
    for r in json.loads(REPLAYS.read_text()):
        photos = sorted((pipeline.JOBS_DIR / r["job"]).glob("photo*"))
        if photos and pipeline.same_photo(path, photos[0]):
            secs = float(r.get("seconds", REPLAY_SECONDS))
            print(f"[replay] {path.name} looks like {r['job']} ({r.get('title', '')}); replaying over {secs:g}s")
            return {"job": r["job"], "seconds": secs}
    return None


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    return JSONResponse({"events": JOBS.get(job_id, [])})


EXAMPLES = Path(__file__).parent / "examples.json"  # saved runs of everyday fixes: [{title, job}]


@app.get("/api/examples")
def examples():
    """Ready-made fixes that play instantly. Jobs missing from this machine's jobs/ folder are skipped."""
    out = []
    for ex in json.loads(EXAMPLES.read_text()) if EXAMPLES.exists() else []:
        if (pipeline.JOBS_DIR / ex["job"] / "plan.json").exists():
            out.append({"title": ex["title"], "job_id": ex["job"], "thumb_rel": f"{ex['job']}/start.png",
                        "events": pipeline.saved_events(ex["job"])})
    return {"examples": out}


@app.get("/", response_class=HTMLResponse)
def home():
    return (Path(__file__).parent / "index.html").read_text()


@app.get("/about", response_class=HTMLResponse)
def about():
    return (Path(__file__).parent / "about.html").read_text()
