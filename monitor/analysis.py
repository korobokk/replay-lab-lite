"""Local analyst machine only. No cluster or remote Docker targets."""

import argparse
import hashlib
import json
import secrets
import subprocess as sp
import sys
import time
from pathlib import Path
import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ENV = ROOT / ".local/analysis.env"
DC = ["docker", "compose", "-f", str(HERE / "compose.yaml"), "--env-file", str(ENV)]
ES = "http://127.0.0.1:19200"
KIBANA = "http://127.0.0.1:15601"
GRAY = "http://127.0.0.1:19000/api"


def bootstrap(accepted):
    if not ENV.exists():
        if not accepted:
            raise SystemExit(
                "Read Splunk terms and confirm via --accept-splunk-terms before initial install"
            )
        (ENV.parent / "feed").mkdir(parents=True, exist_ok=True)
        values = {
            k: "Lab7" + secrets.token_hex(24)
            for k in (
                "SPLUNK_PASS",
                "ES_PASS",
                "KIBANA_PASS",
                "KIBANA_KEY",
                "REPORT_KEY",
                "SAVED_KEY",
                "ES_LOG_PASS",
                "GRAY_PASS",
                "GRAY_KEY",
            )
        }
        values["GRAY_HASH"] = hashlib.sha256(values["GRAY_PASS"].encode()).hexdigest()
        values["SPLUNK_START_ARGS"] = "--accept-license"
        values["SPLUNK_GENERAL_TERMS"] = "--accept-sgt-current-at-splunk-com"
        with ENV.open("x", encoding="ascii") as f:
            for k, v in values.items():
                print(k, v, sep="=", file=f)
    return dict(s.split("=", 1) for s in ENV.read_text().splitlines() if s)


def deploy(*services):
    sp.run(DC + ["up", "-d", "--pull", "missing", *services], check=True)


def ready(url, auth=None, timeout=220):
    until = time.monotonic() + timeout
    with httpx.Client(timeout=5, trust_env=False) as c:
        while time.monotonic() < until:
            try:
                resp = c.get(url, auth=auth)
                if resp.is_success:
                    return resp
            except httpx.TransportError:
                pass
            time.sleep(3)
    raise RuntimeError("Not ready: " + url)


def elastic(env):
    auth = ("elastic", env["ES_PASS"])
    ready(ES, auth)
    with httpx.Client(base_url=ES, timeout=30, auth=auth, trust_env=False) as c:
        c.post(
            "/_security/user/kibana_system/_password",
            json={"password": env["KIBANA_PASS"]},
        ).raise_for_status()
        c.put(
            "/_security/role/replay_writer",
            json={
                "cluster": ["monitor"],
                "indices": [
                    {
                        "names": ["replay-events"],
                        "privileges": [
                            "write",
                            "view_index_metadata",
                            "auto_configure",
                        ],
                    }
                ],
            },
        ).raise_for_status()
        c.put(
            "/_security/user/replay_ingest",
            json={"password": env["ES_LOG_PASS"], "roles": ["replay_writer"]},
        ).raise_for_status()
        if c.head("/replay-events").status_code == 404:
            c.put(
                "/replay-events",
                json={
                    "settings": {"number_of_replicas": 0, "number_of_shards": 1},
                    "mappings": {
                        "properties": {
                            k: {"type": "keyword"}
                            for k in ("event_id", "component", "export_id")
                        }
                    },
                },
            ).raise_for_status()
    deploy("kibana")


