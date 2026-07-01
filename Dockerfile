FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p memory logs workspace

ENV LOG_LEVEL=INFO
EXPOSE 8000

CMD ["python", "run.py", "api"]
