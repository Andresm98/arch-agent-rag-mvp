"""Prueba modelos de un proveedor OpenAI-compatible y recomienda uno para el agente.

Uso:  python scripts/probe_models.py openai     (usa OPENAI_API_KEY)
      python scripts/probe_models.py nvidia     (usa NVIDIA_API_KEY)
Por modelo: tool calling, JSON válido y latencia (mediana de 3 corridas del paso de planificación).
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import time

from openai import AsyncOpenAI

PROVIDERS = {
    "openai": {
        "base_url": None,
        "key": "OPENAI_API_KEY",
        "token_param": "max_completion_tokens",
        "chat": ["gpt-5.4-nano", "gpt-5.4-mini", "gpt-5-nano", "gpt-5-mini", "gpt-4.1-mini"],
        "embed": ["text-embedding-3-small"],
        "embed_extra": {},
    },
    "nvidia": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "key": "NVIDIA_API_KEY",
        "token_param": "max_tokens",
        "chat": [
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "moonshotai/kimi-k3.1-pro",
        ],
        "embed": ["nvidia/nemotron-3.5-embed-1b"],
        "embed_extra": {"input_type": "query", "truncate": "END"},
    },
}

TOOL = {
    "type": "function",
    "function": {
        "name": "search_kb",
        "description": "Busca evidencia en la base de conocimiento de astrofísica.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
}
PLAN_MSG = [{"role": "user", "content": "¿La tensión de Hubble sigue vigente después de JWST? Busca evidencia."}]
JSON_MSG = [
    {"role": "system", "content": 'Responde SOLO JSON: {"sufficient": bool, "missing": [str]}'},
    {"role": "user", "content": "Evidencia: solo papers de SH0ES. ¿Alcanza para comparar posturas?"},
]


async def probe_chat(client: AsyncOpenAI, model: str, token_param: str) -> dict:
    out: dict = {"model": model}
    try:
        latencies, tools_ok = [], True
        for _ in range(3):
            t0 = time.perf_counter()
            r = await client.chat.completions.create(
                model=model, messages=PLAN_MSG, tools=[TOOL], tool_choice="auto", **{token_param: 2000}
            )
            latencies.append(time.perf_counter() - t0)
            calls = r.choices[0].message.tool_calls or []
            tools_ok &= bool(calls) and calls[0].function.name == "search_kb"
        out["plan_latency_s"] = round(statistics.median(latencies), 1)
        out["tools"] = tools_ok

        r = await client.chat.completions.create(model=model, messages=JSON_MSG, **{token_param: 2000})
        text = r.choices[0].message.content or ""
        json.loads(text[text.find("{") : text.rfind("}") + 1])
        out["json"] = True
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    return out


async def probe_embed(client: AsyncOpenAI, model: str, extra: dict) -> dict:
    try:
        r = await client.embeddings.create(model=model, input=["tensión de Hubble"], dimensions=1024, extra_body=extra)
        return {"model": model, "dims": len(r.data[0].embedding)}
    except Exception as exc:
        return {"model": model, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}


async def main(provider: str) -> None:
    cfg = PROVIDERS[provider]
    client = AsyncOpenAI(api_key=os.environ[cfg["key"]], base_url=cfg["base_url"], timeout=90, max_retries=0)
    chats = await asyncio.gather(*(probe_chat(client, m, cfg["token_param"]) for m in cfg["chat"]))
    embeds = await asyncio.gather(*(probe_embed(client, m, cfg["embed_extra"]) for m in cfg["embed"]))

    print("\n== Chat ==")
    for c in chats:
        print(json.dumps(c, ensure_ascii=False))
    print("\n== Embeddings ==")
    for e in embeds:
        print(json.dumps(e, ensure_ascii=False))

    usable = [c for c in chats if c.get("tools") and c.get("json")]
    if usable:
        best = min(usable, key=lambda c: c["plan_latency_s"])
        print(f"\nAptos (tools + JSON): {[c['model'] for c in usable]}")
        print(f"Más rápido apto: {best['model']} ({best['plan_latency_s']}s por paso de planificación)")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "openai"))
