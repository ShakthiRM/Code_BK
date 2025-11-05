# Optimized Dockerfile for Azure Pipeline Build
# Multi-stage build for smaller image size

# Stage 1: Build stage
FROM mcr.microsoft.com/azure-functions/python:4-python3.10 AS builder

# Install build dependencies
RUN apt-get update && \
    ACCEPT_EULA=Y apt-get install -y \
    msodbcsql18 \
    unixodbc-dev \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /build

# Copy requirements first for better caching
COPY requirements.txt .

# Accept build arguments for private feed authentication
ARG PIP_EXTRA_INDEX_URL
ARG FEED_ACCESSTOKEN

# Configure pip for Azure Artifacts if token provided
RUN if [ ! -z "$PIP_EXTRA_INDEX_URL" ]; then \
        pip config set global.extra-index-url $PIP_EXTRA_INDEX_URL; \
    fi

# Install Python dependencies
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Stage 2: Production stage
FROM mcr.microsoft.com/azure-functions/python:4-python3.10

# Set environment variables
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Install runtime dependencies only
RUN apt-get update && \
    ACCEPT_EULA=Y apt-get install -y \
    msodbcsql18 \
    unixodbc \
    && rm -rf /var/lib/apt/lists/*

# Copy Python packages from builder
COPY --from=builder /usr/local/lib/python3.10/site-packages /usr/local/lib/python3.10/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application files
COPY . /home/site/wwwroot

# Set working directory
WORKDIR /home/site/wwwroot

# Create non-root user for better security
RUN groupadd -r azfunc && useradd -r -g azfunc azfunc && \
    chown -R azfunc:azfunc /home/site/wwwroot

# Switch to non-root user
USER azfunc

# Health check
HEALTHCHECK --interval=30s --timeout=3s --start-period=40s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

# Expose port (Azure Functions uses 80 by default)
EXPOSE 80
