# Kiro Crew + Node.js 24 in /usr (Crew only auto-approves program names found in trusted system dirs, not /usr/local)
ARG BASE=ghcr.io/kirodotdev/kirocrew:stable
FROM ${BASE}
USER root
ARG NODE_VERSION=24.11.1
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates openssh-client \
 && arch="$(dpkg --print-architecture)"; case "$arch" in arm64) n=arm64;; amd64) n=x64;; esac \
 && curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${n}.tar.xz" | tar -xJ -C /usr --strip-components=1 --exclude=CHANGELOG.md --exclude=LICENSE --exclude=README.md \
 && rm -rf /var/lib/apt/lists/* && node --version && npm --version
USER kirocrew
