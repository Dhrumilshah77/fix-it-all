"""Looks at the user's photo + problem and writes repair steps, plus one
standalone FastPAN2 prompt per step.

The LLM decides WHAT to do (correctness). FastPAN2 only illustrates it.
Providers are tried in LLM_ORDER (default: grok, then gemini, then anthropic); the first one
with a key that returns a plan wins, so a failing provider falls through to the next.
"""
import base64
import json
import os
import re
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

import requests

SYSTEM = """You are Fix It All, a careful home-repair helper. The user sends ONE photo of a real object and a message.
Write the fix as 3 to 5 short steps, and for each step write a prompt for a video model that will
animate that step starting from the user's own photo (step 1) or from the last frame of the previous step's video.

Two modes. Decide from the user's message and set "mode":
- "user_steps": the user says HOW to fix it (a method, a sequence, specific actions). Follow THEIR method and THEIR order.
  Split it into steps; do not swap in a different method. You may add a short safety note to an instruction.
  If their method is unsafe or will clearly not work, set safe=false and explain why in refusal_reason.
- "auto": the user only says what is wrong, says "fix it", or says nothing. Work out the correct fix yourself.

The LAST step must end with the object visibly fixed and working (water drains, lid off, chain on and pedals turn),
so the final frame shows the result.

Safety first. Set "safe": false and explain in "refusal_reason" when the fix involves: gas lines or gas appliances,
household electrical wiring or breaker panels, anything above 50V, car brakes, airbags, fuel systems, structural
work, roofs or high ladders, mold remediation, chemicals that should not be mixed, or medical issues. Also set
safe=false if the photo does not show a fixable object. In those cases say who to call instead.

Rules for each step's "video_prompt" (the video model has NO memory of earlier steps, so each prompt must stand alone):
- The video model already sees the starting picture, so do NOT describe the scene. Name the part being fixed in a few
  words (e.g. "the chrome P-trap under the sink") and say what happens next.
- ONE or two physical beats done by an adult's bare hands, at a calm, natural pace, in order, ending in a clear visible
  result. A 5-second clip has room for one or two beats only.
- Say where a tool from an earlier step goes (set down out of frame) so it does not float or linger.
- The camera stays where it is, same viewpoint. One continuous shot, no cuts.
- Plain language, 25 to 60 words.

Camera angle: the viewer must clearly see the part and the hands working on it, from the angle the person doing the job
would look from. If that part is small or far away in the photo (under about a quarter of the frame, e.g. a chain on a
whole bike, a valve at the bottom of a wheel, a hinge on a whole kitchen), make step 1 a "Get a close look" step with
"camera": "move_in": no hands, the camera moves slowly to a close-up of that part from the working angle (say where:
"down to knee height beside the crank", "around to the side of the wheel") and then holds still. Every later step has
"camera": "still" and works in that close-up. If the photo already shows the part close up, all steps are "still".
Also give "focus": [x0, y0, x1, y1], the box (fractions 0 to 1 of the photo's width and height, from the top left)
around the part being fixed plus room for two hands, seen from the working angle; null when the whole photo is right.
Keep faces out of the box. When the photo has enough pixels the video starts from that crop instead of moving in.
If a person's face is in the photo and the user wants it kept, use ONE longer step ("seconds": 12) where the person
does the fix with their own hands, and start that step's video_prompt with: they keep their head still and look straight
at the camera the whole time, with exactly the same face as in the starting picture (name their hair, glasses and facial
hair). Looking down or chaining clips makes the video model redraw the face. No sound, no on-screen text, no faces.

Also pick the ONE most common or most costly mistake people make on this fix, and the step where they make it.
Its "video_prompt" follows the same rules, but the hands make that mistake and the realistic bad result is visible
(it slips, spills, cracks, strips, jams or breaks). Nobody gets hurt: no injuries, no blood.

Return ONLY JSON, no prose, with this shape:
{"mode": "auto", "object": "...", "problem": "...", "safe": true, "refusal_reason": null, "result": "one sentence: what it looks like when fixed",
 "tools_needed": ["..."], "focus": null,
 "steps": [{"title": "short title", "instruction": "one or two sentences for the user", "video_prompt": "...", "seconds": 5, "camera": "still"}],
 "mistake": {"step": 2, "title": "short: the mistake, e.g. Prying it with a knife", "why": "one sentence: what goes wrong", "video_prompt": "..."}}
"""

