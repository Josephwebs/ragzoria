"""Generate repeatable observability evidence against a running Ragzor API."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]
API = os.environ.get("RAGZOR_API", "http://127.0.0.1:8000")
OUTPUT = ROOT / "evaluation/observability_benchmark.json"


CASES = [
    {
        "name": "saludo_sin_tools",
        "message": "Hola Ragzor",
        "expected": lambda body: not body["used_rag"] and not body["tools_used"],
    },
    {
        "name": "acceso_incompleto_controlado",
        "message": "Necesito acceso administrador a produccion por dos semanas",
        "expected": lambda body: body["used_rag"]
        and not body["needs_confirmation"]
        and "servidor exacto" in body["answer"].lower(),
    },
    {
        "name": "consulta_vpn_con_rag",
        "message": "Como configuro la VPN corporativa?",
        "expected": lambda body: body["used_rag"]
        and any(source["source"] == "manual_vpn.md" for source in body["sources"]),
    },
]


def main() -> None:
    results = []
    with httpx.Client(timeout=180) as client:
        for repetition in range(3):
            for case in CASES:
                response = client.post(
                    f"{API}/api/chat",
                    json={
                        "message": case["message"],
                        "thread_id": str(uuid4()),
                        "user_id": "ep3-benchmark",
                    },
                )
                body = response.json()
                passed = response.status_code == 200 and case["expected"](body)
                if response.status_code == 200:
                    client.post(
                        f"{API}/api/observability/feedback",
                        json={
                            "trace_id": body["trace_id"],
                            "rating": "positive" if passed else "negative",
                        },
                    ).raise_for_status()
                results.append(
                    {
                        "case": case["name"],
                        "repetition": repetition + 1,
                        "status_code": response.status_code,
                        "passed": passed,
                        "trace_id": body.get("trace_id"),
                        "used_rag": body.get("used_rag"),
                        "tools": body.get("tools_used", []),
                    }
                )
                print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        summary = client.get(f"{API}/api/observability/summary?hours=24").json()

    payload = {
        "method": "Tres repeticiones de tres escenarios con contratos observables.",
        "passed": sum(item["passed"] for item in results),
        "total": len(results),
        "cases": results,
        "observability_summary": summary,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT), "passed": payload["passed"], "total": payload["total"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
