FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS frontend-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates nodejs npm \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

COPY backend/requirements.lock /app/requirements.lock
RUN pip3 install --no-cache-dir --break-system-packages --require-hashes -r /app/requirements.lock

RUN useradd -m -u 1000 -s /bin/bash studio \
    && mkdir -p /app /data /generated_agents /workspace \
    && chown -R studio:studio /app /data /generated_agents /workspace

COPY backend/app /app/app
COPY --from=frontend-build /frontend/dist /app/static
RUN chown -R studio:studio /app

USER studio
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]

FROM runtime AS test
USER root
COPY backend/tests /app/tests
RUN pip3 install --no-cache-dir --break-system-packages pytest==9.0.3 \
    && chown -R studio:studio /app/tests
USER studio
ENV PYTHONPATH=/app
CMD ["pytest", "-v", "/app/tests/"]
