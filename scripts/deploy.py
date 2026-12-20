"""Generate and apply the isolated k3d lab. Never use the user's default kubeconfig."""

import argparse
import ipaddress
import json
from pathlib import Path
import secrets
import subprocess as sp
import yaml
import networks
import pki

root = Path(__file__).resolve().parents[1]
private = root / ".local"
private.mkdir(exist_ok=True)
infra = root / "infrastructure"
config = json.loads((infra / "lab.json").read_text())
k = [
    "kubectl",
    "--kubeconfig",
    str(root / ".tools/kube"),
    "--context",
    "k3d-lite",
    "-n",
    "lite",
]
resources = []
args = argparse.ArgumentParser()
args.add_argument("--base", action="store_true")
args.add_argument("--rotate", action="store_true")
args.add_argument("--demo", action="store_true")
opt = args.parse_args()
if opt.demo:
    config["market"] = "demo"


pki.issue(config["log_host"], opt.rotate)
sec = private / "credentials.json"
if not sec.exists():
    sec.write_text(
        json.dumps(
            {
                x: secrets.token_hex(18)
                for x in ["db", "mq", "cookie", "redis", "admin", "grafana", "logs"]
            }
        )
    )
pw = json.loads(sec.read_text())
pgpass = pw["db"]
db = f"postgresql://postgres:{pgpass}@pg:5432/postgres"
mq = "rabbitmq:4-management-alpine"
api = "lite-api:1"


def add(kind, name, version="v1", **rest):
    resources.append(
        dict(kind=kind, apiVersion=version, metadata=dict(name=name), **rest)
    )


def service(name, port, target=None, head=False):
    spec = dict(selector=dict(app=target or name), ports=[dict(port=port)])
    if head:
        spec.update(clusterIP="None", publishNotReadyAddresses=True)
    if name == "edge":
        spec.update(
            type="NodePort",
            externalTrafficPolicy="Local",
            ports=[dict(port=8443, nodePort=30443)],
        )
    add("Service", name, spec=spec)


def settings(name, *files, **data):
    add("ConfigMap", name, data={**{f: (infra / f).read_text() for f in files}, **data})


def container(name, image, env=None, secret=None, mounts=None, **extra):
    variables = [dict(name=a, value=str(b)) for a, b in (env or {}).items()]
    if secret:
        add("Secret", "env-" + name, stringData=secret)
        variables += [
            dict(name=a, valueFrom=dict(secretKeyRef=dict(name="env-" + name, key=a)))
            for a in secret
        ]
    return dict(
        name=name,
        image=image,
        imagePullPolicy="IfNotPresent",
        env=variables,
        volumeMounts=[
            dict(name=a, mountPath=b, readOnly=a in ("proc", "sys", "journal"))
            for a, b in (mounts or {}).items()
        ],
        **extra,
    )


def pod(name, port, *containers, replicas=1, vol=None, claim=False, **spec):
    if port:
        service(name, port, head=claim)
    labels = dict(app=name)
    volumes = []
    for key, value in (vol or {}).items():
        volumes.append(
            dict(
                name=key,
                **(
                    dict(configMap=dict(name=value))
                    if isinstance(value, str)
                    else value
                ),
            )
        )
    template = dict(
        metadata=dict(labels=labels),
        spec=dict(
            containers=list(containers),
            volumes=volumes,
            automountServiceAccountToken=False,
            **spec,
        ),
    )
    common = dict(
        selector=dict(matchLabels=labels), template=template, replicas=replicas
    )
    if claim:
        common.update(
            serviceName=name,
            podManagementPolicy="Parallel",
            volumeClaimTemplates=[
                dict(
                    metadata=dict(name="data"),
                    spec=dict(
                        accessModes=["ReadWriteOnce"],
                        resources=dict(requests=dict(storage="1Gi")),
                    ),
                )
            ],
        )
    add("StatefulSet" if claim else "Deployment", name, "apps/v1", spec=common)


def policy(name, app, peers, ports):
    sources = [dict(podSelector=dict(matchLabels=dict(app=p))) for p in peers] or [
        dict(ipBlock=dict(cidr="0.0.0.0/0"))
    ]
    add(
        "NetworkPolicy",
        name,
        "networking.k8s.io/v1",
        spec=dict(
            podSelector=dict(matchLabels=dict(app=app)),
            policyTypes=["Ingress"],
            ingress=[
                {
                    "from": sources,
                    "ports": [dict(protocol="TCP", port=p) for p in ports],
                }
            ],
        ),
    )


add("Namespace", "lite")
add(
    "NetworkPolicy",
    "deny-inbound",
    "networking.k8s.io/v1",
    spec=dict(podSelector={}, policyTypes=["Ingress"]),
)
clients = ["api1", "api2", "worker"]
for app in ("primary", "standby"):
    policy("db-" + app, app, clients + ["standby", "primary"], [5432])
