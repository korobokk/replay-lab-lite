"""Acceptance utilities restricted to the locally created cluster."""

import json
import ipaddress
import re
import subprocess as sp
import time
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / "docs/evidence"
EV.mkdir(parents=True, exist_ok=True)
K = [
    "kubectl",
    "--kubeconfig",
    str(ROOT / ".tools/kube"),
    "--context",
    "k3d-lite",
    "-n",
    "lite",
]
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run(*args, body=None, timeout=45):
    p = sp.run(K + list(args), input=body, capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-600:])
    return p.stdout.decode(errors="replace").strip()


def save(file, content):
    (EV / file).write_text(content + "\n", encoding="utf-8")


def record(name, *data):
    line = (
        datetime.now(timezone.utc).isoformat(timespec="seconds")
        + " "
        + " ".join(map(str, data))
    )
    print(line, flush=True)
    with (EV / (name + ".log")).open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def get(kind, name):
    return json.loads(run("get", kind, name, "-o", "json"))


def patch(kind, name, d):
    return run("patch", kind, name, "--type=merge", "-p", json.dumps(d))


def wait(fn, timeout=45):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            if fn():
                return
        except RuntimeError:
            pass
        time.sleep(1)
    raise RuntimeError("deadline reached: " + str(fn))


def pg():
    p = get("svc", "pg")["spec"]["selector"]["app"]
    assert p in ["primary", "standby"]
    return p


def sql(q, server=None, db="postgres"):
    name = server or pg()
    return run(
        "exec",
        name + "-0",
        "-c",
        name,
        "--",
        "psql",
        "-X",
        "-U",
        "postgres",
        "-d",
        db,
        "-At",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        q,
    )


def crash(pod, container):
    assert (
        re.fullmatch("mq-[012]|primary-0|standby-0", pod)
        and container == pod.rsplit("-", 1)[0]
    )
    meta = get("pod", pod)
    assert meta["spec"]["nodeName"] == "k3d-lite-server-0"
    identity = next(
        x["containerID"]
        for x in meta["status"]["containerStatuses"]
        if x["name"] == container
    )
    ident = identity.removeprefix("containerd://")
    assert re.fullmatch("[a-f0-9]{64}", ident)
    sp.run(
        [
            "docker",
            "exec",
            "k3d-lite-server-0",
            "ctr",
            "-n",
            "k8s.io",
            "tasks",
            "kill",
            "--signal",
            "SIGKILL",
            ident,
        ],
        check=True,
    )
    record("reliability", "SIGKILL", pod, container)


def backup():
    folder = ROOT / ".local"
    name = "restore_" + stamp.lower()
    target = folder / (name + ".dump")
    src = pg()
    with target.open("xb") as f:
        sp.run(
            K
            + [
                "exec",
                src + "-0",
                "-c",
                src,
                "--",
                "pg_dump",
                "-U",
                "postgres",
                "-Fc",
                "postgres",
            ],
            stdout=f,
            check=True,
        )
    sql("CREATE DATABASE " + name)
    with target.open("rb") as f:
        sp.run(
            K
            + [
                "exec",
                "-i",
                src + "-0",
                "-c",
                src,
                "--",
                "pg_restore",
                "-U",
                "postgres",
                "-e",
                "-d",
                name,
            ],
            stdin=f,
            check=True,
        )
    q = "select count(*),coalesce(sum(profit),0),md5(string_agg(row_to_json(t)::text,',' order by id)) from trades t"
    a, b = sql(q), sql(q, db=name)
    record(
        "reliability",
        "pg_dump",
        target.stat().st_size,
        "bytes; separate db",
        name,
        "source",
        a,
        "restored",
        b,
    )
    assert a == b and not a.startswith("0|")


