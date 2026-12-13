"""Photo + problem -> steps -> one FastPAN2 clip per step, chained by last frame."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, ImageOps

import planner
import reactor

JOBS_DIR = Path(__file__).parent / "jobs"
W, H = 1248, 704
SHOW_MISTAKE = os.environ.get("SHOW_MISTAKE", "1") != "0"  # one extra "wrong way" clip per job


def prep_image(src, dst) -> dict:
    """Fix phone rotation, centre-crop to 16:9, resize to 1248x704."""
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    w, h = img.size
    portrait = h > w
    target = W / H
    if w / h > target:
        nw = int(h * target)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    img.resize((W, H), Image.LANCZOS).save(dst)
    return {"portrait": portrait}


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
        reactor.render(f'{mistake["video_prompt"]} {planner.SCENE_LOCK}', job / "mistake", seconds=mistake["seconds"],
                       seed=seed + 100, start_image=frame)
        out["rel"] = f"{job_id}/mistake/output.mp4"
        on_event("mistake", {**mistake, "rel": out["rel"]})
    except Exception as e:
        print("[mistake] error:", repr(e))
        on_event("mistake_error", {"step": mistake["step"], "message": str(e)})


def run(photo, problem, on_event=lambda kind, data: None, job_id=None, seed=42) -> dict:
    job_id = job_id or uuid.uuid4().hex[:10]
    job = JOBS_DIR / job_id
    job.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    start = job / "start.png"
    info = prep_image(photo, start)
    on_event("received", {"job_id": job_id, "start_rel": f"{job_id}/start.png", **info})

    p = planner.make_plan(start, problem)
    (job / "plan.json").write_text(json.dumps(p, indent=2))
    on_event("plan", p)
    if not p.get("safe", True):
        return {"job_id": job_id, "plan": p, "clips": []}

    clips, frame = [], start
    mistake = p.get("mistake") if SHOW_MISTAKE else None
    mistake_thread, mistake_out = None, {}
    for i, step in enumerate(p["steps"], 1):
        if mistake and i == mistake["step"]:  # branch the wrong way from the same frame as the right way
            mistake_thread = threading.Thread(target=_render_mistake, daemon=True,
                                              args=(mistake, job, frame, seed, job_id, on_event, mistake_out))
            mistake_thread.start()
        on_event("step_started", {"index": i, "total": len(p["steps"]), "step": step})
        r = reactor.render(f'{step["video_prompt"]} {planner.SCENE_LOCK}', job / f"step{i}", seconds=step["seconds"],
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
