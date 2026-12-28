"""Upstage Solar chat completions."""

import os

import httpx

URL = "https://api.upstage.ai/v1/chat/completions"
DEFAULT_MODEL = "solar-pro-4"


class SolarError(RuntimeError):
    pass


def model_name() -> str:
    return os.environ.get("UPSTAGE_MODEL") or DEFAULT_MODEL


def chat(messages: list[dict], tools: list[dict] | None = None) -> dict:
    key = os.environ.get("UPSTAGE_API_KEY")
    if not key:
        raise SolarError("UPSTAGE_API_KEY 환경 변수가 없습니다. docs/AGENT.md를 확인하세요.")
    body = {"model": model_name(), "messages": messages, "temperature": 0}
    if tools:
        body["tools"] = tools
    try:
        response = httpx.post(URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=120)
    except httpx.TransportError as exc:
        raise SolarError(f"Upstage에 연결하지 못했습니다: {type(exc).__name__}") from exc
    if response.is_error:
        raise SolarError(f"Upstage 오류 {response.status_code}: {response.text[:300]}")
    return response.json()["choices"][0]["message"]
