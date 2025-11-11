# Variables  
REPO_NAME=gai-audience-assistant-azfunc
ACR_NAME=commercialdmsacr.azurecr.io
VERSION_TAG=staging-v1.0.24-responsible-ai
#VERSION_TAG=v2.0.10a
ACR_VERSION=$(ACR_NAME)/$(REPO_NAME):$(VERSION_TAG)
  
# Create secret files for local development
create-secrets:
	@echo "https://pypi.org/simple/" > /tmp/pip_index_url.txt
	@echo "dummy_username" > /tmp/uv_index_cap_username.txt
	@echo "dummy_password" > /tmp/uv_index_cap_password.txt
	@echo "Secret files created for local development"

# Build the Docker image with secrets (for local development)
build-with-secrets: create-secrets
	docker build \
		--secret id=pip_index_url,src=/tmp/pip_index_url.txt \
		--secret id=uv_index_cap_username,src=/tmp/uv_index_cap_username.txt \
		--secret id=uv_index_cap_password,src=/tmp/uv_index_cap_password.txt \
		--tag $(REPO_NAME) .

# Build the Docker image (fallback without secrets - will fail if secrets are required)
build:  
	docker build --tag $(REPO_NAME) .  
  
# Tag the Docker image  
tag:  
	docker tag $(REPO_NAME) $(ACR_VERSION)  
  
# Login to Azure and Azure Container Registry  
login:  
	az login --use-device-code  
	az acr login --name $(ACR_NAME)  
  
# Push the Docker image to Azure Container Registry  
push:  
	docker push $(ACR_VERSION)  
  
# Update the Azure Functions deployment  
update:  
	@echo "Please manually update the Azure Functions deployment to use the new image tag $(VERSION_TAG) via the Azure Portal."  
  
# Clean up secret files
clean-secrets:
	@rm -f /tmp/pip_index_url.txt /tmp/uv_index_cap_username.txt /tmp/uv_index_cap_password.txt
	@echo "Secret files cleaned up"

# All-in-one command to build with secrets, tag, login, push, and provide instructions for updating Azure Functions  
deploy: build-with-secrets tag push update clean-secrets

# All-in-one command using regular build (for environments where secrets are provided externally)
deploy-no-secrets: build tag push update

start: sudo systemctl start docker
  
.PHONY: build build-with-secrets create-secrets clean-secrets tag login push update deploy deploy-no-secrets