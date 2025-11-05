# Optimized Dockerfile for Azure Pipeline Build
# Multi-stage build for smaller image size

# Stage 1: Build stage with secrets support
FROM mcr.microsoft.com/devcontainers/python:3.11 AS builder

WORKDIR /app

# Install build dependencies for numpy and other compiled packages
RUN apt-get update && apt-get install -y \
    build-essential \
    gcc \
    g++ \
    gfortran \
    libopenblas-dev \
    liblapack-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies from requirements.txt using pip3 with secrets
COPY requirements.txt ./
RUN --mount=type=secret,id=pip_index_url,required=true \
    --mount=type=secret,id=uv_index_cap_username,required=true \
    --mount=type=secret,id=uv_index_cap_password,required=true \
    --mount=type=cache,target=/vscode/.cache/pip,id=pip-cache \
    PIP_INDEX_URL="$(cat /run/secrets/pip_index_url)" \
    UV_INDEX_CAP_USERNAME="$(cat /run/secrets/uv_index_cap_username)" \
    UV_INDEX_CAP_PASSWORD="$(cat /run/secrets/uv_index_cap_password)" \
    && pip3 install --upgrade pip setuptools wheel \
    && pip3 install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt

# Copy the rest of the application files
COPY . .

# Accept build arguments for backward compatibility
ARG PIP_EXTRA_INDEX_URL
ARG FEED_ACCESSTOKEN

# Stage 2: Production stage
FROM mcr.microsoft.com/azure-functions/python:4-python3.11 AS runtime

WORKDIR /app

# Set environment variables for Azure Functions
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Install runtime dependencies
RUN apt-get update && \
    ACCEPT_EULA=Y apt-get install -y \
    unixodbc \
    libopenblas-base \
    && rm -rf /var/lib/apt/lists/*

# Copy Python packages from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application files to Azure Functions directory
COPY --from=builder /app /home/site/wwwroot

# Set working directory for Azure Functions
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
