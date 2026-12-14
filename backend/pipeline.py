"""Photo + problem -> steps -> one FastPAN2 clip per step, chained by last frame."""
from __future__ import annotations

import base64
import io
import ipaddress
import json
import os
import re
import socket
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from PIL import Image, ImageFilter, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()  # iPhone photos arrive as HEIC

import planner
import reactor

JOBS_DIR = Path(__file__).parent / "jobs"
W, H = 1248, 704
SHOW_MISTAKE = os.environ.get("SHOW_MISTAKE", "1") != "0"  # one extra "wrong way" clip per job


MAX_PHOTO_BYTES = 15 * 1024 * 1024
UA = {"User-Agent": "Mozilla/5.0 (compatible; FixItAll/1.0)", "Accept": "image/*,text/html;q=0.8"}


def prep_image(src, dst, full=None) -> dict:
    """Fit the whole photo into FastPAN2's fixed 1248x704 frame without cropping any of the scene:
    the photo sits in the middle and a blurred, enlarged copy of it fills the sides (or top and bottom).
    Also saves the upright full photo as a JPEG for the planner when `full` is given."""
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    if full:
        img.save(full, quality=92)
    w, h = img.size
    padded = abs((w / h) / (W / H) - 1) > 0.03  # near 16:9 just fills the frame, losing at most a sliver
    if not padded:
        fit = ImageOps.fit(img, (W, H), Image.LANCZOS)
    else:
        scale = min(W / w, H / h)
        fit = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        bg = ImageOps.fit(img, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
        bg.paste(fit, ((W - fit.width) // 2, (H - fit.height) // 2))
        fit = bg
    fit.save(dst)
    return {"portrait": h > w, "padded": padded, "small": max(w, h) < 640}


MIN_FOCUS_W = 700  # a crop narrower than this (in photo pixels) would look soft once scaled to 1248 wide


def focus_crop(full, box, dst) -> bool:
    """Start the video from the part being fixed: crop the upright photo to `box` ([x0, y0, x1, y1] as fractions),
    widened to 16:9 around its centre and kept inside the photo. False when the crop has too few pixels."""
    img = Image.open(full)
    w, h = img.size
    try:
        x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in box)
    except (TypeError, ValueError):
        return False
    if x1 <= x0 or y1 <= y0:
        return False
    cw, ch = (x1 - x0) * w, (y1 - y0) * h
    cw, ch = max(cw, ch * W / H), max(ch, cw * H / W)  # widen to 16:9
    if cw > w:
        cw, ch = w, w * H / W
    if ch > h:
        cw, ch = h * W / H, h
    if cw < MIN_FOCUS_W:
        return False
    cx = min(max((x0 + x1) / 2 * w, cw / 2), w - cw / 2)
    cy = min(max((y0 + y1) / 2 * h, ch / 2), h - ch / 2)
    img.crop((round(cx - cw / 2), round(cy - ch / 2), round(cx + cw / 2), round(cy + ch / 2))).resize((W, H), Image.LANCZOS).save(dst)
    return True


def _public_url(url):
    """Only http(s) links to public addresses, so a pasted link can't reach this machine or its network."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("Paste an http(s) image link.")
    for info in socket.getaddrinfo(u.hostname, None):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("That link points to a private address.")
    return url


def _unwrap(url):
    """Google Images and Google redirect links carry the real image link in a query parameter."""
    q = parse_qs(urlparse(url).query)
    for key in ("imgurl", "mediaurl", "url", "q"):
        if q.get(key) and q[key][0].startswith("http"):
            return q[key][0]
    return url


def fetch_photo(url, dst_dir) -> Path:
    """Download a pasted image link (direct image, Google Images link, data: URL, or a page with an og:image)."""
    url = url.strip()
    if url.startswith("data:image/"):
        data = base64.b64decode(url.split(",", 1)[1])
    else:
        url, data = _unwrap(url), None
        for _ in range(5):  # follow redirects and one og:image hop, checking every address
            r = requests.get(_public_url(url), headers=UA, timeout=20, stream=True, allow_redirects=False)
            if r.is_redirect:
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            body = r.raw.read(MAX_PHOTO_BYTES + 1, decode_content=True)
            if len(body) > MAX_PHOTO_BYTES:
                raise ValueError("That image is larger than 15 MB.")
            if r.headers.get("content-type", "").startswith("text/html"):
                m = re.search(rb'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', body)
                if not m:
                    raise ValueError("That link is a web page, not an image. Right-click the image and copy the image address.")
                url = urljoin(url, m.group(1).decode().replace("&amp;", "&"))
                continue
            data = body
            break
        if data is None:
            raise ValueError("Too many redirects for that link.")
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception:
        raise ValueError("That link is not an image.")
    path = Path(dst_dir) / "photo.img"
    path.write_bytes(data)
    return path


def saved_events(job_id) -> list:
    """Rebuild a finished job's events from its folder, so a saved run plays back like a live one."""
    job = JOBS_DIR / job_id
    plan = json.loads((job / "plan.json").read_text())
    steps, rel = plan.get("steps", []), lambda p: f"{job_id}/{p}"
    events = [{"kind": "received", "data": {"job_id": job_id, "start_rel": rel("start.png")}},
              {"kind": "plan", "data": plan}]
    m = plan.get("mistake")
    has_mistake = bool(m) and (job / "mistake/output.mp4").exists()
    if (job / "savings.json").exists():
        events.append({"kind": "savings", "data": json.loads((job / "savings.json").read_text())})
    if has_mistake:
        events.append({"kind": "mistake_started", "data": {"step": m["step"], "title": m["title"]}})
    for i, step in enumerate(steps, 1):
        if (job / f"step{i}/output.mp4").exists():
            events.append({"kind": "clip", "data": {"index": i, "total": len(steps), "step": step,
                                                    "rel": rel(f"step{i}/output.mp4"),
                                                    "frame_rel": rel(f"step{i}/last_frame.png")}})
    if has_mistake:
        events.append({"kind": "mistake", "data": {**m, "rel": rel("mistake/output.mp4")}})
    events.append({"kind": "done", "data": {
        "job_id": job_id, "full_rel": rel("full.mp4") if (job / "full.mp4").exists() else None,
        "clip_rels": [rel(f"step{i}/output.mp4") for i in range(1, len(steps) + 1)],
        "before_rel": rel("start.png"), "after_rel": rel("after.png"), "seconds": None}})
    return events


def look(path, n=16) -> int:
    """Average hash of a photo. It survives resizing and re-compression, so a copy saved by a phone still matches."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("L").resize((n, n))
    px = list(im.getdata())
    avg = sum(px) / len(px)
    return sum(1 << i for i, v in enumerate(px) if v > avg)


def same_photo(a, b, max_diff=20) -> bool:
    return bin(look(a) ^ look(b)).count("1") <= max_diff


def paced(events, seconds) -> list:
    """Spread a saved job's events over `seconds` as (delay, event) pairs, with step_started before each clip."""
    out = []
    for ev in events:
        if ev["kind"] == "clip":
            d = ev["data"]
            out.append({"kind": "step_started", "data": {"index": d["index"], "total": d["total"], "step": d["step"]}})
        out.append(ev)
    gap = seconds / max(1, len(out) - 1)
    return [(0 if i == 0 else gap, ev) for i, ev in enumerate(out)]


def stitch(videos, out) -> str | None:
    if not shutil.which("ffmpeg") or not videos:
        return None
    lst = Path(out).with_suffix(".txt")
    lst.write_text("".join(f"file '{Path(v).resolve()}'\n" for v in videos))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", str(out)]
    return str(out) if subprocess.run(cmd).returncode == 0 else None


def _render_mistake(mistake, job, frame, seed, job_id, on_event, out):
    """Render the wrong way to do one step. A failure here never fails the job."""
    on_event("mistake_started", {"step": mistake["step"], "title": mistake["title"]})
    try:
        reactor.render(planner.video_prompt(mistake), job / "mistake", seconds=mistake["seconds"],
                       seed=seed + 100, start_image=frame)
        out["rel"] = f"{job_id}/mistake/output.mp4"
        on_event("mistake", {**mistake, "rel": out["rel"]})
    except Exception as e:
        print("[mistake] error:", repr(e))
        on_event("mistake_error", {"step": mistake["step"], "message": str(e)})


def _add_savings(photo, p, job, on_event):
    """Pro cost vs doing it yourself, plus cheap things to buy. Optional: a failure only skips the card."""
    try:
        s = planner.savings(photo, p)
    except Exception as e:
        print(f"[savings] skipped: {e}")
        return
    if s:
        (job / "savings.json").write_text(json.dumps(s, indent=2))
        on_event("savings", s)


def run(photo, problem, on_event=lambda kind, data: None, job_id=None, seed=42, plan=None) -> dict:
    """plan: reuse a saved plan instead of asking the planner (to re-render a job with new prompt rules)."""
    job_id = job_id or uuid.uuid4().hex[:10]
    job = JOBS_DIR / job_id
    job.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    start = job / "start.png"
    full = job / "photo_full.jpg"
    info = prep_image(photo, start, full)
    on_event("received", {"job_id": job_id, "start_rel": f"{job_id}/start.png", **info})

    p = plan or planner.make_plan(full, problem)  # the planner sees the whole photo, not the padded video frame
    if p.get("focus") and p.get("steps") and focus_crop(full, p["focus"], start):
        # The video now opens close on the part being fixed, so a "move in" first step is no longer needed.
        if p["steps"][0].get("camera") == "move_in" and len(p["steps"]) > 1:
            p["steps"].pop(0)
            if p.get("mistake"):
                p["mistake"]["step"] = max(1, p["mistake"]["step"] - 1)
        on_event("received", {"job_id": job_id, "start_rel": f"{job_id}/start.png?focus=1", **info})
    (job / "plan.json").write_text(json.dumps(p, indent=2))
    on_event("plan", p)
    if not p.get("safe", True):
        return {"job_id": job_id, "plan": p, "clips": []}
    threading.Thread(target=_add_savings, args=(full, p, job, on_event), daemon=True).start()  # runs beside the clips

    clips, frame = [], start
    mistake = p.get("mistake") if SHOW_MISTAKE else None
    mistake_thread, mistake_out = None, {}
    for i, step in enumerate(p["steps"], 1):
        if mistake and i == mistake["step"]:  # branch the wrong way from the same frame as the right way
            mistake_thread = threading.Thread(target=_render_mistake, daemon=True,
                                              args=(mistake, job, frame, seed, job_id, on_event, mistake_out))
            mistake_thread.start()
        on_event("step_started", {"index": i, "total": len(p["steps"]), "step": step})
        r = reactor.render(planner.video_prompt(step), job / f"step{i}", seconds=step["seconds"],
                           seed=seed + i, start_image=frame)
        frame = Path(r["last_frame"])
        clips.append(r["video"])
        on_event("clip", {"index": i, "total": len(p["steps"]), "step": step, "video": r["video"],
                          "rel": f"{job_id}/step{i}/output.mp4", "frame_rel": f"{job_id}/step{i}/last_frame.png"})

    full = stitch(clips, job / "full.mp4")
    shutil.copy(frame, job / "after.png")  # last frame of the last step = the fixed result
    if mistake_thread:
        mistake_thread.join()
    out = {"job_id": job_id, "plan": p, "clips": clips, "full": full, "mistake_rel": mistake_out.get("rel"),
           "full_rel": f"{job_id}/full.mp4" if full else None,
           "clip_rels": [f"{job_id}/step{i}/output.mp4" for i in range(1, len(clips) + 1)],
           "before_rel": f"{job_id}/start.png", "after_rel": f"{job_id}/after.png",
           "seconds": round(time.time() - t0, 1)}
    on_event("done", out)
    return out
