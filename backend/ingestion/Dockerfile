FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    gdal-bin \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "pypgstac[psycopg]==0.9.11" "stac-validator==4.7.0" httpx

WORKDIR /app
COPY . /app/

CMD ["sh", "-c", "python /app/ingest.py && python /app/ingest_d3.py"]