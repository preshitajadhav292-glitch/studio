"""
Project Studio API — OpenRouter-backed prompt improvement.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
MODELS_URL = f"{OPENROUTER_BASE}/models"
CHAT_URL = f"{OPENROUTER_BASE}/chat/completions"
AUTO_MODEL_ID = "openrouter/free"

MAX_PROMPT_CHARS = 8000
CACHE_DURATION_SECONDS = 300  # 5 minutes — brief cache only

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5500",
    "http://127.0.0.1:5500",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:8765",
    "http://127.0.0.1:8765",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]

extra_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
CORS_ORIGINS = list(dict.fromkeys([*DEFAULT_CORS_ORIGINS, *extra_origins]))

app = FastAPI(
    title="Project Studio API",
    description="AI-powered prompt improvement via OpenRouter",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)

MODEL_CACHE: dict[str, Any] = {
    "timestamp": 0.0,
    "models": [],
    "id_set": set(),
}


class ImproveRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=MAX_PROMPT_CHARS)
    model_id: Optional[str] = Field(default=None, max_length=200)
    auto_select: bool = False
    depth: str = Field(default="balanced", pattern="^(quick|balanced|deep)$")

    @field_validator("prompt")
    @classmethod
    def strip_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Prompt cannot be empty.")
        return cleaned


def _is_zero_price(value: Any) -> bool:
    if value is None:
        return False
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return str(value).strip() in {"0", "0.0"}


def _is_free_model(model: dict[str, Any]) -> bool:
    model_id = str(model.get("id") or "")
    if model_id.endswith(":free"):
        return True
    pricing = model.get("pricing") or {}
    return _is_zero_price(pricing.get("prompt")) and _is_zero_price(
        pricing.get("completion")
    )


def _supports_text_output(model: dict[str, Any]) -> bool:
    architecture = model.get("architecture") or {}
    modalities = architecture.get("output_modalities")
    if not modalities:
        modality = str(architecture.get("modality") or "")
        return "->text" in modality or modality.endswith("text") or not modality
    return "text" in modalities


def _normalize_model(model: dict[str, Any]) -> dict[str, Any]:
    model_id = str(model.get("id") or "")
    pricing = model.get("pricing") or {}
    free = _is_free_model(model)
    return {
        "id": model_id,
        "name": model.get("name") or model_id,
        "provider": model_id.split("/")[0] if "/" in model_id else "unknown",
        "description": (model.get("description") or "")[:280],
        "context_length": model.get("context_length"),
        "free": free,
        "pricing": {
            "prompt": pricing.get("prompt"),
            "completion": pricing.get("completion"),
        },
    }


def _require_api_key() -> str:
    if not OPENROUTER_API_KEY:
        raise HTTPException(
            status_code=503,
            detail=(
                "OpenRouter API key is not configured. "
                "Set OPENROUTER_API_KEY in backend/.env and restart the server."
            ),
        )
    return OPENROUTER_API_KEY


def _openrouter_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": os.getenv("OPENROUTER_SITE_URL", "http://localhost:8000"),
        "X-Title": os.getenv("OPENROUTER_APP_NAME", "Project Studio"),
    }


def _fetch_models_from_openrouter() -> list[dict[str, Any]]:
    headers: dict[str, str] = {}
    if OPENROUTER_API_KEY:
        headers["Authorization"] = f"Bearer {OPENROUTER_API_KEY}"

    with httpx.Client(timeout=25.0) as client:
        response = client.get(
            MODELS_URL,
            params={"limit": 500, "output_modalities": "text"},
            headers=headers,
        )
        response.raise_for_status()
        payload = response.json()

    raw_models = payload.get("data") or []
    normalized: list[dict[str, Any]] = []

    for model in raw_models:
        model_id = str(model.get("id") or "").strip()
        if not model_id:
            continue
        if not _supports_text_output(model):
            continue
        normalized.append(_normalize_model(model))

    normalized.sort(
        key=lambda item: (
            0 if item["free"] else 1,
            item["name"].lower(),
        )
    )
    return normalized


def get_catalogue(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    now = time.time()
    if (
        not force_refresh
        and MODEL_CACHE["models"]
        and now - MODEL_CACHE["timestamp"] < CACHE_DURATION_SECONDS
    ):
        return MODEL_CACHE["models"]

    try:
        models = _fetch_models_from_openrouter()
    except httpx.HTTPError as exc:
        if MODEL_CACHE["models"]:
            return MODEL_CACHE["models"]
        raise HTTPException(
            status_code=502,
            detail="Could not retrieve models from OpenRouter.",
        ) from exc

    MODEL_CACHE["models"] = models
    MODEL_CACHE["timestamp"] = now
    MODEL_CACHE["id_set"] = {item["id"] for item in models}
    return models


def build_system_instruction(depth: str) -> str:
    depth_guide = {
        "quick": (
            "Make a concise improvement. Fix clarity and ambiguity. "
            "Do not expand into a long blueprint."
        ),
        "balanced": (
            "Add useful structure: objective, context, requirements, "
            "constraints, and expected output format. Keep it practical."
        ),
        "deep": (
            "Produce a comprehensive, well-structured prompt with clear sections "
            "for goals, context, requirements, constraints, edge cases, and "
            "output format. Stay faithful to the user's idea."
        ),
    }.get(depth, "")

    return (
        "You are an expert prompt engineer for AI coding assistants "
        "(ChatGPT, Claude, Cursor, and similar tools).\n\n"
        "Rewrite the user's draft into a stronger prompt that improves:\n"
        "- Clarity and specificity\n"
        "- Context and background\n"
        "- Objective and expected outcome\n"
        "- Constraints and requirements\n"
        "- Output format\n"
        "- Relevant examples when helpful\n"
        "- Missing details that reduce ambiguity\n\n"
        "Rules:\n"
        "- Preserve the user's original intent.\n"
        "- Do not invent facts about their project.\n"
        "- Do not unnecessarily expand simple prompts.\n"
        "- Return ONLY the improved prompt text.\n"
        "- Do not wrap the result in markdown fences unless the prompt itself needs them.\n"
        "- Do not include commentary, preamble, or explanations.\n\n"
        f"Depth mode: {depth}. {depth_guide}"
    )


def map_openrouter_error(status_code: int, body: dict[str, Any] | str) -> tuple[int, str]:
    message = ""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        elif error:
            message = str(error)
        else:
            message = str(body.get("message") or "")

    lowered = message.lower()

    if status_code == 401:
        return 502, "OpenRouter rejected the API key. Check OPENROUTER_API_KEY."
    if status_code == 402:
        return 402, "Insufficient OpenRouter credits for this model."
    if status_code == 404 or "not found" in lowered or "unavailable" in lowered:
        return 400, "Selected model is unavailable. Try Auto Select or another model."
    if status_code == 429:
        return 429, "Rate limit reached. Wait a moment and try again, or switch models."
    if status_code >= 500:
        return 502, "OpenRouter provider error. Try again or choose a different model."
    if message:
        return 400, message[:240]
    return 502, "Failed to improve prompt via OpenRouter."


@app.get("/")
def home() -> dict[str, Any]:
    return {
        "status": "running",
        "message": "Project Studio backend is working!",
        "openrouter_configured": bool(OPENROUTER_API_KEY),
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "openrouter_configured": bool(OPENROUTER_API_KEY),
        "models_cached": len(MODEL_CACHE["models"]),
    }


@app.get("/api/models")
def get_models() -> dict[str, Any]:
    models = get_catalogue()
    free_count = sum(1 for model in models if model.get("free"))
    return {
        "models": models,
        "meta": {
            "count": len(models),
            "free_count": free_count,
            "auto_model_id": AUTO_MODEL_ID,
            "cache_ttl_seconds": CACHE_DURATION_SECONDS,
            "note": (
                "Auto Select uses OpenRouter's free router (openrouter/free). "
                "Free-model availability, rate limits, and capabilities may vary."
            ),
        },
    }


@app.post("/api/improve")
def improve_prompt(payload: ImproveRequest) -> dict[str, Any]:
    api_key = _require_api_key()
    catalogue = get_catalogue()
    known_ids = MODEL_CACHE["id_set"] or {item["id"] for item in catalogue}

    auto_select = payload.auto_select or not payload.model_id or payload.model_id in {
        "auto",
        AUTO_MODEL_ID,
        "openrouter/auto",
    }

    if auto_select:
        selected_model_id = AUTO_MODEL_ID
    else:
        selected_model_id = str(payload.model_id).strip()
        if selected_model_id not in known_ids:
            # Soft refresh once in case the catalogue changed
            catalogue = get_catalogue(force_refresh=True)
            known_ids = MODEL_CACHE["id_set"]
            if selected_model_id not in known_ids:
                raise HTTPException(
                    status_code=400,
                    detail="Unknown model_id. Refresh the model list and try again.",
                )

        selected_meta = next(
            (item for item in catalogue if item["id"] == selected_model_id),
            None,
        )
        if selected_meta and not selected_meta.get("free"):
            # Allowed, but frontend should already warn about paid models.
            pass

    body = {
        "model": selected_model_id,
        "messages": [
            {"role": "system", "content": build_system_instruction(payload.depth)},
            {
                "role": "user",
                "content": (
                    "Improve the following prompt.\n\n"
                    f"{payload.prompt}"
                ),
            },
        ],
        "temperature": 0.4,
    }

    try:
        with httpx.Client(timeout=90.0) as client:
            response = client.post(
                CHAT_URL,
                headers=_openrouter_headers(api_key),
                json=body,
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail="OpenRouter request timed out. Try again.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="Could not reach OpenRouter.",
        ) from exc

    try:
        data = response.json()
    except ValueError:
        data = {"raw": response.text[:400]}

    if response.status_code >= 400:
        mapped_status, mapped_detail = map_openrouter_error(response.status_code, data)
        raise HTTPException(status_code=mapped_status, detail=mapped_detail)

    choices = data.get("choices") or []
    if not choices:
        raise HTTPException(
            status_code=502,
            detail="OpenRouter returned an empty response.",
        )

    message = choices[0].get("message") or {}
    improved = (message.get("content") or "").strip()
    if not improved:
        raise HTTPException(
            status_code=502,
            detail="OpenRouter returned empty improved prompt text.",
        )

    used_model = data.get("model") or selected_model_id
    usage = data.get("usage") or {}

    return {
        "improved_prompt": improved,
        "model_id": used_model,
        "requested_model_id": selected_model_id,
        "auto_select": auto_select,
        "depth": payload.depth,
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        },
    }
