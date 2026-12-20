"""Mirror every permitted in-cluster flow on egress. Isolate unknown pods, too."""

import ipaddress
import re
import subprocess as sp


def selector(app):
    return {"podSelector": {"matchLabels": {"app": app}}}


def outside(host):
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", host):
        raise ValueError("Invalid receiver host")
    if host == "host.docker.internal":
        hosts = sp.check_output(
            ["docker", "exec", "k3d-lite-server-0", "cat", "/etc/hosts"], text=True
        )
        for line in hosts.splitlines():
            if "host.k3d.internal" in line.split()[1:]:
                return str(ipaddress.IPv4Address(line.split()[0]))
    raise ValueError("Set log_host to the private IPv4 of the receiver")


def outbound(add, resources, config):
    paths = {}
    for item in resources:
        if item["kind"] != "NetworkPolicy":
            continue
        spec = item["spec"]
        for rule in spec.get("ingress", []):
            for source in rule["from"]:
                if "podSelector" in source:
                    app = source["podSelector"]["matchLabels"]["app"]
                    peer = {"podSelector": spec["podSelector"]}
                    paths.setdefault(app, []).append(
                        {"to": [peer], "ports": rule["ports"]}
                    )
    paths["market"] = [
        {
            "to": [
                {
                    "ipBlock": {
                        "cidr": "0.0.0.0/0",
                        "except": [
                            "0.0.0.0/8",
                            "10.0.0.0/8",
                            "100.64.0.0/10",
                            "127.0.0.0/8",
                            "169.254.0.0/16",
                            "172.16.0.0/12",
                            "192.168.0.0/16",
                            "224.0.0.0/4",
                            "240.0.0.0/4",
                        ],
                    }
                }
            ],
            "ports": [{"port": 443, "protocol": "TCP"}],
        }
    ]
    paths["logs"] = [
        {
            "to": [{"ipBlock": {"cidr": outside(config["log_host"]) + "/32"}}],
            "ports": [{"port": config["log_port"], "protocol": "TCP"}],
        }
    ]
    dns = {
        "to": [
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                },
                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
            }
        ],
        "ports": [{"port": 53, "protocol": t} for t in ("UDP", "TCP")],
    }
    for app, flows in paths.items():
        add(
            "NetworkPolicy",
            "out-" + app,
            "networking.k8s.io/v1",
            spec={**selector(app), "policyTypes": ["Egress"], "egress": [dns, *flows]},
        )
    add(
        "NetworkPolicy",
        "deny-outbound",
        "networking.k8s.io/v1",
        spec={"podSelector": {}, "policyTypes": ["Egress"]},
    )
