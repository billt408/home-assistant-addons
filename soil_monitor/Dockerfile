# Stage 1: Compile React + TypeScript + Vite + Tailwind CSS UI
FROM node:22-alpine AS ui-builder

WORKDIR /ui
COPY ui/package.json ./
RUN npm install --no-audit --no-fund
COPY ui/ ./
RUN npm run build

# Stage 2: Home Assistant Python Runtime (with bashio & s6 support)
ARG BUILD_FROM=ghcr.io/home-assistant/aarch64-base-python:3.12-alpine3.20
FROM $BUILD_FROM

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY DOCS.md README.md ./
COPY lib/ ./lib/
COPY --from=ui-builder /ui/dist ./ui/dist
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
