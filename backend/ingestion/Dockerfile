FROM python:3.12-slim
RUN pip install --no-cache-dir "pypgstac[psycopg]==0.9.11" "stac-validator==4.7.0"
WORKDIR /app
COPY ingest.py /app/ingest.py
CMD ["python", "/app/ingest.py"]