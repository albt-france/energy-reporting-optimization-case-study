"""Optional LLM client for the monthly commentary (prompt engineering demo). Nothing else in the repo calls an LLM.

Configuration (.env or environment, never committed):
    LLM_PROVIDER=anthropic          # the only provider implemented here
    LLM_API_KEY=...                 # empty -> no call, the commentary stays on its templates
    LLM_MODEL=claude-opus-5-5       # optional

Without a key, complete() returns None and the pipeline uses the template commentary (what is published).
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env():
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def available() -> bool:
    _load_env()
    return bool(os.environ.get("LLM_API_KEY")) and os.environ.get("LLM_PROVIDER", "anthropic") == "anthropic"


def complete(system: str, prompt: str) -> str | None:
    """One prompt in, plain text out. Returns None when no key is set, the SDK is missing or the call fails."""
    if not available():
        return None
    try:
        import anthropic
    except ImportError:
        print("LLM SDK not installed (pip install anthropic): template commentary kept")
        return None
    client = anthropic.Anthropic(api_key=os.environ["LLM_API_KEY"])
    try:
        msg = client.beta.messages.create(
            model=os.environ.get("LLM_MODEL", "claude-opus-5-5"),
            max_tokens=2000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIStatusError as e:
        print("LLM call failed:", e.status_code)
        return None
    except anthropic.APIConnectionError:
        print("LLM call failed: connection error")
        return None
    if msg.stop_reason == "refusal":
        return None
    return "".join(b.text for b in msg.content if b.type == "text").strip() or None
