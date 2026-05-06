# For Production Deployment to Azure Functions

#### To enable ssh & remote debugging on app service change the base image to the one below  
#### FROM mcr.microsoft.com/azure-functions/python:4-python3.10-appservice  
FROM mcr.microsoft.com/azure-functions/python:4-python3.10  
  
#### Set environment variables  
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \  
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1
  
#### Install msodbcsql18  
RUN apt-get update && ACCEPT_EULA=Y apt-get install -y msodbcsql18
  
#### Copy requirements file and install Python dependencies  
COPY requirements.txt /  

# RUN pip install --no-cache-dir -r /requirements.txt  


RUN --mount=type=secret,id=pip_index_url,required=true \
    --mount=type=secret,id=uv_index_cap_username,required=true \
    --mount=type=secret,id=uv_index_cap_password,required=true \
    --mount=type=cache,target=/vscode/.cache/pip,id=pip-cache \
    PIP_INDEX_URL="$(cat /run/secrets/pip_index_url)" \
    UV_INDEX_CAP_USERNAME="$(cat /run/secrets/uv_index_cap_username)" \
    UV_INDEX_CAP_PASSWORD="$(cat /run/secrets/uv_index_cap_password)" \
    && pip3 install --upgrade pip setuptools wheel \
    && pip3 install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt \
    && pip3 uninstall -y nltk
  
#### Copy application files to the working directory  
COPY . /home/site/wwwroot

#### Preload sentence-transformers model during build
#### This ensures the model is cached and available immediately on startup
#### without cold-start delays on first requests
RUN cd /home/site/wwwroot && \
    python3 scripts/preload_models.py

#### Use custom startup script to preload models at container startup
#### then hand off to the default Azure Functions host
RUN chmod +x /home/site/wwwroot/scripts/startup.sh
CMD ["/home/site/wwwroot/scripts/startup.sh"] 