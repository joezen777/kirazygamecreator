# Kiro Crew + Node.js 24 (needed to build/test the React game inside the sandbox)
FROM ghcr.io/kirodotdev/kirocrew:stable
USER root
ARG NODE_VERSION=24.11.1
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates \
 && arch="$(dpkg --print-architecture)"; case "$arch" in arm64) n=arm64;; amd64) n=x64;; esac \
 && curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${n}.tar.xz" | tar -xJ -C /usr/local --strip-components=1 \
 && rm -rf /var/lib/apt/lists/* && node --version && npm --version
USER kirocrew
