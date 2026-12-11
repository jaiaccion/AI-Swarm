"""LLM gateway: provider adapters (Groq, Gemini, Ollama), token metering, daily budgets."""
import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy import func, select

from app.config import settings
from app.core import audit
from app.db.base import SessionLocal, utcnow
from app.models import LLMUsage, SettingKV

log = logging.getLogger("llm")
PROVIDERS = ("groq", "gemini", "ollama", "anthropic", "openai")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(Exception):
    status_code = 502


class BudgetExceeded(LLMError):
    status_code = 429


class ProviderNotConfigured(LLMError):
    status_code = 400


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    provider: str
    model: str
    latency_ms: int


_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10))
    return _client


def default_model(provider: str) -> str:
    return {"groq": settings.groq_model, "gemini": settings.gemini_model, "ollama": settings.ollama_model,
            "anthropic": settings.anthropic_model, "openai": settings.openai_model}[provider]


def is_configured(provider: str) -> bool:
    return {"groq": settings.groq_configured, "gemini": settings.gemini_configured, "ollama": True,
            "anthropic": settings.anthropic_configured, "openai": settings.openai_configured}.get(provider, False)


async def get_budgets() -> dict:
    budgets = {"groq": settings.groq_daily_token_budget, "gemini": settings.gemini_daily_token_budget,
               "anthropic": settings.anthropic_daily_token_budget, "openai": settings.openai_daily_token_budget}
    async with SessionLocal() as s:
        row = await s.get(SettingKV, "budgets")
        if row:
            budgets.update({k: int(v) for k, v in row.value.items() if k in budgets})
    return budgets


async def used_today(provider: str) -> int:
    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    async with SessionLocal() as s:
        q = select(func.coalesce(func.sum(LLMUsage.total_tokens), 0)).where(
            LLMUsage.provider == provider, LLMUsage.ts >= start)
        return int((await s.execute(q)).scalar() or 0)


async def check_budget(provider: str) -> None:
    if provider == "ollama":
        return
    budget = (await get_budgets()).get(provider, 0)
    used = await used_today(provider)
    if budget and used >= budget:
        raise BudgetExceeded(f"Daily token budget for {provider} exceeded ({used} of {budget} tokens used). "
                             "Raise it in Settings or choose another provider.")


def _retry_wait(r, attempt: int) -> float:
    import re
    try:
        return min(float(r.headers["retry-after"]) + 0.5, 10)
    except (KeyError, ValueError):
        pass
    m = re.search(r"try again in ([\d.]+)s", r.text)
    return min(float(m[1]) + 0.5, 10) if m else 2 * (attempt + 1)


async def _post(url, *, headers=None, json=None, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            r = await _http().post(url, headers=headers, json=json)
        except httpx.HTTPError as exc:
            last = LLMError(f"Provider unreachable: {type(exc).__name__}")
            await asyncio.sleep(1 + attempt)
            continue
        if r.status_code in (429, 500, 502, 503) and attempt < retries:
            await asyncio.sleep(_retry_wait(r, attempt))
            last = LLMError(f"Provider error {r.status_code}")
            continue
        if r.status_code >= 400:
            msg = r.text[:300]
            for key in (settings.groq_api_key, settings.gemini_api_key, settings.anthropic_api_key, settings.openai_api_key):
                msg = msg.replace(key or "\0", "***")
            raise LLMError(f"Provider error {r.status_code}: {msg}")
        return r.json()
    raise last or LLMError("Provider call failed")


async def _groq(model, system, user, json_mode, temperature, max_tokens):
    body = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    d = await _post(GROQ_URL, headers={"Authorization": f"Bearer {settings.groq_api_key}"}, json=body)
    u = d.get("usage", {})
    return d["choices"][0]["message"]["content"] or "", u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


async def _gemini(model, system, user, json_mode, temperature, max_tokens):
    cfg = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": cfg}
    d = await _post(GEMINI_URL.format(model=model), headers={"x-goog-api-key": settings.gemini_api_key}, json=body)
    try:
        text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise LLMError("Gemini returned no content (possibly blocked)")
    u = d.get("usageMetadata", {})
    return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)


async def _anthropic(model, system, user, json_mode, temperature, max_tokens):
    if json_mode:
        system += "\n\nReturn only a single valid JSON object, with no markdown fences and no text outside it."
    body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": user}]}
    d = await _post(ANTHROPIC_URL, headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01"},
                    json=body)
    text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
    u = d.get("usage", {})
    return text, u.get("input_tokens", 0), u.get("output_tokens", 0)


async def _openai(model, system, user, json_mode, temperature, max_tokens):
    # gpt-5 / o-series: max_completion_tokens (reasoning tokens count against it) and fixed temperature
    reasoning = model.startswith(("gpt-5", "o1", "o3", "o4"))
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if reasoning:
        body["max_completion_tokens"] = max_tokens * 3
    else:
        body["max_tokens"], body["temperature"] = max_tokens, temperature
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if settings.azure_openai_endpoint.strip():
        base = settings.azure_openai_endpoint.strip().rstrip("/")
        url = f"{base}/openai/deployments/{model}/chat/completions?api-version={settings.azure_openai_api_version}"
        d = await _post(url, headers={"api-key": settings.openai_api_key}, json=body)
    else:
        d = await _post(OPENAI_URL, headers={"Authorization": f"Bearer {settings.openai_api_key}"}, json=body)
    u = d.get("usage", {})
    return d["choices"][0]["message"].get("content") or "", u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


