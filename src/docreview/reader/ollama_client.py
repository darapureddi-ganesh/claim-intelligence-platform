"""Minimal Ollama /api/chat client. The model gets no tools; its reply is data only.
Errors carry a code and Ollama's own message, never document text."""

from __future__ import annotations

import httpx


class OllamaError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code  # out_of_memory | context_full | ollama_error | ollama_unreachable


def chat(*, model: str, system: str, user: str, image_b64: str, schema: dict,
         url: str = "http://localhost:11434", num_ctx: int = 4096, timeout_s: float = 180) -> str:
    """One call, temperature 0, reply constrained to the JSON schema. Returns the raw JSON text."""
    body = {
        "model": model,
        "stream": False,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user, "images": [image_b64]}],
        "format": schema,
        "options": {"temperature": 0, "num_ctx": num_ctx},
    }
    try:
        r = httpx.post(f"{url}/api/chat", json=body, timeout=timeout_s)
    except httpx.HTTPError as e:
        raise OllamaError("ollama_unreachable", type(e).__name__) from None
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or "error" in data:
        msg = str(data.get("error", r.status_code))
        raise OllamaError("out_of_memory" if "memory" in msg.lower() else "ollama_error", msg[:200])
    if data.get("done_reason") == "length":
        raise OllamaError("context_full", f"num_ctx={num_ctx}")
    return data["message"]["content"]
