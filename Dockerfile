FROM python:3.15.3-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /www
COPY requirements.txt ./
COPY vendor/ ./vendor/
RUN (cd vendor && sha256sum -c SHA256SUMS) \
    && python -m pip install --no-cache-dir pip==26.3.1 \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check
COPY app.py ./
COPY www/ ./www/
USER 1000:1000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/health', timeout=3).close()"]
CMD ["python", "app.py"]