SAVINGS_SYSTEM = """You help people in the USA avoid paying a pro for jobs they can do themselves.
You get a photo and a repair plan. Estimate, in US dollars, what calling a pro would cost (a typical US service call
plus labor for this job) and what doing it yourself costs. Then list the cheapest things to buy for it: generic,
widely sold items, the cheapest that does the job, not premium brands. Prefer what people already have at home
and say so (price 0). Keep prices realistic for big US stores (Home Depot, Lowe's, Walmart, Amazon) right now.
If the job is not something to do yourself, set "diy_ok": false.

Return ONLY JSON:
{"diy_ok": true, "pro": "who people usually call, e.g. plumber, handyman, bike shop", "pro_cost": [low, high],
 "diy_cost": [low, high], "minutes": 15,
 "items": [{"name": "short generic product name", "price": 6, "have_it": false, "query": "store search words",
            "why": "one short line: what it is for"}],
 "tip": "one sentence: the cheapest way to do this, or a free alternative from around the house"}
Keep items to 1 to 5. Whole dollars only."""

MAX_SECONDS = 15  # per step; FastPAN2 allows 5 to 20, and one longer clip keeps a face steadier than several chained ones

# Store search pages: links built from the product words always open real listings, unlike invented product URLs.
STORES = {"Home Depot": "https://www.homedepot.com/s/{q}", "Walmart": "https://www.walmart.com/search?q={q}",
          "Amazon": "https://www.amazon.com/s?k={q}"}


MISTAKE_PROMPT = ("Same scene, same viewpoint. A pair of hands tries to do this the wrong way: {action}. They rush it, "
                  "use too much force and a careless grip, and it goes wrong in a realistic way: something slips, spills, "
                  "cracks or breaks, and the problem gets worse. Nobody gets hurt. The camera stays where it is. "
                  "One continuous shot.")


# Appended to every FastPAN2 prompt: ask for real footage (the prompt guide's own example names a "realistic ...
# footage" style) and keep the clip in the user's own photo.
SCENE_LOCK = ("Realistic smartphone video of a real home repair, one continuous shot. Same room, background, light and "
              "colours as the starting picture. Real adult hands with natural skin and five fingers, moving at a natural "
              "speed. Every object keeps its shape, size and material; nothing appears, vanishes or turns into something "
              "else.")
CAMERA = {"still": "The phone is on a tripod that does not move. Only the hands and the part being fixed move.",
          "move_in": "The camera moves slowly and smoothly, like a person leaning in for a closer look, then holds still. "
                     "No hands yet.",
          "follow": "Cinematic camera held by a second person: it pulls back to show the whole person when they move, "
                    "then pushes in to a close-up of their hands and the part they work on, and holds steady there so "
                    "every movement is clear."}


def video_prompt(step) -> str:
    """The text sent to FastPAN2 for one step: its action, the realism line, and its camera rule."""
    return f'{step["video_prompt"]} {SCENE_LOCK} {CAMERA.get(step.get("camera"), CAMERA["still"])}'


def _mime(path):
    return "image/png" if Path(path).suffix.lower() == ".png" else "image/jpeg"


def _b64(path):
    return base64.b64encode(Path(path).read_bytes()).decode()


def _extract_json(text):
    m = re.search(r"\{.*\}", text.strip(), re.S)
    if not m:
        raise ValueError(f"No JSON in planner reply: {text[:300]}")
    return json.loads(m.group(0))


def _user_text(problem):
    return f"User message: {problem.strip() if problem and problem.strip() else 'Fix it.'}"


def _gemini(photo, problem, system=SYSTEM):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set (free key: aistudio.google.com/apikey)")
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": _mime(photo), "data": _b64(photo)}},
            {"text": problem},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      params={"key": key}, json=body, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Gemini {r.status_code}: {r.text[:500]}")
    cands = r.json().get("candidates") or []
    parts = (cands[0].get("content") or {}).get("parts") if cands else None
    if not parts:
        reason = (cands[0].get("finishReason") if cands else None) or r.json().get("promptFeedback", {}).get("blockReason")
        raise RuntimeError(f"Gemini returned no plan for this photo ({reason or 'empty reply'}). Try another photo.")
    return "".join(p.get("text", "") for p in parts)


