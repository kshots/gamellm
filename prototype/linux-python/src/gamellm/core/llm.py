"""Minimal client for a local vision-language model served by Ollama.

Uses Ollama's native ``/api/chat`` (images as base64, tool calling, and
per-request timing stats, which the benchmarks need).
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

DEFAULT_HOST = "http://127.0.0.1:11434"


@dataclass
class ChatResult:
    content: str
    tool_calls: list[dict[str, Any]]
    thinking: str
    wall_s: float
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def prompt_tokens(self) -> int:
        return self.stats.get("prompt_eval_count", 0)

    @property
    def output_tokens(self) -> int:
        return self.stats.get("eval_count", 0)

    @property
    def prefill_s(self) -> float:
        return self.stats.get("prompt_eval_duration", 0) / 1e9

    @property
    def decode_s(self) -> float:
        return self.stats.get("eval_duration", 0) / 1e9

    @property
    def load_s(self) -> float:
        return self.stats.get("load_duration", 0) / 1e9

    def summary(self) -> str:
        tps = self.output_tokens / self.decode_s if self.decode_s else 0
        return (f"wall={self.wall_s:.2f}s load={self.load_s:.2f}s "
                f"prefill={self.prefill_s:.2f}s ({self.prompt_tokens} tok) "
                f"decode={self.decode_s:.2f}s ({self.output_tokens} tok, {tps:.1f} tok/s)")


class VLM:
    def __init__(self, model: str, host: str = DEFAULT_HOST, think: bool = False,
                 keep_alive: str = "30m", num_ctx: int = 16384, timeout: float = 300.0,
                 options: dict[str, Any] | None = None):
        self.model, self.think, self.keep_alive = model, think, keep_alive
        self.options = {"num_ctx": num_ctx, **(options or {})}
        self.http = httpx.Client(base_url=host, timeout=timeout)

    @staticmethod
    def user(text: str, images: list[bytes] | None = None) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "user", "content": text}
        if images:
            msg["images"] = [base64.b64encode(i).decode() for i in images]
        return msg

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
             fmt: dict[str, Any] | str | None = None, **opts: Any) -> ChatResult:
        body: dict[str, Any] = {
            "model": self.model, "messages": messages, "stream": False,
            "think": self.think, "keep_alive": self.keep_alive,
            "options": {**self.options, **opts},
        }
        if tools:
            body["tools"] = tools
        if fmt:
            body["format"] = fmt
        t0 = time.monotonic()
        r = self.http.post("/api/chat", json=body)
        wall = time.monotonic() - t0
        r.raise_for_status()
        data = r.json()
        msg = data.get("message", {})
        return ChatResult(
            content=msg.get("content", ""),
            tool_calls=msg.get("tool_calls") or [],
            thinking=msg.get("thinking", ""),
            wall_s=wall,
            stats={k: v for k, v in data.items() if k.endswith(("_count", "_duration"))},
        )

    def ask(self, prompt: str, images: list[bytes] | None = None, system: str | None = None,
            **opts: Any) -> ChatResult:
        msgs = ([{"role": "system", "content": system}] if system else []) + [self.user(prompt, images)]
        return self.chat(msgs, **opts)

    def unload(self) -> None:
        self.http.post("/api/generate", json={"model": self.model, "keep_alive": 0})

    def loaded(self) -> list[dict[str, Any]]:
        """Models currently resident and their VRAM split (``/api/ps``)."""
        return self.http.get("/api/ps").json().get("models", [])