def gray(env):
    auth = ("admin", env["GRAY_PASS"])
    url = GRAY + "/system/inputs"
    inputs = ready(url, auth, 300).json()["inputs"]
    if not any(item["title"] == "Replay Lab" for item in inputs):
        payload = {
            "title": "Replay Lab",
            "type": "org.graylog2.inputs.gelf.http.GELFHttpInput",
            "global": True,
            "configuration": {
                "bind_address": "0.0.0.0",
                "port": 12201,
                "recv_buffer_size": 1048576,
                "tcp_keepalive": True,
                "enable_cors": False,
                "tls_enable": False,
                "decompress_size_limit": 8388608,
                "max_chunk_size": 65536,
                "number_worker_threads": 2,
                "enable_bulk_receiving": False,
                "tls_client_auth": "disabled",
                "use_null_delimiter": False,
            },
        }
        with httpx.Client(auth=auth, trust_env=False, timeout=30) as c:
            r = c.post(url, headers={"X-Requested-By": "replay"}, json=payload)
            if not r.is_success:
                print(r.text[:350])
                r.raise_for_status()
    deploy("logstash")


def kibana(env):
    auth = ("elastic", env["ES_PASS"])
    ready(KIBANA + "/api/status", auth)
    with httpx.Client(
        base_url=KIBANA,
        timeout=45,
        auth=auth,
        headers={"kbn-xsrf": "true"},
        trust_env=False,
    ) as c:
        if c.get("/api/data_views/data_view/replay").status_code == 404:
            c.post(
                "/api/data_views/data_view",
                json={
                    "data_view": {
                        "id": "replay",
                        "title": "replay-events",
                        "name": "Replay Lab",
                        "timeFieldName": "@timestamp",
                    }
                },
            ).raise_for_status()


SPLUNK = ["docker", "exec", "-u", "splunk", "replay-analysis-splunk-1"]


def splunk_cli(*args):
    p = sp.run(
        SPLUNK + ["/opt/splunk/bin/splunk", *args],
        capture_output=True,
        timeout=45,
        encoding="utf-8",
        errors="replace",
    )
    if p.returncode:
        raise RuntimeError("Splunk CLI: " + p.stderr[-280:])
    return p.stdout


def free_license():
    # Loopback inside this container only. Do not publish the management port.
    r = sp.run(
        SPLUNK
        + [
            "curl",
            "-ksSf",
            "-m",
            "5",
            "https://127.0.0.1:8089/services/licenser/groups/Free?output_mode=json",
        ],
        capture_output=True,
        timeout=12,
    )
    if r.returncode:
        return False
    entry = json.loads(r.stdout)["entry"][0]
    return entry["name"] == "Free" and entry["content"]["is_active"] is True


def splunk():
    until = time.monotonic() + 300
    while not free_license():
        if time.monotonic() > until:
            raise RuntimeError("Splunk Free not active; ingestion was not enabled")
        time.sleep(4)
    if not any(
        s.strip().rstrip("/") == "/feed"
        for s in splunk_cli("list", "monitor").splitlines()
    ):
        splunk_cli("add", "monitor", "/feed", "-index", "main", "-sourcetype", "_json")
    print("Splunk Free: local /feed -> main, _json")


def local_only():
    import os

    endpoint = sp.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True,
    ).strip()
    if not endpoint.startswith("npipe://") or os.getenv("DOCKER_HOST"):
        raise SystemExit("Local Docker Desktop required")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument(
        "step",
        choices=[
            "up",
            "stop",
            "init",
            "configure",
            "elastic",
            "gray",
            "kibana",
            "splunk",
        ],
    )
    args.add_argument("--accept-splunk-terms", action="store_true")
    opt = args.parse_args()
    local_only()
    env = bootstrap(opt.accept_splunk_terms)
    if opt.step == "stop":
        sp.run(DC + ["stop"], check=True)
    if opt.step in ("init", "up"):
        sp.run([sys.executable, str(HERE / "feed.py")], check=True)
        deploy("elastic", "mongo")
    if opt.step == "up":
        deploy("opensearch", "splunk", "graylog")
    if opt.step in ("up", "configure", "elastic"):
        elastic(env)
    if opt.step in ("up", "configure", "gray"):
        gray(env)
    if opt.step in ("up", "configure", "kibana"):
        kibana(env)
    if opt.step in ("up", "configure", "splunk"):
        splunk()
