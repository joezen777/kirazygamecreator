# AgentCore Runtime image (linux/arm64, required by AgentCore Runtime) for the agentcore-browser QA harness variant.
# Build: scripts/agentcore-qa/deploy.sh (never by hand with secrets; the image holds no credentials).
FROM public.ecr.aws/docker/library/node:22-bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git python3 python3-venv ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# GAME half: categorysolitaire (public). Baked for its dependencies; server.mjs re-fetches the requested ref per run.
ARG CS_REMOTE=https://github.com/joezen777/categorysolitaire.git
ARG CS_REF=main
RUN git clone --quiet --depth 1 --branch "${CS_REF}" "${CS_REMOTE}" /opt/cs

# Python: the AgentCore Browser bridge (scripts/qa/agentcore_bridge.py) pins its SDK in qa/requirements-agentcore.txt.
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -q -r /opt/cs/qa/requirements-agentcore.txt

# Node: only what the harness imports at run time. Playwright at the version categorysolitaire locks (no browser
# download: the browser is AgentCore Browser over CDP), plus the Bedrock SDK version harness.json pins.
RUN cd /opt/cs \
 && PW=$(node -p "require('./package-lock.json').packages['node_modules/playwright'].version") \
 && BR=$(node -p "require('./qa-harness-agentcore-browser/harness.json').runtime_dependencies.node['@aws-sdk/client-bedrock-runtime']") \
 && mkdir /tmp/deps && cd /tmp/deps && npm init -y >/dev/null \
 && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install --no-audit --no-fund --loglevel=error "playwright@${PW}" "@aws-sdk/client-bedrock-runtime@${BR}" \
 && mv node_modules /opt/cs/node_modules && rm -rf /tmp/deps

# PLATFORM half: the runtime server.
WORKDIR /app
COPY package.json /app/
RUN npm install --no-audit --no-fund --loglevel=error --omit=dev
COPY server.mjs /app/

RUN chown -R node:node /opt/cs /app
USER node
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 QA_PYTHON=/opt/venv/bin/python CS_REPO=/opt/cs RUN_ROOT=/tmp/runs NODE_ENV=production
EXPOSE 8080
CMD ["node", "/app/server.mjs"]
