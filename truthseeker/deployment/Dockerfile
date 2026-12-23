# TruthSeeker API image
# Run from the repository root with: docker compose up --build

FROM python:3.13-slim

# Install system dependencies (Tesseract OCR + poppler)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first (layer caching)
COPY deployment/requirements.txt ./requirements.txt

# CPU-only PyTorch keeps the image small
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt gunicorn pytesseract Pillow

# Copy application code
COPY training/preprocess.py ./preprocess.py
COPY training/inference.py ./inference.py
COPY deployment/app.py ./app.py

# Model will be mounted as volume
ENV MODEL_PATH=/app/model
ENV PORT=5000
ENV FLASK_ENV=production

EXPOSE 5000

# One worker: the cache and rate limiter live in memory
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--timeout", "180", "app:app"]