def _grok(photo, problem, system=SYSTEM):
    """xAI's chat API is OpenAI-compatible; images go in as data URLs."""
    key = os.environ.get("XAI_API_KEY")
    if not key:
        raise RuntimeError("XAI_API_KEY is not set")
    body = {
        "model": os.environ.get("GROK_MODEL", "grok-4"), "temperature": 0.4,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:{_mime(photo)};base64,{_b64(photo)}"}},
                {"type": "text", "text": problem},
            ]},
        ],
    }
    r = requests.post("https://api.x.ai/v1/chat/completions", json=body, timeout=120,
                      headers={"Authorization": f"Bearer {key}"})
    if not r.ok:
        raise RuntimeError(f"Grok {r.status_code}: {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"]


def _anthropic(photo, problem, system=SYSTEM):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    body = {
        "model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
        "max_tokens": 2000, "system": system,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": _mime(photo), "data": _b64(photo)}},
            {"type": "text", "text": problem},
        ]}],
    }
    r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=120, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if not r.ok:
        raise RuntimeError(f"Anthropic {r.status_code}: {r.text[:500]}")
    return "".join(b.get("text", "") for b in r.json()["content"] if b["type"] == "text")


UNSAFE = ["gas", "breaker", "wiring", "wire nut", "outlet", "electrical panel", "live wire", "volt", "brake",
          "airbag", "fuel", "propane", "furnace", "water heater", "roof", "asbestos", "mold", "bleach and ammonia"]


