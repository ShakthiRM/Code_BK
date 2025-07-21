# Variables  
REPO_NAME=gai-audience-assistant-azfunc
ACR_NAME=commercialdmsacr.azurecr.io
VERSION_TAG=v10.6.0
ACR_VERSION=$(ACR_NAME)/$(REPO_NAME):$(VERSION_TAG)
  
# Build the Docker image  
build:  
	sudo docker build --tag $(REPO_NAME) .  
  
# Tag the Docker image  
tag:  
	sudo docker tag $(REPO_NAME) $(ACR_VERSION)  
  
# Login to Azure and Azure Container Registry  
login:  
	sudo az login --use-device-code  
	sudo az acr login --name $(ACR_NAME)  
  
# Push the Docker image to Azure Container Registry  
push:  
	sudo docker push $(ACR_VERSION)  
  
# Update the Azure Functions deployment  
update:  
	@echo "Please manually update the Azure Functions deployment to use the new image tag $(VERSION_TAG) via the Azure Portal."  
  
# All-in-one command to build, tag, login, push, and provide instructions for updating Azure Functions  
deploy: build tag login push update  
  
.PHONY: build tag login push update deploy