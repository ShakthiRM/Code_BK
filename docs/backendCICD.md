# Backend Azure Functions CI/CD Pipeline Documentation

## Overview

This Azure DevOps pipeline automates the build, test, and deployment of a **Python-based Azure Functions** application. The application is containerized using Docker and deployed to Azure Functions with support for staging and production environments.

---

## Table of Contents

| Section                                                     | Description                                    |
| ----------------------------------------------------------- | ---------------------------------------------- |
| [Prerequisites](#prerequisites)                             | Azure resources and configuration requirements |
| [Azure Artifacts Setup](#azure-artifacts-setup)             | Detailed feed configuration and authentication |
| [Pipeline Architecture Flow](#pipeline-architecture-flow)   | Visual flowchart of the complete CI/CD process |
| [Pipeline Stages](#pipeline-stages)                         | Detailed breakdown of all pipeline stages      |
| [Security & Compliance](#security-&-compliance)             | 1ES templates and security scanning tools      |
| [Variables & Configuration](#variables-&-configuration)     | Variable groups and pipeline configuration     |
| [Trigger Configuration](#trigger-configuration)             | CI/PR triggers and manual overrides            |
| [Environment Strategy](#environment-strategy)               | Staging and production deployment strategy     |
| [Docker Build](#docker-build)                               | Container build process and optimization       |
| [Azure Artifacts Integration](#azure-artifacts-integration) | PyPI feed configuration and authentication     |
| [Deployment Strategy](#deployment-strategy)                 | Deployment process and rollback strategy       |
| [Monitoring & Verification](#monitoring-&-verification)     | Deployment verification and health checks      |
| [Troubleshooting](#troubleshooting)                         | Common issues and solutions                    |
| [Best Practices Implemented](#best-practices-implemented)   | Security and deployment best practices         |
| [Support & Maintenance](#support-&-maintenance)             | Contact information and support channels       |

---

## Prerequisites

### **Azure Resources Required**

- Azure Container Registry (ACR): `commercialdmsacr`
- Azure Functions App (Linux container)
- Staging slot configured on Azure Functions
- Azure DevOps service connection with appropriate permissions

### **Variable Group Configuration**

Create `ama-pipeline-vars` with:

- `RESOURCE_GROUP`
- `FUNCTION_APP_NAME`
- `UV_INDEX_CAP_USERNAME`
- `UV_INDEX_CAP_PASSWORD`

### **Azure Artifacts Feed**

- **PyPI feed**: `AMA_PublicPackage` under `AI Apps and Data Science`
- Feed permissions configured for build service account

### **Service Connections**

- Azure subscription connection: `CMR CAP Sandbox`
- Permissions: Contributor role on resource group
- Container registry: Push/pull permissions to ACR

---

## Azure Artifacts Setup

Azure Artifacts hosts private Python packages with upstream proxying to public PyPI registry. This improves build reliability, caches dependencies, and enables access control for your Azure Functions application.

### **Feed Architecture**

| Feed Name           | Type | Purpose                                     | Upstream Source |
| ------------------- | ---- | ------------------------------------------- | --------------- |
| `AMA_PublicPackage` | PyPI | Backend Azure Functions Python dependencies | PyPI.org        |

---

### **Step 1: Create Feed**

1. Navigate to **Azure DevOps** → **Artifacts** → **Create Feed**
2. Configure the feed:
   - **Name**: `AMA_PublicPackage`
   - **Scope**: Project (AI Apps and Data Science)
   - **Upstream sources**: Check "Include packages from common public sources"
3. Verify upstream sources in **Feed Settings** → **Upstream Sources** tab

---

### **Step 2: Configure Permissions**

#### **Feed Roles**

| Role                                        | Permissions                 | Assigned To                  |
| ------------------------------------------- | --------------------------- | ---------------------------- |
| **Feed Owner**                              | Full control, manage access | Admins, DevOps leads         |
| **Feed Publisher (Contributor)**            | Publish, promote packages   | CI/CD pipelines, maintainers |
| **Feed and Upstream Reader (Collaborator)** | Save packages from upstream | Advanced users               |
| **Feed Reader**                             | Read and download only      | All developers               |

#### **Grant Permissions**

1. Navigate to **Artifacts** → Select feed → **⚙️ Settings** → **Permissions**
2. Click **"Add users/groups"**
3. Assign roles:
   - **Feed Owner**: Project administrators
   - **Feed Publisher (Contributor)**: `[Project] Build Service` (required for pipelines)
   - **Feed Reader**: Development team
4. Save permissions

![Azure Artifacts Feed Permissions](./images/azure-artifacts-feed-permissions-backend.png)

**Critical**: Ensure Build Service has **Feed Publisher (Contributor)** role for pipeline authentication.

---

### **Step 3: Local Development Setup**

#### **Prerequisites**

Authenticate with Azure first:

```bash
az login
az account set --subscription "{SUBSCRIPTION_ID}"
```

#### **Backend (PyPI) Setup**

1. **Generate Personal Access Token (PAT)**:

   - Azure DevOps → Profile → **Personal Access Tokens** → **+ New Token**
   - Scopes: **Packaging** → **Read** (or **Read & write** for publishing)
   - Copy token immediately

2. **Configure `pip.conf`** (local only - **DO NOT COMMIT**):

   Set environment variable:

   ```bash
   export AZURE_ARTIFACTS_PAT="<YOUR_PAT>"
   echo 'export AZURE_ARTIFACTS_PAT="<YOUR_PAT>"' >> ~/.bashrc
   source ~/.bashrc
   ```

   Create `pip.conf` in your project root or `~/.config/pip/pip.conf` with:

   ```ini
   [global]
   index-url = https://pkgs.dev.azure.com/<organization>/<projectId>/_packaging/AMA_PublicPackage/pypi/simple/
   ```

   For authentication, use:

   ```bash
   pip config set global.index-url https://<PAT>@pkgs.dev.azure.com/<organization>/<projectId>/_packaging/AMA_PublicPackage/pypi/simple/
   ```

3. **Test**:
   ```bash
   pip install -r requirements.txt
   ```

**Git Security**:

- ❌ Never commit: `pip.conf` (contains credentials)
- ✅ Add to `.gitignore`: `pip.conf`

---

### **Step 4: Pipeline Authentication**

Pipelines use `System.AccessToken` (automatic, no PAT needed):

**PyPI**:

```yaml
- task: PipAuthenticate@1
  inputs:
    artifactFeeds: "AI Apps and Data Science/AMA_PublicPackage"
    onlyAddExtraIndex: false
```

For Docker builds, credentials are passed via BuildKit secrets (never stored in image layers):

```yaml
- task: 1ES.BuildContainerImage@1
  inputs:
    buildArguments: >-
      --secret id=pip_index_url,env=PIP_INDEX_URL
      --secret id=uv_index_cap_username,env=UV_INDEX_CAP_USERNAME
      --secret id=uv_index_cap_password,env=UV_INDEX_CAP_PASSWORD
      --build-arg PIP_EXTRA_INDEX_URL=$(artifactsFeedPypi)
```

**Dockerfile Usage**:

```dockerfile
RUN --mount=type=secret,id=pip_index_url,required=true \
    --mount=type=secret,id=uv_index_cap_username,required=true \
    --mount=type=secret,id=uv_index_cap_password,required=true \
    pip3 install -r requirements.txt
```

---

### **Troubleshooting**

| Issue                   | Solution                                                     |
| ----------------------- | ------------------------------------------------------------ |
| **401 Unauthorized**    | Regenerate PAT or verify Feed Reader permissions             |
| **Feed Not Found**      | Verify feed name, project ID, and organization in URLs       |
| **Package Not Found**   | Add upstream source (PyPI.org) in feed settings              |
| **Docker build fails**  | Ensure BuildKit secrets are properly configured in pipeline  |
| **pip install timeout** | Check network connectivity and upstream source configuration |

---

## Pipeline Architecture Flow

```mermaid
graph TD
A[Code Push/PR] --> B{Trigger}
B -->|main/develop/staging| C[Stage 1: Build & Push]

    C --> D1[Job: build_azure_functions]
    C --> D2[Job: build_phoenix_sidecar]

    D1 --> E[Checkout & Setup Python 3.11]
    E --> F[Authenticate Azure Artifacts]
    F --> G[Login to ACR]
    G --> G1[Download cross-encoder model]
    G1 --> H[Build Azure Functions image with BuildKit]
    H --> I[Push gai-audience-assistant-azfunc to ACR]

    D2 --> P1[Authenticate Azure Artifacts]
    P1 --> P2[Build Phoenix sidecar image]
    P2 --> P3[Push phoenix-sidecar to ACR]

    I --> J{Branch Decision}
    P3 --> J

    J -->|staging branch| K[Stage 2: Deploy Staging]
    J -->|main branch| L[Stage 3: Deploy Production]
    J -->|develop branch| M[Build & Push Complete]

    K --> N[Update Staging Container]
    N --> O[Restart Staging Slot]
    O --> OV[Verify Staging Image]
    OV --> OS[Deploy Phoenix Sidecar to Staging]
    OS --> Q[Staging Deployment Complete]

    L --> R{Manual Approval Required}
    R -->|Approved| S[Update Production Container]
    R -->|Rejected| T[Deployment Cancelled]
    S --> U[Restart Production]
    U --> UV[Verify Production Image]
    UV --> UP[Deploy Phoenix Sidecar to Production]
    UP --> W[Production Deployment Complete]

    style C fill:#e1f5ff,stroke:#0078d4,stroke-width:2px
    style K fill:#e8f5e9,stroke:#107c10,stroke-width:2px
    style L fill:#ffe8e8,stroke:#d13438,stroke-width:2px
    style R fill:#fff9e6,stroke:#f59e0b,stroke-width:3px
```

---

## Pipeline Stages

### **Stage 1: Build and Push Container Image**

Runs on all trigger branches (main, develop, staging). Contains two **parallel** jobs.

#### Job: `build_azure_functions`

| Step                                | Purpose                                                                     |
| ----------------------------------- | --------------------------------------------------------------------------- |
| **Checkout Code**                   | Clean checkout of source repository                                         |
| **Setup Python 3.11**               | Install Python runtime for pipeline tasks                                   |
| **Authenticate Artifacts**          | Authenticate with Azure Artifacts PyPI feed (`AMA_PublicPackage`)           |
| **Login to ACR**                    | Authenticate with Azure Container Registry using service connection         |
| **Download cross-encoder model**    | Pull `cross-encoder-ms-marco-MiniLM-L-6-v2 v1.0.0` from Azure Artifacts Universal Packages into `models/cross-encoder-ms-marco-MiniLM-L-6-v2/` |
| **Build Container Image**           | Build Docker image using `1ES.BuildContainerImage@1` with BuildKit secrets  |
| **Push to ACR**                     | Push image to `commercialdmsacr.azurecr.io` with tag `<branch>-v<buildId>`  |
| **Display Image Info**              | Output image name and tag for traceability                                  |

**Docker Build Features**:

- BuildKit secrets for secure pip authentication
- Pip extra index URL for Azure Artifacts packages
- Build cache enabled for faster builds
- Network enabled for external package downloads
- `--progress=plain` flag for full build log output

#### Job: `build_phoenix_sidecar`

Runs in parallel with `build_azure_functions`. Builds and pushes the LLM observability sidecar image.

| Step                       | Purpose                                                                          |
| -------------------------- | -------------------------------------------------------------------------------- |
| **Authenticate Artifacts** | Authenticate with Azure Artifacts PyPI feed (`AMA_PublicPackage`)                |
| **Build & Push Phoenix**   | Build `phoenix-sidecar` image from `Dockerfile.phoenix` and push to ACR via Azure CLI with BuildKit secrets |

---

### **Stage 2: Deploy to Azure Functions Staging Slot**

Triggers when: `staging` branch builds successfully

| Step                              | Purpose                                                                             |
| --------------------------------- | ----------------------------------------------------------------------------------- |
| **Deploy Container**              | Update staging slot with new container image using `az functionapp config container set --slot staging` |
| **Restart Staging Slot**          | Restart staging slot; wait 30 seconds for container initialization                  |
| **Verify Deployment**             | Validate deployed container image matches expected tag via `az webapp config container show` |
| **Deploy Phoenix Sidecar**        | Register `phoenix-sidecar` image as a sidecar container on the staging slot via ARM REST API; restarts slot to bind sidecar |

**Phoenix Sidecar Environment Variables** (staging slot):

| Variable | Value |
|---|---|
| `PHOENIX_HOST` | `0.0.0.0` |
| `PHOENIX_PORT` | `6006` |
| `PHOENIX_WORKING_DIR` | `/var/phoenix` |
| `PHOENIX_HOST_ROOT_PATH` | `/phoenix` |

**Environment**: `AMA-Backend-Staging` (no approval required)

---

### **Stage 3: Deploy to Azure Functions Production**

Triggers when: `main` branch builds successfully

| Step                              | Purpose                                                                             |
| --------------------------------- | ----------------------------------------------------------------------------------- |
| **Deploy Container**              | Update production slot with new container image using `az functionapp config container set` |
| **Restart Production**            | Restart production function app; wait 30 seconds for container initialization       |
| **Verify Deployment**             | Validate deployed container image matches expected tag via `az webapp config container show` |
| **Deploy Phoenix Sidecar**        | Register `phoenix-sidecar` image as a sidecar container on the production slot via ARM REST API; restarts app to bind sidecar |

**Phoenix Sidecar Environment Variables** (production slot):

| Variable | Value |
|---|---|
| `PHOENIX_HOST` | `0.0.0.0` |
| `PHOENIX_PORT` | `6006` |
| `PHOENIX_WORKING_DIR` | `/var/phoenix` |
| `PHOENIX_HOST_ROOT_PATH` | `/phoenix` |

**Environment**: `AMA-Backend-Production` (approval gate required)

---

## Security & Compliance

### **1ES Pipeline Template**

- Uses Microsoft's official secure pipeline template: `v1/1ES.Official.PipelineTemplate.yml@1ESPipelineTemplates`
- Enforces security best practices and compliance standards
- Uses MSSecurity-1ES build agent pools

### **Security Scans Enabled**

| Scan Type                | Status     | Purpose                                                  |
| ------------------------ | ---------- | -------------------------------------------------------- |
| **CodeQL**               | ✅ Enabled | Analyzes Python code for security vulnerabilities        |
| **Component Governance** | ✅ Enabled | Scans open-source dependencies for known vulnerabilities |
| **CredScan**             | ✅ Enabled | Detects hardcoded credentials and secrets                |
| **SDL Baseline**         | ✅ Enabled | Auto-baselining for existing SDL violations              |

### **SDL Configuration**

- **Build Agent Pool**: `MSSecurity-1ES-Ubuntu-2204` (Linux) for build and container jobs
- **Source Analysis Pool**: `MSSecurity-1ES-Windows-2022` (Windows) for SDL scans
- **CodeQL Language**: Python
- **Auto-baselining**: Enabled to track and manage existing violations
- **CodeQL on non-default branches**: Enabled when branch is `staging` (`enabledOnNonDefaultBranches: true`)
- **Component Detection Timeout**: Increased to 900 seconds to handle pip dependency resolution

---

## Variables & Configuration

### **Variable Groups**

- **`ama-pipeline-vars`**: Contains deployment configuration and secrets
  - `RESOURCE_GROUP`: Azure resource group name
  - `FUNCTION_APP_NAME`: Azure Functions app name
  - `UV_INDEX_CAP_USERNAME`: Username for uv package manager authentication
  - `UV_INDEX_CAP_PASSWORD`: Password for uv package manager authentication
  - Environment-specific credentials and settings

**Note**: `PIP_INDEX_URL` is automatically generated by the `PipAuthenticate@1` task during the build process, not stored in the variable group.

### **Pipeline Variables**

| Variable                     | Value                                                                                                              | Description                                  |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------- |
| `acrName`                    | `commercialdmsacr`                                                                                                 | Azure Container Registry name                |
| `acrLoginServer`             | `commercialdmsacr.azurecr.io`                                                                                      | ACR login server                             |
| `imageName`                  | `gai-audience-assistant-azfunc`                                                                                    | Main Azure Functions Docker image name       |
| `phoenixImageName`           | `phoenix-sidecar`                                                                                                  | Phoenix observability sidecar image name     |
| `imageTag`                   | `$(Build.SourceBranchName)-v$(Build.BuildId)`                                                                      | Dynamic image tag for all images             |
| `azureServiceConnection`     | `CMR CAP Sandbox`                                                                                                  | Azure subscription service connection        |
| `artifactsFeedPypi`          | `https://pkgs.dev.azure.com/cmr-cap/0c8dfe80-47e5-4fc5-886b-18474e180a83/_packaging/AMA_PublicPackage/pypi/simple/` | Azure Artifacts PyPI feed URL              |
| `ComponentDetection.Timeout` | `900`                                                                                                              | Component detection timeout in seconds       |

### **Docker Build Arguments**

```bash
--progress=plain
--secret id=pip_index_url,env=PIP_INDEX_URL
--secret id=uv_index_cap_username,env=UV_INDEX_CAP_USERNAME
--secret id=uv_index_cap_password,env=UV_INDEX_CAP_PASSWORD
--build-arg PIP_EXTRA_INDEX_URL=$(artifactsFeedPypi)
--build-arg FEED_ACCESSTOKEN=$(System.AccessToken)
```

---

## Trigger Configuration

### **Continuous Integration (CI)**

```yaml
Branches: main, develop, staging
```

### **Pull Request (PR)**

```yaml
Target Branches: main, develop, staging
```

### **Manual Deployment Override**

Pipeline parameter `deploymentEnvironment` allows manual selection of deployment target:

| Parameter               | Type   | Default | Options            | Description                       |
| ----------------------- | ------ | ------- | ------------------ | --------------------------------- |
| `deploymentEnvironment` | string | `dev`   | dev, staging, prod | Manual deployment target override |

---

## Environment Strategy

| Environment      | Branch    | Approval Required | Purpose                     |
| ---------------- | --------- | ----------------- | --------------------------- |
| **Build & Push** | `develop` | No                | Build and push image to ACR |
| **Staging**      | `staging` | No                | Pre-production testing      |
| **Production**   | `main`    | Yes               | Live production deployment  |

### **Deployment Decision Logic**

```
IF branch == 'main' → Deploy to Production
ELSE IF branch == 'staging' → Deploy to Staging
ELSE IF branch == 'develop' → Build and push image Only
```

---

## Docker Build

The Dockerfile targets Azure Functions with a Python 3.10 runtime:

| Component                   | Details                                                                                              |
| --------------------------- | ---------------------------------------------------------------------------------------------------- |
| **Base Image**              | `mcr.microsoft.com/azure-functions/python:4-python3.10`                                              |
| **ODBC Driver**             | `msodbcsql18` for SQL Server connectivity                                                            |
| **Dependency Installation** | Pip with BuildKit secrets + pip cache mount; `nltk` removed post-install                             |
| **Model Preloading**        | `scripts/preload_models.py` runs at image build time to cache sentence-transformers model            |
| **Startup**                 | Custom `scripts/startup.sh` set as `CMD`; pre-loads models then hands off to Azure Functions host    |
| **Working Directory**       | `/home/site/wwwroot` (Azure Functions standard)                                                      |
| **Offline Mode**            | `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` set to prevent network calls to Hugging Face at runtime |

### **Security Features**

- BuildKit secrets prevent credential leakage in image layers
- No hardcoded credentials in Dockerfile
- Environment variables for Azure Functions configuration

### **Pip Install Pattern**

```dockerfile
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
```

### **Key Dependencies**

- `azure-functions`: Core Azure Functions runtime
- `azure-functions-durable`: Durable Functions support
- `llama-index` / `llama-index-core`: LLM orchestration framework
- `llama-index-embeddings-azure-openai` / `llama-index-llms-azure-openai`: Azure OpenAI integrations
- `llama-index-vector-stores-azureaisearch`: Azure AI Search vector store
- `azure-ai-documentintelligence`: Document processing
- `azure-communication-email`: Email functionality
- `azure-search-documents`: Azure AI Search client
- `azure-storage-blob`: Blob storage access
- `pyodbc` / `sqlalchemy`: SQL Server database connectivity
- `sentence-transformers` / `torch`: Local embedding model for re-ranking
- `arize-phoenix-otel` / `openinference-instrumentation-openai` / `openinference-instrumentation-llama-index`: LLM observability via Phoenix + OpenTelemetry
- `azure-monitor-opentelemetry-exporter` / `opentelemetry-sdk` / `opentelemetry-exporter-otlp`: Telemetry export
- `jinja2`: Prompt and email template rendering
- `pydantic`: Data validation
- `aiohttp`: Async HTTP client

---

## Azure Artifacts Integration

### **PyPI Feed Configuration**

- **Feed Name**: `AMA_PublicPackage`
- **Feed Path**: `AI Apps and Data Science/AMA_PublicPackage`
- **Authentication**: PipAuthenticate task with System.AccessToken

### **Pip Configuration**

The pipeline uses BuildKit secrets and a pip cache mount to securely pass Azure Artifacts credentials and speed up repeated builds:

```dockerfile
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
```

---

## Deployment Strategy

### **Staging Deployment**

- **Target**: Azure Functions staging slot
- **Slot Name**: `staging`
- **Process**:
  1. Update container image configuration via `az functionapp config container set --slot staging`
  2. Restart staging slot (`az functionapp restart --slot staging`)
  3. Wait 30 seconds for container initialization
  4. Verify deployed image tag via `az webapp config container show --slot staging`
  5. Deploy Phoenix sidecar via ARM REST API (`PUT sitecontainers/phoenix-sidecar`)
  6. Restart staging slot to bind sidecar

### **Production Deployment**

- **Target**: Azure Functions production slot
- **Approval Gate**: Manual approval required (environment protection, `isProduction: true`)
- **Process**:
  1. Update container image configuration via `az functionapp config container set`
  2. Restart production function app (`az functionapp restart`)
  3. Wait 30 seconds for container initialization
  4. Verify deployed image tag via `az webapp config container show`
  5. Deploy Phoenix sidecar via ARM REST API (`PUT sitecontainers/phoenix-sidecar`)
  6. Restart production slot to bind sidecar

### **Rollback Strategy**

- Tagged images allow quick rollback to previous versions
- ACR retains image history for all builds
- Use Azure CLI to redeploy previous image tag

---

## Monitoring & Verification

### **Build Verification**

- Docker image successfully pushed to ACR
- Image tags include build ID for traceability
- Build output displays image name and tag

### **Deployment Verification**

Post-deployment steps verify:

- Container image version matches expected tag
- Azure Functions configuration shows correct image
- Output format: `DOCKER|<registry>/<image>:<tag>`

### **Deployment Output**

```
======================================
✅ Deployment to <environment> completed successfully!
======================================
Environment: staging/production
Function App: <app-name>
Image: <registry>/<image>:<tag>
======================================
```

---

## Troubleshooting

| Issue                           | Solution                                                         |
| ------------------------------- | ---------------------------------------------------------------- |
| **Pip authentication failure**        | Verify Azure Artifacts feed permissions and PipAuthenticate task                              |
| **Docker build secrets error**        | Ensure BuildKit is enabled and secrets are passed correctly                                   |
| **Container pull failure**            | Check ACR credentials and Azure Functions system identity                                     |
| **Deployment slot not found**         | Verify staging slot exists on Azure Functions app                                             |
| **Function app not restarting**       | Check Azure CLI credentials and resource group permissions                                    |
| **CodeQL timeout**                    | Adjust scan timeout or exclude large dependencies                                             |
| **ODBC driver install failure**       | Verify base image version and apt-get sources                                                 |
| **Phoenix sidecar not binding**       | Verify Azure Functions system identity has pull access to ACR; check ARM API response for errors |
| **Model preload failure at build**    | Ensure `scripts/preload_models.py` runs successfully; check `HF_HUB_OFFLINE` setting          |
| **Component detection timeout**       | `ComponentDetection.Timeout` is set to 900s; increase further if builds still fail             |

---

## Best Practices Implemented

✅ **Secure Secrets Management**: BuildKit secrets and pip cache mounts prevent credential exposure  
✅ **Environment Isolation**: Staging and production completely isolated  
✅ **Security Scanning**: CodeQL (including staging branch) and Component Governance on every build  
✅ **Dependency Management**: Private Azure Artifacts feed for controlled packages; Universal Packages for model artifacts  
✅ **Immutable Deployments**: Tagged images ensure reproducible deployments  
✅ **Traceability**: Build IDs and branch names in all image tags (`$(Build.SourceBranchName)-v$(Build.BuildId)`)  
✅ **Approval Gates**: Production deployments require manual approval (`isProduction: true`)  
✅ **Health Checks**: 30-second wait for container initialization after each restart  
✅ **Verification**: Post-deployment image validation via `az webapp config container show`  
✅ **LLM Observability**: Phoenix sidecar deployed alongside main container on both staging and production  
✅ **Cold-Start Mitigation**: Sentence-transformers model preloaded at image build time via `scripts/preload_models.py`

---

## Support & Maintenance

**Pipeline Owner**: Microsoft AMA Team  
**Last Updated**: June 2026  
**Pipeline File**: `azure-pipelines.yml`  
**Documentation File**: `backendCICD.md`

For questions or issues, contact the DevOps team or create a ticket in Azure DevOps.