policy("cache", "cache", clients[:2], [6379])
policy("broker", "mq", clients, [5672])
policy("cluster", "mq", ["mq"], [4369, 25672])
policy("gateway", "edge", [], [8443])
policy("static", "web", ["edge"], [8080])
policy("balance", "balance", ["edge", "load"], [8080])
for a in clients[:2]:
    policy(a, a, ["balance"], [8000])
policy("dashboard", "prom", ["grafana"], [9090])
policy("market", "market", clients[:2], [8080])
policy("alerts", "alertmanager", ["prom"], [9093])
policy("notify", "notifications", ["alertmanager"], [8085])
settings("pg-files", "replication.sh")
settings("pg-start", "pg.sh")


# Select the current primary by service; normal redeploy must not undo a promotion.
def exists(kind, name):
    return sp.run(k + ["get", kind, name], capture_output=True).returncode == 0


if not exists("service", "pg"):
    service("pg", 5432, "primary")
for name in ["primary", "standby"]:
    if exists("statefulset", name):
        continue
    env = dict(
        MODE="master" if name == "primary" else "replica",
        PGDATA="/var/lib/postgresql/data/db",
    )
    pod(
        name,
        5432,
        container(
            name,
            "postgres:16-alpine",
            env,
            dict(POSTGRES_PASSWORD=pgpass),
            {
                "data": "/var/lib/postgresql/data",
                "init": "/docker-entrypoint-initdb.d",
                "start": "/bootstrap",
            },
            command=["sh", "/bootstrap/pg.sh"],
            readinessProbe=dict(tcpSocket=dict(port=5432), periodSeconds=3),
        ),
        container(
            "metrics-" + name,
            "prometheuscommunity/postgres-exporter:v0.17.1",
            secret=dict(
                DATA_SOURCE_NAME=db.replace("@pg:", "@127.0.0.1:") + "?sslmode=disable"
            ),
        ),
        claim=True,
        vol={"init": "pg-files", "start": "pg-start"},
        securityContext=dict(runAsUser=70, runAsGroup=70, fsGroup=70),
    )

settings(
    "mq-files",
    "rabbitmq.conf",
    enabled_plugins="[rabbitmq_prometheus,rabbitmq_management].",
)
broker = container(
    "mq",
    mq,
    {
        "RABBITMQ_USE_LONGNAME": "true",
        "RABBITMQ_DEFAULT_USER": "lite",
        "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS": "+S 2:2",
    },
    {"RABBITMQ_DEFAULT_PASS": pw["mq"], "RABBITMQ_ERLANG_COOKIE": pw["cookie"]},
    {"data": "/var/lib/rabbitmq", "cfg": "/etc/rabbitmq"},
    command=[
        "sh",
        "-ec",
        "export RABBITMQ_NODENAME=rabbit@$HOSTNAME.mq; exec docker-entrypoint.sh rabbitmq-server",
    ],
    readinessProbe=dict(tcpSocket=dict(port=5672), periodSeconds=5),
)
pod("mq", 5672, broker, claim=True, replicas=3, vol=dict(cfg="mq-files"))
pod(
    "cache",
    6379,
    container(
        "cache",
        "redis:7-alpine",
        secret={"PASS": pw["redis"]},
        args=[
            "redis-server",
            "--requirepass",
            "$(PASS)",
            "--save",
            "",
            "--maxmemory",
            "96mb",
            "--maxmemory-policy",
            "allkeys-lru",
        ],
    ),
    container(
        "metrics-cache",
        "oliver006/redis_exporter:v1.74.0",
        secret={"REDIS_PASSWORD": pw["redis"]},
    ),
)


def apply():
    for obj in resources:
        if obj["kind"] not in ("Namespace", "Secret"):
            continue
        sp.run(
            k + ["apply", "--server-side", "-f", "-"],
            input=json.dumps(obj).encode(),
            check=True,
        )
    visible = [x for x in resources if x["kind"] not in ("Namespace", "Secret")]
    sp.run(
        k + ["apply", "-f", "-"], input=yaml.safe_dump_all(visible).encode(), check=True
    )


if opt.base:
    apply()
    raise SystemExit

for name in clients:
    env = {"MQ_HOSTS": "mq-0.mq,mq-1.mq,mq-2.mq"}
    sensitive = {"DATABASE_URL": db, "MQ_PASS": pw["mq"]}
    if name == "worker":
        pod(
            name,
            8001,
            container(name, api, env, sensitive, command=["python", "jobs.py"]),
        )
    else:
        env.update(
            MARKET_URL="http://market:8080",
            PUBLIC_ORIGIN=config["origin"],
            ADMIN_EMAIL=config["admin_email"],
            MARKET=config["market"],
        )
        sensitive.update(
            ADMIN_PASSWORD=pw["admin"], REDIS_URL=f"redis://:{pw['redis']}@cache:6379/0"
        )
        pod(
            name,
            8000,
            container(
                name,
                api,
                env,
                sensitive,
                readinessProbe=dict(
                    httpGet=dict(path="/api/health", port=8000), periodSeconds=4
                ),
            ),
        )
