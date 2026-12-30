"""Unified local AI client supporting Ollama, LM Studio / OpenAI-compatible servers, and offline mode."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class OllamaSettings(BaseSettings):
    """Configuration for local AI runtime (Ollama or OpenAI-compatible local server)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    provider: str = "ollama"  # "ollama" | "openai_compatible" | "offline"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_sec: float = 90.0
    api_key: str = ""


# Reasoning models may think for minutes before a short answer
MAX_REPLY_TOKENS = 900
_NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

_THOUGHT_RE = re.compile(r"<(?:thought|think)>.*?</(?:thought|think)>", re.DOTALL | re.IGNORECASE)


def strip_thought_tags(text: str) -> str:
    """Remove <thought>...</thought> or <think>...</think> blocks emitted by reasoning models."""
    cleaned = _THOUGHT_RE.sub("", text or "")
    return cleaned.strip()


class AIProviderConfig(BaseModel):
    """Persistable runtime AI connection config editable from Settings UI."""

    provider: str = Field(default="ollama", pattern="^(ollama|openai_compatible|offline)$")
    base_url: str = "http://localhost:11434"
    model: str = "qwen2.5:7b"
    api_key: str = ""


class OllamaHealth(BaseModel):
    """Non-throwing health snapshot returned by OllamaClient.health()."""

    available: bool
    provider: str = "ollama"
    base_url: str
    model: str
    model_installed: bool = False
    installed_models: list[str] = Field(default_factory=list)
    error: str | None = None
    # Set only when `error` is our own Turkish sentence and not one from the connection
    error_en: str | None = None


