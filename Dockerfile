# For Production Deployment to Azure Functions

#### To enable ssh & remote debugging on app service change the base image to the one below  
#### FROM mcr.microsoft.com/azure-functions/python:4-python3.10-appservice  
FROM mcr.microsoft.com/azure-functions/python:4-python3.10  
  
#### Set environment variables  
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \  
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true
  
#### Install msodbcsql18  
RUN apt-get update && ACCEPT_EULA=Y apt-get install -y msodbcsql18
  
#### Copy requirements file and install Python dependencies  
COPY requirements.txt /  
RUN pip install --no-cache-dir -r /requirements.txt  
  
#### Copy application files to the working directory  
COPY . /home/site/wwwroot 