pod("hello", 8080, container("hello", api, command=["python", "hello.py"]))
settings("market-config", **{"default.conf": (infra / "market.conf").read_text()})
pod(
    "market",
    8080,
    container("market", "nginx:alpine", mounts={"conf": "/etc/nginx/conf.d"}),
    vol={"conf": "market-config"},
)
pod(
    "notifications",
    8085,
    container("notifications", api, command=["python", "notifications.py"]),
)
settings("alertmanager", "alertmanager.yml")
pod(
    "alertmanager",
    9093,
    container(
        "alertmanager",
        "prom/alertmanager:v0.28.1",
        mounts={"cfg": "/etc/alertmanager"},
        args=[
            "--config.file=/etc/alertmanager/alertmanager.yml",
            "--cluster.listen-address=",
            "--storage.path=/alertmanager",
            "--data.retention=24h",
        ],
    ),
    vol={"cfg": "alertmanager"},
)
settings("balancer", "haproxy.cfg")
pod(
    "balance",
    8080,
    container(
        "balance", "haproxy:3.2-alpine", mounts={"cfg": "/usr/local/etc/haproxy"}
    ),
    vol={"cfg": "balancer"},
)
pod(
    "web",
    8080,
    container("web", "lite-web:1"),
    container(
        "metrics-web",
        "nginx/nginx-prometheus-exporter:1.4.2",
        args=["--nginx.scrape-uri=http://127.0.0.1:8081/status"],
    ),
)
acl = (
    "".join(f"allow {ipaddress.ip_network(ip)};\n" for ip in config["acl"])
    + "deny all;"
)
settings("gateway", "edge.conf", "rate.js", "waf.conf", **{"acl.conf": acl})
add(
    "Secret",
    "tls",
    stringData={
        f"tls.{ext}": (pki.directory / f"edge.{ext}").read_text()
        for ext in ("crt", "key")
    }
    | {"ca.crt": (pki.directory / "ca.crt").read_text()},
)
pod(
    "edge",
    8443,
    container(
        "edge",
        "owasp/modsecurity-crs:nginx-alpine",
        mounts={"cfg": "/config", "tls": "/tls"},
        command=["nginx", "-c", "/config/edge.conf", "-g", "daemon off;"],
    ),
    container(
        "metrics-edge",
        "nginx/nginx-prometheus-exporter:1.4.2",
        args=["--nginx.scrape-uri=http://127.0.0.1:8081/status"],
    ),
    vol={"cfg": "gateway", "tls": dict(secret=dict(secretName="tls"))},
)

targets = dict(
    notifications=8085,
    primary=9187,
    standby=9187,
    cache=9121,
    api1=8000,
    api2=8000,
    worker=8001,
    edge=9113,
    web=9113,
    hello=8080,
    balance=8404,
    linux=9100,
    grafana=3000,
    logs=2020,
)
scrape = [
    dict(job_name="prometheus", static_configs=[dict(targets=["localhost:9090"])])
]
for name, port in targets.items():
    policy("observe-" + name, name, ["prom"], [port])
    service("observe-" + name, port, name)
    scrape.append(
        dict(
            job_name=name,
            static_configs=[dict(targets=[f"observe-{name}:{port}"])],
            **(
                {"metrics_path": "/api/v1/metrics/prometheus"} if name == "logs" else {}
            ),
        )
    )
