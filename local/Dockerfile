# Kiro Crew + Node.js 24 in /usr (Crew only auto-approves program names found in trusted system dirs, not /usr/local)
# + Playwright Chromium for the qa-player (system libs as root, browser as kirocrew in a path outside the
#   /home/kirocrew volume so the image copy is not hidden by the mount).
ARG BASE=ghcr.io/kirodotdev/kirocrew:stable
FROM ${BASE}
USER root
ARG NODE_VERSION=24.11.1
# Match the harness lockfile (categorysolitaire main); the harness re-runs `playwright install chromium` itself
# if main moves to a newer Playwright, so a mismatch only costs one download.
ARG PLAYWRIGHT_VERSION=1.61.0
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates openssh-client \
 && arch="$(dpkg --print-architecture)"; case "$arch" in arm64) n=arm64;; amd64) n=x64;; esac \
 && curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${n}.tar.xz" | tar -xJ -C /usr --strip-components=1 --exclude=CHANGELOG.md --exclude=LICENSE --exclude=README.md \
 && node --version && npm --version \
 && DEBIAN_FRONTEND=noninteractive npx -y "playwright@${PLAYWRIGHT_VERSION}" install-deps chromium \
 && mkdir -p "$PLAYWRIGHT_BROWSERS_PATH" && chown kirocrew:kirocrew "$PLAYWRIGHT_BROWSERS_PATH" \
 && rm -rf /var/lib/apt/lists/* /root/.npm
# AWS CLI v2 + boto3 so Crew agents can call Bedrock / Nova Act / AgentCore (credentials come from the instance role via IMDS on AWS)
RUN apt-get update && apt-get install -y --no-install-recommends unzip \
 && a="$(uname -m)" \
 && curl -fsS -o /tmp/awscliv2.zip "https://awscli.amazonaws.com/awscli-exe-linux-${a}.zip" \
 && unzip -q /tmp/awscliv2.zip -d /tmp && /tmp/aws/install -i /usr/local/aws-cli -b /usr/local/bin \
 && rm -rf /tmp/aws /tmp/awscliv2.zip /var/lib/apt/lists/* \
 && pip install --no-cache-dir boto3
# Nova Act QA player (scripts/nova-qa/run.py): SDK in its OWN venv so its pins (opentelemetry, boto3, ...) never shadow
# Kiro Crew's packages; Playwright pinned to PLAYWRIGHT_VERSION so it reuses the same Chromium build in /opt/ms-playwright.
ARG NOVA_ACT_VERSION=4.0.234.0
RUN python3 -m venv /opt/nova-act \
 && /opt/nova-act/bin/pip install --no-cache-dir --disable-pip-version-check "nova-act==${NOVA_ACT_VERSION}" "playwright==${PLAYWRIGHT_VERSION}" \
 && chown -R kirocrew:kirocrew /opt/nova-act
USER kirocrew
RUN npx -y "playwright@${PLAYWRIGHT_VERSION}" install chromium && rm -rf /home/kirocrew/.npm
