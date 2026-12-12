FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates python3 python3-pip python3-pytest nodejs npm \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g 1001 checker-svc \
    && useradd -u 1001 -g 1001 -M -s /usr/sbin/nologin checker-svc \
    && groupadd -g 1002 checker-exec \
    && useradd -u 1002 -g 1002 -M -s /usr/sbin/nologin checker-exec

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /app/requirements.txt

COPY worker.py server.py entrypoint.py /app/
RUN mkdir -p /run/checker /workspace \
    && chown 1002:1001 /run/checker \
    && chmod 0770 /run/checker \
    && chmod 0755 /app \
    && chmod 0644 /app/worker.py /app/server.py /app/entrypoint.py

EXPOSE 8091
CMD ["python3", "/app/entrypoint.py"]
