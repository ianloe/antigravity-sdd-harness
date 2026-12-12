FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git python3 python3-pip python3-venv bash jq \
    && rm -rf /var/lib/apt/lists/*

ARG TARGETARCH
ENV AGY_VERSION=1.5.29
ENV AGY_CLI_DISABLE_AUTO_UPDATE=true

RUN set -eux; \
    if [ "$TARGETARCH" = "arm64" ]; then \
      URL="https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.29-4984632496750592/linux-arm/cli_linux_arm64.tar.gz"; \
      SHA="040fbdca9f8baac95744e03d5861229745861d694ef59c5c52d24b9fc430e31f99f3a355debac8692dde8a9f260e2a85842c9611d0df4dc52cf92149b3ec1b3b"; \
    else \
      URL="https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.29-4984632496750592/linux-x64/cli_linux_x64.tar.gz"; \
      SHA="c1a8daa2fba8a7e03d2281c524bf48ff8f76d83d8f91b8dda24d9638b913eed3c98a83bc7b2d3e46ca285ce908bc363ac0d04332a37b53ffa24bab989f892c26"; \
    fi; \
    curl -fsSL -o /tmp/agy.tar.gz "$URL"; \
    echo "$SHA  /tmp/agy.tar.gz" | sha512sum -c -; \
    tar -xzf /tmp/agy.tar.gz -C /usr/local/bin antigravity; \
    mv /usr/local/bin/antigravity /usr/local/bin/agy; \
    chmod +x /usr/local/bin/agy; \
    rm -f /tmp/agy.tar.gz

RUN useradd -m -u 1000 -s /bin/bash agent \
    && groupadd -g 1001 runner \
    && useradd -u 1001 -g 1001 -M -s /usr/sbin/nologin runner \
    && mkdir -p /home/agent/.gemini/antigravity-cli /workspace /app /run/agent \
    && chown -R agent:agent /home/agent/.gemini /workspace \
    && chown 1000:1001 /run/agent \
    && chmod 0770 /run/agent

WORKDIR /app
COPY requirements.lock /app/requirements.lock
RUN pip3 install --no-cache-dir --break-system-packages --require-hashes -r /app/requirements.lock

COPY runner.py agy_worker.py entrypoint.py /app/
RUN chown -R runner:runner /app \
    && chmod 0755 /app \
    && chmod 0640 /app/runner.py \
    && chmod 0644 /app/agy_worker.py /app/entrypoint.py

WORKDIR /workspace
EXPOSE 8090
CMD ["python3", "/app/entrypoint.py"]
