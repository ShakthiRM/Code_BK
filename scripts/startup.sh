#!/bin/bash
set -e

# Preload sentence-transformers model at container startup
cd /home/site/wwwroot
python3 scripts/preload_models.py

# Start the Azure Functions host
exec /opt/startup/start_nonappservice.sh
