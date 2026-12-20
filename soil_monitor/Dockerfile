# Global build args must appear before the first FROM so Buildx shares them across stages
ARG BUILD_ARCH=aarch64

# Stage 1: Compile React + TypeScript + Vite + Tailwind CSS UI
FROM node:22-alpine AS ui-builder

WORKDIR /ui
COPY ui/package.json ./
RUN NODE_OPTIONS="--dns-result-order=ipv4first --no-network-family-autoselection" \
    npm install --no-audit --no-fund \
      --maxsockets=3 \
      --fetch-retries=6 \
      --fetch-retry-mintimeout=10000 \
      --fetch-retry-maxtimeout=120000 \
      --fetch-timeout=300000
COPY ui/ ./
RUN npm run build

# Stage 2: Home Assistant Python Runtime (with bashio & s6 support)
FROM ghcr.io/home-assistant/${BUILD_ARCH}-base-python:3.12-alpine3.20

WORKDIR /app

RUN apk add --no-cache ca-certificates

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY DOCS.md README.md ./
COPY lib/ ./lib/
COPY --from=ui-builder /ui/dist ./ui/dist
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
