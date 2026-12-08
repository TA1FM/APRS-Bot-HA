FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TA1FM_DATA_DIR=/data TZ=Europe/Istanbul
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates fonts-dejavu-core tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir aprslib==0.7.2 'Pillow>=11.3,<13'
WORKDIR /app
COPY bot.py web_panel.py index.html /app/
EXPOSE 8099
CMD ["python", "/app/web_panel.py"]
