"""Test the whole pipeline without WhatsApp:
    python cli.py photo.jpg "my sink drains really slowly"
"""
import json
from pathlib import Path
import sys

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
import pipeline  # noqa: E402


def log(kind, data):
    if kind == "plan":
        print("\nPLAN:", json.dumps({k: data.get(k) for k in ("object", "problem", "safe", "refusal_reason")}, indent=1))
        for i, s in enumerate(data.get("steps", []), 1):
            print(f"  {i}. {s['title']}: {s['instruction']}")
    elif kind == "step_started":
        print(f"\nrendering step {data['index']}/{data['total']}: {data['step']['title']}")
    elif kind == "clip":
        print(f"  saved {data['video']}")
    elif kind == "mistake":
        print(f"  wrong way (step {data['step']}): {data['title']} -> {data['rel']}")
    elif kind == "done":
        print(f"\nDONE in {data['seconds']}s. Full video: {data['full']}")
    else:
        print(kind, data)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pipeline.run(sys.argv[1], " ".join(sys.argv[2:]), on_event=log)
