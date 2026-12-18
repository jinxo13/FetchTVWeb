FROM python:3.15.3-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /www
COPY requirements.txt ./
# ffmpeg lets the web client play recordings in a browser. git is only needed to fetch pyfetchtv
# from GitHub, so it is removed again in the same layer.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg git \
    && python -m pip install --no-cache-dir pip==26.3.1 \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check \
    && apt-get purge -y --auto-remove git \
    && rm -rf /var/lib/apt/lists/*
COPY app.py box_reader.py channels.py channel_scan.py stream_check.py ./
COPY www/ ./www/
# The channel scan's results and chosen region are kept here (a volume, see docker-compose.yaml)
RUN mkdir /data && chown 1000:1000 /data
ENV DATA_DIR=/data
VOLUME /data
USER 1000:1000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/health', timeout=3).close()"]
CMD ["python", "app.py"]
