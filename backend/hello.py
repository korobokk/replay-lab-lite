from fastapi import FastAPI, Response
from prometheus_client import Counter, generate_latest, CONTENT_TYPE_LATEST
import uvicorn

app = FastAPI()
count = Counter("hello_requests", "Greetings")


@app.get("/")
def hello():
    count.inc()
    return {"message": "hello-world"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


uvicorn.run(app, host="0.0.0.0", port=8080)