def load_ai_config(path: Path | str) -> AIProviderConfig | None:
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return AIProviderConfig.model_validate_json(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_ai_config(path: Path | str, cfg: AIProviderConfig) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return p


class OllamaClient:
    """Async client supporting Ollama (/api/chat) and OpenAI-compatible (/v1/chat/completions)."""

    def __init__(
        self,
        settings: OllamaSettings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or OllamaSettings()
        self._transport = transport
        self.provider = self.settings.provider
        self.base_url = self.settings.ollama_base_url.rstrip("/")
        self.model = self.settings.ollama_model
        self.api_key = self.settings.api_key

    def current_config(self) -> AIProviderConfig:
        return AIProviderConfig(
            provider=self.provider,
            base_url=self.base_url,
            model=self.model,
            api_key=self.api_key,
        )

    def reconfigure(self, cfg: AIProviderConfig) -> None:
        self.api_key = self._key_for(cfg)
        self.provider = cfg.provider
        self.base_url = cfg.base_url.rstrip("/")
        self.model = cfg.model

    def _key_for(self, cfg: AIProviderConfig) -> str:
        """An empty key means the saved one, but never send it to another server."""
        same_server = cfg.base_url.rstrip("/") == self.base_url and cfg.provider == self.provider
        return cfg.api_key or (self.api_key if same_server else "")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def probe(self, cfg: AIProviderConfig | None = None) -> OllamaHealth:
        """Probe current or candidate local AI endpoint without raising."""
        provider = cfg.provider if cfg else self.provider
        base_url = (cfg.base_url if cfg else self.base_url).rstrip("/")
        model = cfg.model if cfg else self.model
        api_key = self._key_for(cfg) if cfg else self.api_key

        if provider == "offline":
            return OllamaHealth(
                available=False,
                provider="offline",
                base_url=base_url,
                model="deterministic-offline",
                error="Manuel çevrimdışı deterministik mod seçili.",
                error_en="Manual offline deterministic mode is selected.",
            )

        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            async with httpx.AsyncClient(timeout=3.0, transport=self._transport) as client:
                if provider == "openai_compatible":
                    url = base_url if base_url.endswith("/models") else f"{base_url}/models"
                    resp = await client.get(url, headers=headers)
                    resp.raise_for_status()
                    payload = resp.json()
                    raw_models = payload.get("data", []) if isinstance(payload, dict) else []
                    installed = [
                        str(m.get("id", ""))
                        for m in raw_models
                        if isinstance(m, dict) and m.get("id")
                    ]
                else:
                    resp = await client.get(f"{base_url}/api/tags", headers=headers)
                    resp.raise_for_status()
                    payload = resp.json()
                    raw_models = payload.get("models", []) if isinstance(payload, dict) else []
                    installed = [
                        str(m.get("name", ""))
                        for m in raw_models
                        if isinstance(m, dict) and m.get("name")
                    ]
        except Exception as exc:
            return OllamaHealth(
                available=False,
                provider=provider,
                base_url=base_url,
                model=model,
                error=str(exc),
            )

        model_installed = any(
            # Either side may name the quantisation: "gemma" and "gemma:Q8" are the same model
            m == model or m.startswith(f"{model}:") or model.startswith(f"{m}:")
            for m in installed
        ) or (bool(installed) and not model)

        return OllamaHealth(
            available=True,
            provider=provider,
            base_url=base_url,
            model=model,
            model_installed=model_installed,
            installed_models=installed,
        )

    async def health(self) -> OllamaHealth:
        return await self.probe(None)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Send a chat completion request normalized to Ollama's {message: {content, tool_calls}}."""
        if self.provider == "openai_compatible":
            oai_messages: list[dict[str, Any]] = []
            for m in messages:
                role = m.get("role", "user")
                if role == "assistant" and m.get("tool_calls"):
                    oai_tcs = []
                    for i, tc in enumerate(m["tool_calls"]):
                        fn = tc.get("function", {})
                        args = fn.get("arguments", {})
                        oai_tcs.append(
                            {
                                "id": tc.get("id", f"call_{i}"),
                                "type": "function",
                                "function": {
                                    "name": fn.get("name", ""),
                                    "arguments": (
                                        args if isinstance(args, str) else json.dumps(args)
                                    ),
                                },
                            }
                        )
                    oai_messages.append(
                        {"role": "assistant", "content": m.get("content") or None, "tool_calls": oai_tcs}
                    )
                elif role == "tool":
                    oai_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": m.get("tool_call_id", "call_0"),
                            "content": m.get("content", ""),
                        }
                    )
                else:
                    oai_messages.append({"role": role, "content": m.get("content", "")})

            body: dict[str, Any] = {
                "model": self.model,
                "messages": oai_messages,
                "temperature": temperature,
                "max_tokens": MAX_REPLY_TOKENS,
            }
            if tools:
                body["tools"] = tools

            url = f"{self.base_url}/chat/completions"
            async with httpx.AsyncClient(
                timeout=self.settings.ollama_timeout_sec, transport=self._transport
            ) as client:
                resp = await client.post(url, json={**body, **_NO_THINKING}, headers=self._headers())
                if resp.status_code in (400, 422):  # a server that does not know the extra field
                    resp = await client.post(url, json=body, headers=self._headers())
                resp.raise_for_status()
                data = resp.json()

            msg = ((data.get("choices") or [{}])[0]).get("message", {}) or {}
            norm_tcs = []
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function", {}) or {}
                raw_args = fn.get("arguments", "{}")
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed_args = {}
                norm_tcs.append(
                    {
                        "id": tc.get("id", "call_0"),
                        "function": {"name": fn.get("name", ""), "arguments": parsed_args},
                    }
                )
            raw_content = msg.get("content") or ""
            if isinstance(raw_content, list):
                raw_content = " ".join(
                    str(part.get("text", "")) if isinstance(part, dict) else str(part)
                    for part in raw_content
                )
            content = strip_thought_tags(str(raw_content))
            return {"message": {"content": content, "tool_calls": norm_tcs}}

        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if tools:
            body["tools"] = tools

        async with httpx.AsyncClient(
            timeout=self.settings.ollama_timeout_sec, transport=self._transport
        ) as client:
            resp = await client.post(f"{self.base_url}/api/chat", json=body, headers=self._headers())
            resp.raise_for_status()
            with_resp = dict(resp.json())
        msg = with_resp.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            msg["content"] = strip_thought_tags(msg["content"])
        return with_resp