policy("observe-mq", "mq", ["prom"], [15692])
policy("observe-waf", "edge", ["prom"], [9120])
service("observe-waf", 9120, "edge")
scrape += [
    dict(job_name="waf", static_configs=[dict(targets=["observe-waf:9120"])]),
    dict(job_name="alertmanager", static_configs=[dict(targets=["alertmanager:9093"])]),
]
scrape.append(
    dict(
        job_name="mq",
        static_configs=[dict(targets=[f"mq-{i}.mq:15692" for i in range(3)])],
    )
)
pod(
    "linux",
    None,
    container(
        "linux",
        "prom/node-exporter:v1.9.1",
        mounts={"proc": "/host/proc", "sys": "/host/sys"},
        args=["--path.procfs=/host/proc", "--path.sysfs=/host/sys"],
    ),
    vol={a: dict(hostPath=dict(path="/" + a)) for a in ("proc", "sys")},
)
settings(
    "prometheus",
    "alerts.yml",
    **{
        "prometheus.yml": yaml.safe_dump(
            {
                "global": {"scrape_interval": "5s", "evaluation_interval": "5s"},
                "rule_files": ["/etc/prometheus/alerts.yml"],
                "alerting": {
                    "alertmanagers": [
                        {"static_configs": [{"targets": ["alertmanager:9093"]}]}
                    ]
                },
                "scrape_configs": scrape,
            }
        )
    },
)
pod(
    "prom",
    9090,
    container(
        "prom",
        "prom/prometheus:v3.5.0",
        mounts={"cfg": "/etc/prometheus"},
        args=[
            "--config.file=/etc/prometheus/prometheus.yml",
            "--storage.tsdb.retention.time=1d",
        ],
    ),
    vol={"cfg": "prometheus"},
)
settings(
    "grafana-source",
    **{
        "prom.yaml": yaml.safe_dump(
            dict(
                apiVersion=1,
                datasources=[
                    dict(
                        name="Replay",
                        type="prometheus",
                        url="http://prom:9090",
                        access="proxy",
                        isDefault=True,
                        uid="replay",
                    )
                ],
            )
        )
    },
)
settings(
    "dash-provider",
    **{
        "lab.yml": yaml.safe_dump(
            dict(
                apiVersion=1,
                providers=[dict(name="lab", type="file", options=dict(path="/dash"))],
            )
        )
    },
)
panels = [
    ("Доступность", "up"),
    ("Минуты", "replay_minutes_processed_total"),
    ("Закрытые сделки", "replay_trades_closed_total"),
    ("Экспорт", "replay_exports_completed_total"),
    ("Кеш", "replay_cache_total"),
    ("Балансировка", "haproxy_server_http_requests_total"),
    ("Память Redis", "redis_memory_used_bytes"),
    ("Соединения с БД", "pg_stat_database_numbackends"),
    ("Очередь", "rabbitmq_queue_messages"),
    ("HTTP запросы в секунду", 'rate(lab_edge_total{kind="requests"}[1m])'),
    ("Время ответа API, с", "haproxy_server_response_time_average_seconds"),
    ("Ошибки HTTP за 2 мин", 'increase(lab_edge_total{kind=~"4xx|5xx"}[2m])'),
    (
        "Блокировки WAF за 2 мин",
        'increase(lab_edge_total{kind=~"method|limited|type"}[2m])',
    ),
    ("Задержка репликации, с", "pg_replication_lag_seconds"),
    ("Доставка уведомлений", "replay_notifications_total"),
    ("Активные правила", 'ALERTS{alertstate="firing"}'),
]
settings(
    "dash",
    **{
        "lab.json": json.dumps(
            dict(
                title="Replay Lab",
                uid="lite",
                schemaVersion=39,
                refresh="10s",
                panels=[
                    dict(
                        id=i + 1,
                        title=t,
                        type="timeseries",
                        datasource=dict(uid="replay", type="prometheus"),
                        targets=[dict(expr=e, refId="A")],
                        gridPos=dict(x=i % 2 * 12, y=i // 2 * 8, w=12, h=8),
                    )
                    for i, (t, e) in enumerate(panels)
                ],
            )
        )
    },
)
pod(
    "grafana",
    3000,
    container(
        "grafana",
        "grafana/grafana:12.1.1",
        secret={"GF_SECURITY_ADMIN_PASSWORD": pw["grafana"]},
        mounts=dict(
            ds="/etc/grafana/provisioning/datasources",
            provider="/etc/grafana/provisioning/dashboards",
            dash="/dash",
        ),
    ),
    vol=dict(ds="grafana-source", provider="dash-provider", dash="dash"),
)

settings(
    "logs",
    **{
        "fluent-bit.conf": (infra / "fluent-bit.conf").read_text(),
        "ca.crt": (pki.directory / "ca.crt").read_text(),
    },
)
pod(
    "logs",
    None,
    container(
        "logs",
        "fluent/fluent-bit:4.0",
        env=dict(LOG_HOST=config["log_host"], LOG_PORT=config["log_port"]),
        secret={"LOG_TOKEN": pw["logs"]},
        mounts=dict(cfg="/config", journal="/var/log/pods"),
        args=["-c", "/config/fluent-bit.conf"],
    ),
    vol=dict(cfg="logs", journal=dict(hostPath=dict(path="/var/log/pods"))),
)
networks.outbound(add, resources, config)
apply()
sp.run(
    k
    + [
        "rollout",
        "restart",
        "deployment/edge",
        "deployment/logs",
        "deployment/web",
        "deployment/balance",
        "deployment/prom",
        "deployment/grafana",
        "deployment/market",
        "deployment/notifications",
        "deployment/alertmanager",
    ],
    check=True,
)
