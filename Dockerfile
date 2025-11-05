FROM python:3.11-slim

LABEL maintainer="Obsidian AI Note Organizer"
LABEL description="LLM-powered note organization system for Obsidian vaults in MinIO S3"

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better layer caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY src/ /app/src/

# Copy setup scripts and templates
COPY setup.py /app/
COPY test_features.py /app/
COPY templates/ /app/templates/

# Create directories for config and logs (will be mounted)
RUN mkdir -p /app/config /app/logs

# Set Python path
ENV PYTHONPATH=/app

# Default command - run in interactive mode
CMD ["python", "-m", "src.cli"]
