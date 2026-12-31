FROM python:3.15.3-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /www
COPY requirements.txt ./
# ffmpeg lets the web client play recordings in a browser.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && python -m pip install --no-cache-dir pip==26.3.1 \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check \
    && rm -rf /var/lib/apt/lists/*
COPY release_version.py app.py box_reader.py channels.py channel_scan.py picture_scan.py pvr_artwork.py stream_check.py connection.py fetch_system.py discovery.py phoenix.py phoenix_page.py phoenix_release.py positions.py tvheadend.py ./
COPY www/ ./www/
# The channel scan's results and chosen region are kept here (a volume, see docker-compose.yaml)
RUN mkdir /data && chown 1000:1000 /data
ENV DATA_DIR=/data
VOLUME /data
# A locally built pyfetchtv wheel takes precedence, including fixes with the same version.
RUN --mount=type=bind,source=local-wheels,target=/local-wheels \
    set -- /local-wheels/pyfetchtv-*.whl; \
    if [ -f "$1" ]; then \
        test "$#" -eq 1 && python -m pip install --no-index --no-deps --force-reinstall "$1" && python -m pip check; \
    fi
USER 1000:1000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/health', timeout=3).close()"]
ARG FETCHTVWEB_VERSION
ENV FETCHTVWEB_VERSION=${FETCHTVWEB_VERSION}
CMD ["python", "app.py"]
