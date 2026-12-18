FROM python:3.13-slim
WORKDIR /app
COPY vps/requirements.txt .
RUN pip install --no-cache-dir --no-compile -r requirements.txt && pip check
COPY backend/main.py backend/engine.py backend/jobs.py backend/market.py backend/compact.py backend/compact.sql ./
COPY frontend/dist/ /app/public/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WEB_ROOT=/app/public REPLAY_SQLITE=/data/replay.db MALLOC_ARENA_MAX=2
USER 10001:10001
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000","--no-access-log","--log-level","warning","--no-server-header","--ws","websockets-sansio","--ws-max-size","65536","--limit-concurrency","24","--timeout-keep-alive","5"]
