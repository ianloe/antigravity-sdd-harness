FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates python3 python3-pip nodejs npm \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g 1000 studio \
    && useradd -u 1002 -g 1000 -M -s /usr/sbin/nologin preview

WORKDIR /app
COPY requirements.lock /app/requirements.lock
RUN pip3 install --no-cache-dir --break-system-packages --require-hashes -r /app/requirements.lock

COPY static_server.py server.py /app/
RUN mkdir -p /run/preview /workspace \
    && chown 1002:1000 /run/preview \
    && chmod 0770 /run/preview \
    && chmod 0755 /app \
    && chmod 0644 /app/static_server.py /app/server.py

USER preview
EXPOSE 8095
CMD ["uvicorn", "server:app", "--uds", "/run/preview/ctrl.sock", "--app-dir", "/app"]
