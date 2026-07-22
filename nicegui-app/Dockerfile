FROM ghcr.io/home-assistant/base:latest

USER root

# Install Python and NiceGUI
RUN \
  set -x \
  && apk add --no-cache python3 py3-pip \
  && pip3 install --no-cache-dir nicegui paho-mqtt --break-system-packages

# Copy your app code
COPY app /app

# Entry script
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
