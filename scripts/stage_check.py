"""Integrated stage A acceptance, restricted to the local demonstration lab."""

import ipaddress
import json
import shutil
import subprocess as sp
import sys
import time
import httpx
import lab
import pki
import verify

sys.path.insert(0, str(lab.ROOT / "monitor"))
import analysis

PROM = "http://127.0.0.1:19090"
GRAF = "http://127.0.0.1:13000"
evidence = lab.EV / "stage-a"
env = analysis.bootstrap(False)
api = httpx.Client(timeout=18, trust_env=False)
lab.EV = evidence


def save(name, value):
    lab.save(name + ".json", json.dumps(value, ensure_ascii=False, indent=2))


def record(*args):
    lab.record("stage", *args)


def tls():
    ssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    proof = {}
    for service in ("edge", "receiver"):
        for suffix in ("", "-previous"):
            file = service + suffix + ".crt"
            r = sp.run(
                [
                    ssl,
                    "verify",
                    "-CAfile",
                    "ca.crt",
                    "-CRLfile",
                    "revoked.crl",
                    "-crl_check",
                    file,
                ],
                cwd=pki.directory,
                text=True,
                capture_output=True,
            )
            out = (r.stdout + r.stderr).strip()
            proof[file] = out
            assert (
                (r.returncode != 0 and "error 23" in out)
                if suffix
                else r.returncode == 0
            ), out
    save("certificates", proof)
    record("TLS current OK; CRL rejects previous site and receiver certificates (23)")


def network():
    # Edge accepts TCP 8443 from any source. A failed connection from hello demonstrates egress isolation.
    ip = str(ipaddress.ip_address(lab.get("svc", "edge")["spec"]["clusterIP"]))
    code = lab.run(
        "exec",
        "deploy/hello",
        "--",
        "python",
        "-c",
        f"import socket;s=socket.socket();s.settimeout(2);print(s.connect_ex(('{ip}',8443)))",
    )
    assert code != "0"
    record("Egress: hello -> edge 8443 denied", code)
    lab.firewall()
    lab.observe()


def analytics():
    assert analysis.free_license()
    web = api.get(
        "http://127.0.0.1:18000/en-US/app/search/search", follow_redirects=True
    )
    web.raise_for_status()
    # Splunk Free serves a JS auto-login bridge before rendering search.
    assert '"isFree":true' in web.text or web.url.path.endswith("/app/search/search")
    view = (
        api.get(
            analysis.KIBANA + "/api/data_views/data_view/replay",
            auth=("elastic", env["ES_PASS"]),
        )
        .raise_for_status()
        .json()
    )
    assert view["data_view"]["title"] == "replay-events"
    api.get(
        analysis.GRAY + "/system/inputs", auth=("admin", env["GRAY_PASS"])
    ).raise_for_status()
    record(
        "Free active; web bootstrap",
        web.status_code,
        "Kibana data view replay-events; Graylog API OK",
    )


def fetch(system, job):
    if system == "elastic":
        hits = (
            api.post(
                analysis.ES + "/replay-events/_search",
                auth=("elastic", env["ES_PASS"]),
                json={"query": {"term": {"export_id": job}}},
            )
            .raise_for_status()
            .json()["hits"]["hits"]
        )
        return [r["_source"] for r in hits]
    if system == "graylog":
        hits = (
            api.get(
                analysis.GRAY + "/search/universal/relative",
                auth=("admin", env["GRAY_PASS"]),
                headers={"Accept": "application/json", "X-Requested-By": "lab"},
                params={"range": 3600, "query": "export_id:" + job, "limit": 20},
            )
            .raise_for_status()
            .json()
        )
        return [r["message"] for r in hits["messages"]]
    result = analysis.splunk_cli(
        "search",
        'index=main sourcetype=_json export_id="'
        + job
        + '" | table component message event_id export_id',
        "-earliest_time",
        "-1h",
        "-output",
        "json",
    )
    return [
        json.loads(line)["result"]
        for line in result.splitlines()
        if line.startswith("{")
    ]


def trace():
    job = str(json.loads((lab.EV / "job.json").read_text())["export_id"])
    assert job.isdigit()
    proof = {}
    for system in ("elastic", "graylog", "splunk"):

        def matched():
            docs = fetch(system, job)
            proof[system] = [
                {k: d.get(k) for k in ("event_id", "export_id", "component", "message")}
                for d in docs
                if d.get("message") in ["csv published " + job, "csv complete " + job]
            ]
            return {"worker"} < {d["component"] for d in proof[system]}

        lab.wait(matched, 75)
        record(system, "indexed publication and completion, job", job)
    save("correlation", proof)
    common = set.intersection(*[{d["event_id"] for d in v} for v in proof.values()])
    assert len(common) == 2 and None not in common
    record("same two event IDs in all three systems")