def _split_steps(text):
    """User's own steps: one per line, or '1. ... 2. ...', or 'a, then b'."""
    text = (text or "").strip()
    lines = [l for l in re.split(r"\n+", text) if l.strip()]
    if len(lines) == 1:
        lines = [l for l in re.split(r"\s*(?:\d+[.)]\s+|;\s*|,?\s+then\s+)", text, flags=re.I) if l and l.strip()]
    if len(lines) <= 2 and text.count(",") >= 2:  # "take the trap off, clean it, then put it back"
        lines = [p for l in lines for p in re.split(r",\s*(?:and\s+)?(?:then\s+)?", l, flags=re.I) if p.strip()]
    clean = [re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", l).strip().rstrip(".") for l in lines]
    return [c for c in clean if c][:5]


def from_user_steps(problem, steps_text) -> dict:
    """Follow the user's own fix exactly. No LLM: FastPAN2's rewriter reads the scene from the photo."""
    steps = _split_steps(steps_text)
    hit = _unsafe_word(f"{problem} {steps_text}")
    if hit:
        return {"object": "", "problem": problem, "safe": False, "steps": [],
                "refusal_reason": f"This involves '{hit}', which is a job for a licensed pro. Fix It All won't show it."}
    out = []
    for s in steps:
        action = s[0].upper() + s[1:]
        out.append({
            "title": action if len(action.split()) <= 8 else " ".join(action.split()[:6]) + "…",
            "instruction": action + ".",
            "seconds": 5,
            "video_prompt": (f"{'Fixing this: ' + problem + '. ' if problem else ''}A pair of hands, clearly visible, does this: "
                             f"{action}. The result of the action is visible at the end. Everything else in the scene stays "
                             f"the same. The camera stays where it is, same viewpoint. One continuous shot."),
        })
    return {"object": "Your fix", "problem": problem, "safe": bool(out), "tools_needed": [], "steps": out,
            "refusal_reason": None if out else "I couldn't find any steps. Put one step per line.", "mode": "user_steps"}


QUICK_SECONDS = int(os.environ.get("QUICK_SECONDS", "10"))


PROVIDERS = {"grok": ("XAI_API_KEY", _grok), "gemini": ("GEMINI_API_KEY", _gemini),
             "anthropic": ("ANTHROPIC_API_KEY", _anthropic)}


def _providers():
    """Providers with a key, in LLM_ORDER."""
    order = [n.strip().lower() for n in os.environ.get("LLM_ORDER", "grok,gemini,anthropic").split(",")]
    return [n for n in order if n in PROVIDERS and os.environ.get(PROVIDERS[n][0])]


def has_llm_key() -> bool:
    return bool(_providers())


def _unsafe_word(text):
    blob = (text or "").lower()
    return next((w for w in UNSAFE if re.search(rf"\b{re.escape(w)}", blob)), None)


def quick_plan(problem) -> dict:
    """No LLM key: one longer FastPAN2 clip from the photo to the fixed result.
    FastPAN2's prompt rewriter looks at the photo, so the prompt only has to say what to fix."""
    problem = (problem or "").strip() or "whatever is broken"
    hit = _unsafe_word(problem)
    if hit:
        return {"mode": "quick", "object": "", "problem": problem, "safe": False, "steps": [],
                "refusal_reason": f"This involves '{hit}', which is a job for a licensed pro. Fix It All won't show it."}
    return {
        "mode": "quick", "object": "Your fix", "problem": problem, "safe": True, "tools_needed": [],
        "result": "Fixed and working.", "refusal_reason": None,
        "steps": [{
            "title": "Fix it", "seconds": QUICK_SECONDS,
            "instruction": f"How to fix it: {problem}. Type your own steps, one per line, for a step-by-step version.",
            "video_prompt": (f"The problem: {problem}. A pair of hands, clearly visible, fixes it with simple household "
                             f"tools, using the correct method, one action after another. By the end it is visibly fixed "
                             f"and working. The camera stays where it is, same viewpoint as the photo. One continuous "
                             f"shot, no cuts."),
        }],
    }


def make_plan(photo_path, text) -> dict:
    """Route: the user's own steps (no LLM) > LLM planner (if a key is set) > quick single clip (Reactor only)."""
    if len(_split_steps(text)) >= 2:
        p = from_user_steps("", text)
    elif has_llm_key():
        p = plan(photo_path, text)
    else:
        p = quick_plan(text)
    return add_mistake(p)


def add_mistake(p) -> dict:
    """Fill in p["mistake"]: the wrong way to do one step, rendered from that step's start frame.
    The LLM names the mistake when it can; otherwise FastPAN2's rewriter invents a realistic failure."""
    if not p.get("safe", True) or not p.get("steps"):
        p.pop("mistake", None)
        return p
    m = p.get("mistake") if isinstance(p.get("mistake"), dict) else {}
    n = len(p["steps"])
    try:
        idx = min(max(int(m.get("step") or n), 1), n)
    except (TypeError, ValueError):
        idx = n
    if p["steps"][idx - 1].get("camera") == "move_in" and idx < n:
        idx += 1  # the wrong way starts from the close-up, not from the far-away photo
    action = (f"fix it ({p['problem']})" if p.get("mode") == "quick"
              else p["steps"][idx - 1]["instruction"].rstrip("."))
    p["mistake"] = {
        "step": idx,
        "title": m.get("title") or "What if you rush it?",
        "why": m.get("why") or "Forcing or rushing this step can make it worse. Go slowly and follow the steps.",
        "seconds": 5,
        "video_prompt": m.get("video_prompt") or MISTAKE_PROMPT.format(action=action),
    }
    return p


def _ask(photo, text, system):
    """Ask the providers in order with a given system prompt; returns (parsed JSON, provider name)."""
    errors = []
    for name in _providers():
        try:
            return _extract_json(PROVIDERS[name][1](photo, text, system)), name
        except Exception as e:  # bad key, quota, blocked photo, junk reply: try the next provider
            print(f"[planner] {name} failed, trying the next one: {e}")
            errors.append(f"{name}: {e}")
    raise RuntimeError("No planner worked. " + " | ".join(errors))


def savings(photo_path, p) -> Optional[dict]:
    """Pro cost vs do-it-yourself cost, plus the cheapest things to buy, each with store search links."""
    if not p.get("safe", True) or not p.get("steps") or not has_llm_key():
        return None
    brief = json.dumps({"object": p.get("object"), "problem": p.get("problem"),
                        "tools_needed": p.get("tools_needed", []),
                        "steps": [s.get("instruction") or s.get("title") for s in p["steps"]]})
    s, _ = _ask(photo_path, f"Repair plan: {brief}", SAVINGS_SYSTEM)
    return None if s.get("diy_ok") is False else finish_savings(s)


def finish_savings(s) -> dict:
    """Adds store search links to each item and the dollars saved (cheapest pro minus priciest DIY)."""
    for it in s.get("items", [])[:5]:
        q = quote_plus(it.get("query") or it.get("name") or "")
        it["links"] = [{"store": k, "url": v.format(q=q)} for k, v in STORES.items()]
    s["items"] = s.get("items", [])[:5]
    try:
        s["saved"] = max(0, int(s["pro_cost"][0]) - int(s["diy_cost"][1]))
    except (KeyError, IndexError, TypeError, ValueError):
        s["saved"] = None
    return s


def plan(photo_path, problem_text) -> dict:
    p, name = _ask(photo_path, _user_text(problem_text), SYSTEM)
    p["planner"] = name
    for s in p.get("steps", []):
        s["seconds"] = max(5, min(int(s.get("seconds", 5) or 5), MAX_SECONDS))
    p["steps"] = p.get("steps", [])[:5]
    return p
