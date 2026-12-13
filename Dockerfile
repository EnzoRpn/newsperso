FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Briefing vocal Piper (optionnel) : INSTALL_PIPER=true dans .env puis rebuild
ARG INSTALL_PIPER=false
RUN if [ "$INSTALL_PIPER" = "true" ]; then pip install --no-cache-dir piper-tts; fi

COPY backend/app ./app

RUN groupadd -g 1000 newsperso && useradd -u 1000 -g newsperso -m newsperso \
    && mkdir -p /data && chown newsperso:newsperso /data
USER newsperso

VOLUME /data
EXPOSE 8420

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8420/api/status', timeout=4).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8420"]
