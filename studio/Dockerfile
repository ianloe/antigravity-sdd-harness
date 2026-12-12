FROM debian:bookworm-slim AS frontend-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates nodejs npm \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /app/requirements.txt

RUN useradd -m -u 1000 -s /bin/bash studio \
    && mkdir -p /app /data /generated_agents /workspace \
    && chown -R studio:studio /app /data /generated_agents /workspace

COPY backend/ /app/
COPY --from=frontend-build /frontend/dist /app/static
RUN chown -R studio:studio /app

USER studio
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