def trade():
    job = verify.product()
    save("job", {"export_id": job})
    record("Real CSV produced", job)


def alerts():
    # Perform WAF test on the loopback of edge to avoid locking out the browser.
    names = ["api1", "api2"]
    assert all(lab.get("deploy", n)["status"].get("readyReplicas") == 1 for n in names)
    assert all(lab.get("deploy", n)["spec"]["replicas"] == 1 for n in names)
    start = lab.datetime.now(lab.timezone.utc).isoformat(timespec="seconds")

    def delivered(name, status):
        lines = lab.run("logs", "deploy/notifications", "--since-time=" + start)
        events = [json.loads(s) for s in lines.splitlines() if s.startswith('{"rule"')]
        save("alerts", events)
        return any(d["status"] == status and d["rule"] == name for d in events)

    codes = lab.run(
        "exec",
        "deploy/edge",
        "-c",
        "edge",
        "--",
        "curl",
        "-sS",
        "--interface",
        "127.0.0.1",
        "--cacert",
        "/tls/ca.crt",
        "-w",
        "%{http_code} ",
        "-o",
        "/dev/null",
        "https://127.0.0.1:8443/api/health?qa=[1-14]",
    ).split()
    record("Edge isolated rate test", codes)
    assert codes == ["200"] * 10 + ["429"] * 4
    lab.wait(lambda: delivered("WAFBlocksBurst", "firing"), 35)
    record("WAF warning delivered")
    try:
        lab.run("scale", "deploy/api1", "deploy/api2", "--replicas=0")
        record("Local outage: both API deployments scaled to zero")
        lab.wait(lambda: delivered("BackendUnavailable", "firing"), 90)
        record("Backend alert delivered")
    finally:
        lab.run("scale", "deploy/api1", "deploy/api2", "--replicas=1")
        for n in names:
            lab.run("rollout", "status", "deploy/" + n, "--timeout=90s", timeout=100)
        record("API deployments restored")
    lab.wait(lambda: delivered("BackendUnavailable", "resolved"), 55)
    record("Backend alert resolved")
    lab.wait(lambda: delivered("WAFBlocksBurst", "resolved"), 150)
    record("WAF warning resolved")


def panels():
    auth = (
        "admin",
        json.loads((lab.ROOT / ".local/credentials.json").read_text())["grafana"],
    )
    dash = (
        api.get(GRAF + "/api/dashboards/uid/lite", auth=auth)
        .raise_for_status()
        .json()["dashboard"]
    )
    proof = {}
    for p in dash["panels"]:
        expr = p["targets"][0]["expr"]
        query = {
            "query": expr,
            "start": int(time.time()) - 600,
            "end": int(time.time()),
            "step": 10,
        }
        results = (
            api.get(PROM + "/api/v1/query_range", params=query)
            .raise_for_status()
            .json()
        )
        proof[p["title"]] = {
            "expression": expr,
            "series": len(results["data"]["result"]),
        }
    save("panels", proof)
    empty = [k for k, d in proof.items() if not d["series"]]
    record("Grafana panels", len(proof), "empty", empty)
    assert len(proof) >= 16 and not empty
    statuses = (
        api.get(PROM + "/api/v1/targets")
        .raise_for_status()
        .json()["data"]["activeTargets"]
    )
    assert len(statuses) >= 20 and all(s["health"] == "up" for s in statuses)
    record("Prometheus", len(statuses), "targets up after recovery")


if __name__ == "__main__":
    analysis.local_only()
    assert (
        lab.get("node", "k3d-lite-server-0")["metadata"]["name"] == "k3d-lite-server-0"
    )
    if len(sys.argv) == 1 and (evidence / "stage.log").exists():
        lab.EV = evidence / lab.stamp
    lab.EV.mkdir(parents=True, exist_ok=True)
    tests = dict(
        tls=tls,
        analytics=analytics,
        trade=trade,
        trace=trace,
        rules=verify.rules,
        alerts=alerts,
        network=network,
        panels=panels,
    )
    failures = []
    for case in sys.argv[1:] or tests:
        try:
            tests[case]()
            record("PASS", case)
        except Exception as exc:
            record("FAIL", case, type(exc).__name__)
            print(str(exc)[:280], flush=True)
            failures.append(case)
    if failures:
        raise SystemExit(", ".join(failures))
