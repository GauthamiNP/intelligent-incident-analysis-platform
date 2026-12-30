FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown nobody /data
COPY analyzer ./analyzer
COPY web ./web
ENV PYTHONUNBUFFERED=1
USER nobody
CMD ["uvicorn", "analyzer.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
