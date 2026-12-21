# Global build arg for Home Assistant Add-on multi-arch builds
ARG BUILD_ARCH=aarch64

# Debian Bookworm base required (glibc) so PlatformIO ESP32 toolchains run natively on Pi 4B & x86_64
FROM ghcr.io/home-assistant/${BUILD_ARCH}-base-debian:bookworm

WORKDIR /app

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:/opt/esphome-venv/bin:${PATH}" \
    PLATFORMIO_CORE_DIR="/data/.platformio" \
    ESPHOME_IS_HA_ADDON=true \
    ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT="1"

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 \
      python3-venv \
      python3-pip \
      python3-dev \
      build-essential \
      ca-certificates \
      curl \
      git \
      unzip \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip wheel setuptools \
    && python3 -m venv /opt/esphome-venv \
    && /opt/esphome-venv/bin/pip install --no-cache-dir --upgrade pip wheel setuptools \
    && /opt/esphome-venv/bin/pip install --no-cache-dir "esphome>=2024.12.0" \
    && ln -sf /opt/esphome-venv/bin/esphome /usr/local/bin/esphome

COPY requirements.txt ./
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY DOCS.md README.md ./
COPY lib/ ./lib/
COPY ui/ ./ui/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
