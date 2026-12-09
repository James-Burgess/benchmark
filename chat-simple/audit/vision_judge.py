"""Optional subjective visual judge (0-10) for benchmark run screenshots.

Sends desktop (and optional mobile) PNG screenshots to an OpenAI-compatible
vision API and records ``visual_score`` (0-10) and ``visual_critique`` into
the run's committed score JSON.

Usage:
    VISION_API_KEY=... python3 chat-simple/audit/vision_judge.py \
        --screenshots chat-simple/audit/screenshots/agy-neon-high \
        --report chat-simple/audit/results/agy-neon-high.json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import urllib.request
from pathlib import Path

DEFAULT_API_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = "gpt-4o-mini"

PROMPT = (
    "You are an Awwwards-caliber UI/UX design judge reviewing a browser-based local LLM chat app. "
    "Evaluate the screenshot(s) for visual hierarchy, typography, spacing, contrast, polish, and "
    "absence of generic AI-slop clichés (purple gradients, gratuitous eyebrows, cluttered cards). "
    'Respond ONLY with JSON: {"score": <float 0.0-10.0>, "critique": "<1-2 concise sentences>"}.'
)


def encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def parse_judge_response(text: str) -> tuple[float, str]:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError(f"Vision judge returned non-JSON: {text[:200]}")
    data = json.loads(match.group(0))
    score = round(max(0.0, min(10.0, float(data["score"]))), 1)
    critique = str(data.get("critique", "")).strip()
    return score, critique


def judge_screenshots(
    screenshots_dir: Path,
    api_url: str = DEFAULT_API_URL,
    model: str = DEFAULT_MODEL,
    api_key: str | None = None,
) -> tuple[float, str]:
    key = api_key or os.environ.get("VISION_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("Set VISION_API_KEY or OPENAI_API_KEY to run vision_judge.")

    content: list[dict] = [{"type": "text", "text": PROMPT}]
    for name in ("desktop.png", "mobile.png"):
        img = screenshots_dir / name
        if img.is_file():
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{encode_image(img)}"},
                }
            )
    if len(content) == 1:
        raise FileNotFoundError(f"No desktop.png or mobile.png found in {screenshots_dir}")

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.2,
            "max_tokens": 200,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    reply = body["choices"][0]["message"]["content"]
    return parse_judge_response(reply)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score run screenshots out of 10 using a vision model.")
    parser.add_argument("--screenshots", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--api-url", default=os.environ.get("VISION_API_URL", DEFAULT_API_URL))
    parser.add_argument("--model", default=os.environ.get("VISION_MODEL", DEFAULT_MODEL))
    args = parser.parse_args(argv)

    score, critique = judge_screenshots(args.screenshots, api_url=args.api_url, model=args.model)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    report["visual_score"] = score
    report["visual_critique"] = critique
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{args.report.stem}: visual_score={score}/10 — {critique}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
