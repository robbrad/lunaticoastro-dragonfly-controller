# Python 3.12 is what the bridge has run on since 2024; pin the minor version so
# a rebuild doesn't silently move to a new interpreter.
FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .

RUN apk add --no-cache gcc musl-dev libffi-dev openssl-dev \
    && pip install --no-cache-dir -r requirements.txt \
    && apk del gcc musl-dev libffi-dev openssl-dev

COPY . .

EXPOSE 8080

# /health returns 503 when the Dragonfly isn't answering, so `docker ps` shows that too.
HEALTHCHECK --interval=60s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=8)"

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
