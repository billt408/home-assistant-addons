# Global build arg for Home Assistant Add-on multi-arch builds
ARG BUILD_ARCH=aarch64

# Home Assistant Python Runtime (with bashio & s6 support, zero Node/npm required)
FROM ghcr.io/home-assistant/${BUILD_ARCH}-base-python:3.12-alpine3.20

WORKDIR /app

RUN apk add --no-cache ca-certificates

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY DOCS.md README.md ./
COPY lib/ ./lib/
COPY ui/ ./ui/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
