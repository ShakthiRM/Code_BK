# Backend Azure Functions CI/CD Pipeline Documentation

## Overview

This Azure DevOps pipeline automates the build, test, and deployment of a **Python-based Azure Functions** application. The application is containerized using Docker and deployed to Azure Functions with support for staging and production environments.

---

## Table of Contents

| Section                                                     | Description                                    |
| ----------------------------------------------------------- | ---------------------------------------------- |
| [Prerequisites](#prerequisites)                             | Azure resources and configuration requirements |
| [Pipeline Architecture Flow](#pipeline-architecture-flow)   | Visual flowchart of the complete CI/CD process |
| [Pipeline Stages](#pipeline-stages)                         | Detailed breakdown of all pipeline stages      |
| [Security & Compliance](#security-&-compliance)             | 1ES templates and security scanning tools      |
| [Variables & Configuration](#variables-&-configuration)     | Variable groups and pipeline configuration     |
| [Trigger Configuration](#trigger-configuration)             | CI/PR triggers and manual overrides            |
| [Environment Strategy](#environment-strategy)               | Staging and production deployment strategy     |
| [Docker Multi-Stage Build](#docker-multi-stage-build)       | Container build process and optimization       |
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

## Pipeline Architecture Flow

::: mermaid
graph TD
A[Code Push/PR] --> B{Trigger}
B -->|main/develop/staging| C[Stage 1: Build & Push]

    C --> D[Checkout Code]
    D --> E[Setup Python 3.11]
    E --> F[Authenticate Azure Artifacts]
    F --> G[Login to ACR]
    G --> H[Build Docker Image with BuildKit]
    H --> I[Push to ACR]

    I --> J{Branch Decision}

    J -->|staging branch| K[Stage 2: Deploy Staging]
    J -->|main branch| L[Stage 3: Deploy Production]
    J -->|develop branch| M[Build & Push Complete]

    K --> N[Update Staging Container]
    N --> O[Restart Staging Slot]
    O --> P[Verify Deployment]
    P --> Q[Staging Deployment Complete]

    L --> R{Manual Approval Required}
    R -->|Approved| S[Update Production Container]
    R -->|Rejected| T[Deployment Cancelled]
    S --> U[Restart Production]
    U --> V[Verify Deployment]
    V --> W[Production Deployment Complete]

    style C fill:#e1f5ff,stroke:#0078d4,stroke-width:2px
    style K fill:#e8f5e9,stroke:#107c10,stroke-width:2px
    style L fill:#ffe8e8,stroke:#d13438,stroke-width:2px
    style R fill:#fff9e6,stroke:#f59e0b,stroke-width:3px

:::

---

## Pipeline Stages

### **Stage 1: Build and Push Container Image**

Runs on all trigger branches (main, develop, staging)

| Step                       | Purpose                                                                    |
| -------------------------- | -------------------------------------------------------------------------- |
| **Checkout Code**          | Clean checkout of source repository                                        |
| **Setup Python 3.11**      | Install Python runtime for pipeline tasks                                  |
| **Authenticate Artifacts** | Authenticate with Azure Artifacts PyPI feed (`AMA_PublicPackage`)          |
| **Login to ACR**           | Authenticate with Azure Container Registry using service connection        |
| **Build Container Image**  | Build Docker image using BuildKit with secrets and pip authentication      |
| **Push to ACR**            | Push image to `commercialdmsacr.azurecr.io` with tag `<branch>-v<buildId>` |
| **Display Image Info**     | Output image name and tag for traceability                                 |

**Docker Build Features**:

- BuildKit secrets for secure pip authentication
- Pip extra index URL for Azure Artifacts packages
- Build cache enabled for faster builds
- Network enabled for external package downloads

---

### **Stage 2: Deploy to Azure Functions Staging Slot**

Triggers when: `staging` branch builds successfully

| Step                     | Purpose                                                      |
| ------------------------ | ------------------------------------------------------------ |
| **Deploy Container**     | Update staging slot with new container image using Azure CLI |
| **Restart Staging Slot** | Restart Azure Functions staging slot to pull new image       |
| **Verify Deployment**    | Validate deployed container image matches expected tag       |

**Environment**: `AMA-Backend-Staging` (no approval required)

---

### **Stage 3: Deploy to Azure Functions Production**

Triggers when: `main` branch builds successfully

| Step                   | Purpose                                              |
| ---------------------- | ---------------------------------------------------- |
| **Deploy Container**   | Update production slot with new container image      |
| **Restart Production** | Restart Azure Functions production to pull new image |
| **Verify Deployment**  | Validate deployed container image version            |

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

- **Source Analysis Pool**: Windows-based agents for specialized scanning
- **CodeQL Language**: Python
- **Auto-baselining**: Enabled to track and manage existing violations
- **CodeQL Cadence**: Set to 0 (run on every build)
- **Database Publishing**: Enabled for audit and analysis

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

| Variable                 | Value                                         | Description                   |
| ------------------------ | --------------------------------------------- | ----------------------------- |
| `acrName`                | `commercialdmsacr`                            | Azure Container Registry name |
| `acrLoginServer`         | `commercialdmsacr.azurecr.io`                 | ACR login server              |
| `imageName`              | `gai-audience-assistant-azfunc`               | Docker image name             |
| `imageTag`               | `<branch>-v<buildId>`                         | Dynamic image tag             |
| `azureServiceConnection` | `CMR CAP Sandbox`                             | Azure subscription connection |
| `artifactsFeedPypi`      | `https://pkgs.dev.azure.com/.../pypi/simple/` | Azure Artifacts PyPI feed URL |

### **Docker Build Arguments**

```bash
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

## Docker Multi-Stage Build

The Dockerfile is optimized for Azure Functions with Python 3.10 runtime:

| Component                   | Details                                                 |
| --------------------------- | ------------------------------------------------------- |
| **Base Image**              | `mcr.microsoft.com/azure-functions/python:4-python3.10` |
| **ODBC Driver**             | `msodbcsql18` for SQL Server connectivity               |
| **Dependency Installation** | Pip with BuildKit secrets for secure authentication     |
| **Working Directory**       | `/home/site/wwwroot` (Azure Functions standard)         |

### **Security Features**

- BuildKit secrets prevent credential leakage in image layers
- No hardcoded credentials in Dockerfile
- Environment variables for Azure Functions configuration

### **Key Dependencies**

- `azure-functions`: Core Azure Functions runtime
- `azure-functions-durable`: Durable Functions support
- `llama-index`: LLM orchestration framework
- `azure-ai-documentintelligence`: Document processing
- `azure-communication-email`: Email functionality
- `pyodbc`: SQL Server database connectivity

---

## Azure Artifacts Integration

### **PyPI Feed Configuration**

- **Feed Name**: `AMA_PublicPackage`
- **Feed Path**: `AI Apps and Data Science/AMA_PublicPackage`
- **Authentication**: PipAuthenticate task with System.AccessToken

### **Pip Configuration**

The pipeline uses BuildKit secrets to securely pass Azure Artifacts credentials:

```dockerfile
RUN --mount=type=secret,id=pip_index_url,required=true \
    --mount=type=secret,id=uv_index_cap_username,required=true \
    --mount=type=secret,id=uv_index_cap_password,required=true \
    pip3 install --index-url "$PIP_INDEX_URL" -r requirements.txt
```

---

## Deployment Strategy

### **Staging Deployment**

- **Target**: Azure Functions staging slot
- **Slot Name**: `staging`
- **Process**:
  1. Update container image configuration
  2. Restart staging slot
  3. Wait 30 seconds for container initialization
  4. Verify deployment

### **Production Deployment**

- **Target**: Azure Functions production slot
- **Approval Gate**: Manual approval required (environment protection)
- **Process**:
  1. Update container image configuration
  2. Restart production function app
  3. Wait 30 seconds for container initialization
  4. Verify deployment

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
| **Pip authentication failure**  | Verify Azure Artifacts feed permissions and PipAuthenticate task |
| **Docker build secrets error**  | Ensure BuildKit is enabled and secrets are passed correctly      |
| **Container pull failure**      | Check ACR credentials and Azure Functions system identity        |
| **Deployment slot not found**   | Verify staging slot exists on Azure Functions app                |
| **Function app not restarting** | Check Azure CLI credentials and resource group permissions       |
| **CodeQL timeout**              | Adjust scan timeout or exclude large dependencies                |
| **ODBC driver install failure** | Verify base image version and apt-get sources                    |

---

## Best Practices Implemented

✅ **Secure Secrets Management**: BuildKit secrets prevent credential exposure  
✅ **Environment Isolation**: Staging and production completely isolated  
✅ **Security Scanning**: CodeQL and Component Governance on every build  
✅ **Dependency Management**: Private Azure Artifacts feed for controlled packages  
✅ **Immutable Deployments**: Tagged images ensure reproducible deployments  
✅ **Traceability**: Build IDs and branch names in image tags  
✅ **Approval Gates**: Production deployments require manual approval  
✅ **Health Checks**: 30-second wait for container initialization  
✅ **Verification**: Post-deployment image validation

---

## Support & Maintenance

**Pipeline Owner**: Microsoft AMA Team  
**Last Updated**: November 2025  
**Pipeline File**: `azure-pipelines.yml`  
**Documentation File**: `backendCICD.md`

For questions or issues, contact the DevOps team or create a ticket in Azure DevOps.
