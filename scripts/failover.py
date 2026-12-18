"""Single-use lab experiments. No external targets; preserve the former PGDATA directory."""

import sys
import time
import re
from lab import run, get, sql, pg, patch, crash, wait, record, stamp
from verify import Client, props


def note(*args):
    record("reliability", *args)


def database():
    old = pg()
    new = "standby" if old == "primary" else "primary"
    assert sql("select pg_is_in_recovery()", new) == "t"
    assert sql("select state from pg_stat_replication", old) == "streaming"
    a = Client()
    a.do("create", **props)
    sid = a.s["id"]
    check = f"select version from sessions where id={int(sid)}"
    wait(lambda: sql(check, new) == "0")
    note("before crash", old, "->", new, "streaming; API session replicated", sid)
    # Fence writes through the only application DB endpoint before inducing failure.
    patch("svc", "pg", {"spec": {"selector": {"app": "fenced"}}})
    start = time.monotonic()
    promoted = False
    try:
        crash(old + "-0", old)
        run("scale", "sts/" + old, "--replicas=0")
        wait(
            lambda: (
                not run("get", "pod", old + "-0", "--ignore-not-found", "-o", "name")
            )
        )
        note("former primary stopped; standby has row", sql(check, new))
        sql("select pg_promote(true,20)", new)
        assert sql("select pg_is_in_recovery()", new) == "f"
        promoted = True
        patch("svc", "pg", {"spec": {"selector": {"app": new}}})
        wait(lambda: bool(get("endpoints", "pg").get("subsets")))
        time.sleep(2)
        assert a.do("list")["sessions"][0]["id"] == sid
        a.do("chart", sid=sid)
        a.do("order", side="long", amount="100")
        assert sql(check, new) == "1"
        note(
            "post-promotion read and API order",
            sid,
            "version 1; observed seconds",
            round(time.monotonic() - start, 2),
        )
        a.do("finish")
    finally:
        if promoted:
            # Bootstrap a different directory; never overwrite the old data.
            replacement = "/var/lib/postgresql/data/rejoin_" + stamp.lower()
            run(
                "set",
                "env",
                "sts/" + old,
                "--containers=" + old,
                "MODE=replica",
                "PGDATA=" + replacement,
            )
            run("scale", "sts/" + old, "--replicas=1")
            wait(
                lambda: (
                    sql("select state from pg_stat_replication", new) == "streaming"
                ),
                80,
            )
            note("replication restored", new, "->", old, "former data retained")


def quorum(host):
    text = run(
        "exec",
        host,
        "--",
        "rabbitmq-queues",
        "-n",
        "rabbit@" + host + ".mq",
        "quorum_status",
        "journal",
    )
    text = re.sub(r"\x1b(?:\[[0-9;]*m|\([0B])", "", text)
    rows = [
        line for line in text.splitlines() if "rabbit@mq-" in line and "voter" in line
    ]
    return {
        re.search(r"rabbit@(mq-\d)", line).group(1): "leader"
        if "leader" in line
        else "follower"
        for line in rows
    }


def broker():
    a = Client()
    a.do("create", **props)
    a.do("order", side="long", amount="100")
    a.do("finish")
    states = quorum("mq-0")
    assert len(states) == 3 and "leader" in states.values()
    leader = next(h for h in states if states[h] == "leader")
    observer = next(h for h in states if h != leader)
    run("scale", "deploy/worker", "--replicas=0")
    try:
        wait(lambda: not run("get", "pod", "-l", "app=worker", "-o", "name"))
        jid = a.do("export")["jobs"][0]["id"]
        wait(
            lambda: (
                sql(
                    f"select status from export_jobs where id={int(jid)} and sent_at is not null"
                )
                == "queued"
            )
        )
        note("confirmed job", jid, "paused consumer", states)
        crash(leader, "mq")
        wait(
            lambda: any(
                h != leader and r == "leader" for h, r in quorum(observer).items()
            )
        )
        note("after crash", quorum(observer))
        jid2 = a.do("export")["jobs"][0]["id"]
        wait(
            lambda: (
                sql(
                    f"select status from export_jobs where id={int(jid2)} and sent_at is not null"
                )
                == "queued"
            )
        )
    finally:
        run("scale", "deploy/worker", "--replicas=1")
    wait(lambda: all(j["status"] == "done" for j in a.do("journal")["jobs"]))
    assert a.do("download", job=jid)["csv"] == a.do("download", job=jid2)["csv"]
    note("both exports completed and match", jid, jid2)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        dict(database=database, broker=broker)[arg]()
