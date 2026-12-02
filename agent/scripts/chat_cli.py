"""Cliente de consola para probar el agente e2e sin el front (consume el SSE de /api/chat).

Uso:  python agent/scripts/chat_cli.py --token <JWT de Supabase> "¿Pregunta?"
      (o variable de entorno ASTRO_TOKEN; API_BASE por defecto http://localhost:8000)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--token", default=os.environ.get("ASTRO_TOKEN"))
    p.add_argument("--conversation")
    p.add_argument("--api", default=os.environ.get("API_BASE", "http://localhost:8000"))
    a = p.parse_args()

    body = json.dumps({"question": a.question, "conversation_id": a.conversation}).encode()
    req = urllib.request.Request(
        f"{a.api}/api/chat",
        data=body,
        headers={"Authorization": f"Bearer {a.token}", "Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    event = None
    with urllib.request.urlopen(req, timeout=600) as resp:
        for raw in resp:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                stamp = f"[{time.perf_counter() - t0:5.1f}s]"
                if event == "token":
                    sys.stdout.write(data["text"])
                    sys.stdout.flush()
                elif event == "citations":
                    print(f"\n\n{stamp} CITAS: {[c['ref'] for c in data['items']]}")
                else:
                    print(f"{stamp} {event}: {json.dumps(data, ensure_ascii=False)[:180]}")


if __name__ == "__main__":
    main()