async def _ollama(model, system, user, json_mode, temperature, max_tokens):
    body = {"model": model, "stream": False, "options": {"temperature": temperature, "num_predict": max_tokens},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["format"] = "json"
    d = await _post(settings.ollama_base_url.rstrip("/") + "/api/chat", json=body, retries=0)
    return d.get("message", {}).get("content", ""), d.get("prompt_eval_count", 0), d.get("eval_count", 0)


_ADAPTERS = {"groq": _groq, "gemini": _gemini, "ollama": _ollama, "anthropic": _anthropic, "openai": _openai}


async def _local_fallback() -> str | None:
    tags = await _ollama_tags()
    if not tags:
        return None
    for want in ("qwen2.5", "llama3.2"):
        if any(t == want or t.split(":")[0] == want for t in tags):
            return want
    return None


async def chat(provider: str, model: str | None, system: str, user: str, *, json_mode: bool = False,
               temperature: float = 0.1, max_tokens: int = 2000, run_id: str | None = None,
               step_id: str | None = None, agent: str | None = None, actor: str = "system") -> LLMResult:
    """One completion. Enforces configuration + daily budget, meters tokens, audits the call (no content)."""
    if provider not in PROVIDERS:
        raise LLMError(f"Unknown provider '{provider}'")
    if not is_configured(provider):
        raise ProviderNotConfigured(f"Provider '{provider}' is not configured (missing API key in .env)")
    model = model or default_model(provider)
    t0 = time.monotonic()
    try:
        await check_budget(provider)
        text, pt, ct = await _ADAPTERS[provider](model, system, user, json_mode, temperature, max_tokens)
    except LLMError as exc:
        # rate limit / daily budget on a cloud model: fall back to a local Ollama model so work keeps going
        if provider == "ollama" or not (isinstance(exc, BudgetExceeded) or "429" in str(exc)):
            raise
        fb = await _local_fallback()
        if not fb:
            raise
        log.warning("%s rate-limited (%s); falling back to local %s", provider, str(exc)[:60], fb)
        await audit.record(actor, "llm.fallback", "llm", run_id, {"from": provider, "to": f"ollama/{fb}", "agent": agent})
        provider, model = "ollama", fb
        text, pt, ct = await _ADAPTERS[provider](model, system, user, json_mode, temperature, max_tokens)
    if not pt and not ct:  # provider gave no usage: estimate
        pt, ct = (len(system) + len(user)) // 4, len(text) // 4
    res = LLMResult(text, pt, ct, pt + ct, provider, model, int((time.monotonic() - t0) * 1000))
    async with SessionLocal() as s, s.begin():
        s.add(LLMUsage(provider=provider, model=model, prompt_tokens=pt, completion_tokens=ct,
                       total_tokens=pt + ct, run_id=run_id, step_id=step_id, agent_key=agent))
    await audit.record(actor, "llm.call", "run" if run_id else "llm", run_id,
                       {"provider": provider, "model": model, "tokens": pt + ct, "agent": agent})
    return res


MODEL_OPTIONS = [
    {"id": "groq", "label": "Groq", "provider": "groq"},
    {"id": "claude", "label": "Claude", "provider": "anthropic"},
    {"id": "codex", "label": "GPT (OpenAI)", "provider": "openai"},
    {"id": "gemini", "label": "Gemini", "provider": "gemini"},
    {"id": "qwen", "label": "Qwen (local)", "provider": "ollama", "model": "qwen2.5"},
    {"id": "llama3.2", "label": "Llama 3.2 (local)", "provider": "ollama", "model": "llama3.2"},
]
MODEL_IDS = [o["id"] for o in MODEL_OPTIONS]


def option_model(opt: dict) -> str:
    return opt.get("model") or default_model(opt["provider"])


def option_for(option_id: str) -> dict | None:
    return next((o for o in MODEL_OPTIONS if o["id"] == option_id), None)


async def get_active_model() -> str | None:
    async with SessionLocal() as s:
        row = await s.get(SettingKV, "active_model")
    mid = (row.value or {}).get("id") if row else None
    return mid if mid in MODEL_IDS else None


async def resolve_model(provider: str | None, model: str | None) -> tuple[str, str]:
    """Explicit provider wins; otherwise the global active model. Raises ProviderNotConfigured if none set."""
    if provider:
        return provider, model or default_model(provider)
    mid = await get_active_model()
    opt = option_for(mid) if mid else None
    if not opt:
        raise ProviderNotConfigured("No global model selected \u2014 choose one in Settings")
    return opt["provider"], option_model(opt)


async def _ollama_tags() -> set[str] | None:
    try:
        r = await _http().get(settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=2)
        return {m["name"] for m in r.json().get("models", [])}
    except Exception:  # noqa: BLE001
        return None


async def list_models() -> list[dict]:
    tags = await _ollama_tags()

    def has(model: str) -> bool:
        return bool(tags) and any(t == model or t.split(":")[0] == model or t == f"{model}:latest" for t in tags)

    out = []
    for o in MODEL_OPTIONS:
        model = option_model(o)
        conf = has(model) if o["provider"] == "ollama" else is_configured(o["provider"])
        out.append({"id": o["id"], "label": o["label"], "provider": o["provider"], "model": model, "configured": conf})
    return out


async def ollama_ok() -> bool:
    try:
        r = await _http().get(settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=2)
        return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


async def usage_summary() -> list[dict]:
    budgets = await get_budgets()
    return [{"provider": p, "tokens_today": await used_today(p), "budget": budgets.get(p, 0)} for p in PROVIDERS]
