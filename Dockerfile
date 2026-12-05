ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --index-url "${PIP_INDEX_URL}" -r /app/requirements.txt \
    && pip install --index-url "${PIP_INDEX_URL}" --no-deps "rapidocr-onnxruntime>=1.4,<2.0"

COPY backend /app/backend
COPY frontend /app/frontend
COPY scripts /app/scripts
COPY pyproject.toml README.md /app/

RUN mkdir -p /app/data /app/.cache /app/frontend/assets/inquiry_media

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)" || exit 1

# uvicorn reads FORWARDED_ALLOW_IPS: only trust X-Forwarded-For from these proxy addresses.
# "*" would let any client spoof its IP (rate-limit bypass); set it to your reverse proxy's IP/CIDR.
ENV FORWARDED_ALLOW_IPS=127.0.0.1

CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
