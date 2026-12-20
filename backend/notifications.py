"""Receive Alertmanager webhooks only from the alertmanager pod in lite."""

import json
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
import uvicorn

app = FastAPI(docs_url=None, redoc_url=None)
received = Counter("replay_notifications", "Delivered alerts", ["rule", "status"])


@app.post("/alerts")
def receive(body: dict):
    for alert in body["alerts"]:
        rule = alert["labels"]["alertname"]
        state = alert["status"]
        if rule not in {"BackendUnavailable", "WAFBlocksBurst"} or state not in {
            "firing",
            "resolved",
        }:
            continue
        received.labels(rule, state).inc()
        print(
            json.dumps(
                {
                    "rule": rule,
                    "status": state,
                    "severity": alert["labels"]["severity"],
                    "startsAt": alert["startsAt"],
                    "fingerprint": alert["fingerprint"],
                }
            ),
            flush=True,
        )
    return {"received": True}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8085, access_log=False)
