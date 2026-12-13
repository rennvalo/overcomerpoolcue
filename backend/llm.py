"""
LLM client for the article generator and moderator.

Uses Ollama Cloud (https://ollama.com/api/chat) with up to three API keys,
falling back to an optional custom endpoint (LLM_ENDPOINT). With
LLM_PROVIDER=local or custom, the endpoint is tried first instead.
"""

import os
import re
from typing import Optional

import httpx

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
OLLAMA_URL = os.getenv("OLLAMA_URL", "https://ollama.com/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma4:31b")
OLLAMA_API_KEYS = [
    k for k in (
        os.getenv("OLLAMA_API_KEY"),
        os.getenv("OLLAMA_API_KEY2"),
        os.getenv("OLLAMA_API_KEY3"),
    ) if k
]
LLM_ENDPOINT = os.getenv("LLM_ENDPOINT", "")
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "600"))

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def clean_response(text: str) -> str:
    """Strip reasoning blocks and a wrapping code fence from model output."""
    text = _THINK_RE.sub("", text).strip()
    fence = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    return text


async def _call_ollama(
    api_key: str, prompt: str, system: Optional[str], temperature: float,
    max_tokens: int, json_mode: bool,
) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    if json_mode:
        payload["format"] = "json"
    async with httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS) as client:
        resp = await client.post(
            OLLAMA_URL,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
        )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    content = (resp.json().get("message") or {}).get("content", "")
    if not content.strip():
        raise RuntimeError("empty content")
    return content


async def _try_ollama(prompt, system, temperature, max_tokens, json_mode) -> Optional[str]:
    if not OLLAMA_API_KEYS:
        print("   ⚠️  No OLLAMA_API_KEY configured")
        return None
    for idx, key in enumerate(OLLAMA_API_KEYS, 1):
        try:
            print(f"   🔑 Ollama key #{idx} + {OLLAMA_MODEL}")
            text = await _call_ollama(key, prompt, system, temperature, max_tokens, json_mode)
            print(f"   ✅ Ollama key #{idx} responded")
            return text
        except Exception as e:  # network error, rate limit, bad key: try the next key
            print(f"   ⚠️  Ollama key #{idx} failed: {type(e).__name__}: {str(e)[:200]}")
    return None


async def _try_endpoint(prompt: str, system: Optional[str]) -> Optional[str]:
    if not LLM_ENDPOINT:
        return None
    full_prompt = f"{system}\n\n{prompt}" if system else prompt
    try:
        print("   🔄 Trying LLM_ENDPOINT")
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                LLM_ENDPOINT,
                json={"prompt": full_prompt, "system": system or "", "text": prompt},
            )
        if resp.status_code != 200:
            print(f"   ⚠️  LLM_ENDPOINT returned HTTP {resp.status_code}")
            return None
        try:
            data = resp.json()
        except ValueError:
            return resp.text or None
        if isinstance(data, str):
            return data or None
        first_choice = (data.get("choices") or [{}])[0]
        return (
            data.get("response") or data.get("text") or data.get("content")
            or data.get("output") or data.get("completion")
            or first_choice.get("text")
            or (first_choice.get("message") or {}).get("content")
        )
    except Exception as e:
        print(f"   ⚠️  LLM_ENDPOINT failed: {type(e).__name__}: {str(e)[:200]}")
        return None


async def generate(
    prompt: str,
    system: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 6000,
    json_mode: bool = False,
) -> Optional[str]:
    """Return the model's reply, or None if every provider failed."""
    if LLM_PROVIDER in ("local", "custom"):
        order = (lambda: _try_endpoint(prompt, system),
                 lambda: _try_ollama(prompt, system, temperature, max_tokens, json_mode))
    else:  # "ollama" (default); any other value, such as a leftover "Gemini", also means Ollama
        order = (lambda: _try_ollama(prompt, system, temperature, max_tokens, json_mode),
                 lambda: _try_endpoint(prompt, system))
    for attempt in order:
        text = await attempt()
        if text:
            return clean_response(text)
    return None
