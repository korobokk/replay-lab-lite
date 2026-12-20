"""PostgreSQL outbox + idempotent consumer for durable per-session CSV exports."""

import csv
import io
import os
import time
from datetime import datetime, timezone

if not os.getenv("REPLAY_SQLITE"):
    import pika
    import psycopg
    from psycopg.rows import dict_row
from prometheus_client import Counter, start_http_server

exports = Counter("replay_exports_completed", "CSV files created")
QUEUE = "journal"


def db():
    return psycopg.connect(
        os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=4
    )


def stamp(minute, start, relative):
    if not relative:
        return datetime.fromtimestamp(minute * 60, timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
    delta = minute - start
    return f"T{'+' if delta >= 0 else '-'}{abs(delta) // 1440}d {abs(delta) // 60 % 24:02}:{abs(delta) % 60:02}"


def create_csv(c, job):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";")
    fields = "symbol side amount entry exit sl tp opened closed profit reason".split()
    writer.writerow(fields)
    rows = c.execute(
        "SELECT * FROM trades WHERE session_id=%s AND id<=%s ORDER BY id",
        (job["session_id"], job["cutoff"]),
    )
    for row in rows:
        for key in ["opened", "closed"]:
            row[key] = stamp(row[key], job["started"], job["relative"])
        writer.writerow(row[f] for f in fields)
    return stream.getvalue().encode("utf-8-sig")


def channel():
    creds = pika.PlainCredentials("lite", os.environ["MQ_PASS"])
    con = pika.BlockingConnection(
        [
            pika.ConnectionParameters(
                host,
                credentials=creds,
                socket_timeout=3,
                stack_timeout=6,
                blocked_connection_timeout=6,
            )
            for host in os.environ["MQ_HOSTS"].split(",")
        ]
    )
    ch = con.channel()
    ch.queue_declare(queue=QUEUE, durable=True, arguments={"x-queue-type": "quorum"})
    return ch


def publish():
    """Called from each API process; locks prevent duplicate sends in normal operation."""
    while True:
        try:
            ch = channel()
            ch.confirm_delivery()
            while True:
                with db() as c:
                    row = c.execute("""SELECT id FROM export_jobs WHERE status='queued'
                        AND (sent_at IS NULL OR sent_at < now()-interval '2 minutes')
                        ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
                    if row:
                        ch.basic_publish(
                            "",
                            QUEUE,
                            str(row["id"]).encode(),
                            properties=pika.BasicProperties(delivery_mode=2),
                            mandatory=True,
                        )
                        print("csv published", row["id"], flush=True)
                        c.execute(
                            "UPDATE export_jobs SET sent_at=now() WHERE id=%s",
                            (row["id"],),
                        )
                ch.connection.sleep(0.2 if row else 2)
        except Exception as exc:
            print("publisher unavailable", type(exc).__name__)
            time.sleep(4)


def consume(ch, method, props, body):
    with db() as c:
        job = c.execute(
            """SELECT j.*,s.started FROM export_jobs j JOIN sessions s ON s.id=j.session_id
                           WHERE j.id=%s AND j.status='queued' FOR UPDATE OF j""",
            (int(body),),
        ).fetchone()
        if job:
            data = create_csv(c, job)
            c.execute(
                "UPDATE export_jobs SET status='done',content=%s WHERE id=%s",
                (data, job["id"]),
            )
            exports.inc()
    if job:
        print("csv complete", job["id"], flush=True)
    ch.basic_ack(method.delivery_tag)


if __name__ == "__main__":
    start_http_server(8001)
    while True:
        try:
            ch = channel()
            ch.basic_qos(prefetch_count=1)
            ch.basic_consume(QUEUE, consume)
            ch.start_consuming()
        except Exception as exc:
            print("worker unavailable", type(exc).__name__)
            time.sleep(4)