def firewall():
    save("firewall.yaml", run("get", "networkpolicy", "-o", "yaml"))
    server = pg()
    rule = "db-" + server
    address = str(ipaddress.ip_address(get("svc", "pg")["spec"]["clusterIP"]))

    def probe(name):
        return run(
            "exec",
            "deploy/" + name,
            "--",
            "python",
            "-c",
            f"import socket;s=socket.socket();s.settimeout(1);print(s.connect_ex(('{address}',5432)))",
        )

    original = get("networkpolicy", rule)["spec"]["ingress"]
    assert probe("hello") != "0" and probe("api1") == "0"
    record("network", "hello -> pg blocked; api1 -> pg allowed")
    reduced = json.loads(json.dumps(original))
    peers = reduced[0]["from"]
    peers[:] = [p for p in peers if p["podSelector"]["matchLabels"]["app"] != "api1"]
    try:
        patch("networkpolicy", rule, {"spec": {"ingress": reduced}})
        wait(lambda: probe("api1") != "0", 15)
        assert probe("api2") == "0"
        record(
            "network",
            "removed api1 permission: connection failed while api2 still works",
        )
    finally:
        patch("networkpolicy", rule, {"spec": {"ingress": original}})
    wait(lambda: probe("api1") == "0")
    record("network", "rule restored; api1 -> pg allowed")


def loadtest():
    tag = "load-" + stamp.lower()
    pod = dict(
        apiVersion="v1",
        kind="Pod",
        metadata=dict(name=tag, labels=dict(app="load")),
        spec=dict(
            automountServiceAccountToken=False,
            restartPolicy="Never",
            containers=[
                dict(
                    name="k6",
                    image="grafana/k6:1.1.0",
                    command=[
                        "sh",
                        "-c",
                        'for i in 1 2 3 4 5; do wget -qO- http://balance:8080/api/health && break; sleep 1; done; printf "%s" "$SCRIPT" | k6 run --quiet -',
                    ],
                    env=[
                        dict(
                            name="SCRIPT", value=(ROOT / "scripts/load.js").read_text()
                        )
                    ],
                )
            ],
        ),
    )
    run("create", "-f", "-", body=json.dumps(pod).encode())
    wait(lambda: get("pod", tag)["status"]["phase"] in ("Succeeded", "Failed"))
    result = run("logs", tag)
    save("k6-" + stamp + ".log", result)
    print(result)
    assert get("pod", tag)["status"]["phase"] == "Succeeded"


def observe():
    codes = []
    for source in ["127.0.0.1", "127.0.0.2"]:
        codes.append(
            run(
                "exec",
                "deploy/edge",
                "-c",
                "edge",
                "--",
                "curl",
                "-sS",
                "--interface",
                source,
                "--cacert",
                "/tls/ca.crt",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                "https://127.0.0.1:8443/api/health",
            )
        )
    record("network", "TLS IP ACL from 127.0.0.1 and 127.0.0.2", codes)
    assert codes == ["200", "403"]
    record(
        "network",
        "Grafana",
        json.loads(
            run(
                "exec",
                "deploy/grafana",
                "--",
                "curl",
                "-sS",
                "http://localhost:3000/api/health",
            )
        ),
    )
    save("pods.log", run("get", "pods", "-o", "wide"))
    msg = run(
        "exec",
        "deploy/hello",
        "--",
        "python",
        "-c",
        "import httpx;print(httpx.get('http://127.0.0.1:8080/').text)",
    )
    record("network", "hello:", msg)
    data = json.loads(
        run(
            "exec",
            "deploy/prom",
            "--",
            "wget",
            "-qO-",
            "http://localhost:9090/api/v1/targets",
        )
    )
    targets = {t["scrapeUrl"]: t["health"] for t in data["data"]["activeTargets"]}
    save("targets.json", json.dumps(targets, indent=2))
    print("Prometheus", len(targets), "targets")
    assert len(targets) >= 17 and set(targets.values()) == {"up"}
    events = (ROOT / ".local/events.jsonl").read_text(encoding="utf-8").splitlines()
    sources = set()
    for line in events:
        m = re.search(r"/pods/lite_([^/_]+)_", line)
        if m:
            sources.add(m[1].split("-")[0])
    record("network", "collector: sources", sorted(sources), "events", len(events))
    for api in ("api1", "api2"):
        data = run(
            "exec",
            "deploy/" + api,
            "--",
            "python",
            "-c",
            "import httpx;print(httpx.get('http://127.0.0.1:8000/metrics').text)",
        )
        save(
            api + "-" + stamp + ".prom",
            "\n".join(line for line in data.splitlines() if line.startswith("replay_")),
        )


if __name__ == "__main__":
    import sys

    for cmd in sys.argv[1:]:
        dict(backup=backup, firewall=firewall, load=loadtest, observe=observe)[cmd]()
