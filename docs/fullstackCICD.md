# Fullstack CI/CD Pipeline Documentation

## Overview

This Azure DevOps pipeline automates the build, test, and deployment of a fullstack application consisting of a **React frontend** (TypeScript/Vite) and **Django backend** (Python 3.12). The application is containerized using Docker and deployed to Azure Web Apps with support for staging and production environments.

---

## Table of Contents

| Section                                                   | Description                                    |
| --------------------------------------------------------- | ---------------------------------------------- |
| [Prerequisites](#prerequisites)                           | Azure resources and configuration requirements |
| [Azure Artifacts Setup](#azure-artifacts-setup)           | Detailed feed configuration and authentication |
| [Pipeline Architecture Flow](#pipeline-architecture-flow) | Visual flowchart of the complete CI/CD process |
| [Pipeline Stages](#pipeline-stages)                       | Detailed breakdown of all pipeline stages      |
| [Security & Compliance](#security-&-compliance)           | 1ES templates and security scanning tools      |
| [Variables & Configuration](#variables-&-configuration)   | Variable groups and pipeline configuration     |
| [Trigger Configuration](#trigger-configuration)           | CI/PR triggers and manual overrides            |
| [Environment Strategy](#environment-strategy)             | Staging and production deployment strategy     |
| [Docker Multi-Stage Build](#docker-multi-stage-build)     | Container build process and optimization       |
| [Key Deployment Features](#key-deployment-features)       | Zero-downtime deployment and rollback strategy |
| [Monitoring & Verification](#monitoring-&-verification)   | Deployment verification and health checks      |
| [Troubleshooting](#troubleshooting)                       | Common issues and solutions                    |
| [Best Practices Implemented](#best-practices-implemented) | Security and deployment best practices         |
| [Support & Maintenance](#support-&-maintenance)           | Contact information and support channels       |

---

## Prerequisites

### **Azure Resources Required**

- Azure Container Registry (ACR)
- Azure Web App for Containers
- Staging deployment slot (for staging environment)
- Azure DevOps service connection with appropriate permissions

### **Variable Group Configuration**

Create `fullstack-app-pipeline-vars` with:

- `prodWebAppName`
- `resourceGroupName`
- `stagingSlotName`
- `VITE_BASE_API_URL_PROD`
- `VITE_BASE_API_URL_STAGING`
- `VITE_APP_CLIENT_ID`
- `VITE_APP_TENANT_ID`
- `VITE_APP_REDIRECT_URL_PROD`
- `VITE_APP_REDIRECT_URL_STAGING`

### **Azure Artifacts Feeds**

- **npm feed**: `AMA_fullstack_frontend`
- **PyPI feed**: `AMA_fullstack_backend`

---

## Azure Artifacts Setup

Azure Artifacts hosts private packages (npm & PyPI) with upstream proxying to public registries. This improves build reliability, caches dependencies, and enables access control.

### **Feed Architecture**

| Feed Name                | Type | Purpose                                | Upstream Source |
| ------------------------ | ---- | -------------------------------------- | --------------- |
| `AMA_fullstack_frontend` | npm  | Frontend React/TypeScript dependencies | npmjs.org       |
| `AMA_fullstack_backend`  | PyPI | Backend Django/Python dependencies     | PyPI.org        |

---

### **Step 1: Create Feeds**

1. Navigate to **Azure DevOps** → **Artifacts** → **Create Feed**
2. Configure each feed:
   - **Name**: `AMA_fullstack_frontend` (npm) or `AMA_fullstack_backend` (PyPI)
   - **Scope**: Project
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
4. Save and repeat for both feeds

![Azure Artifacts Feed Permissions](./images/azure-artifacts-feed-permissions.png)

**Critical**: Ensure Build Service has **Feed Publisher (Contributor)** role for pipeline authentication.

---

### **Step 3: Local Development Setup**

#### **Prerequisites**

Authenticate with Azure first:

```bash
az login
az account set --subscription "{SUBSCRIPTION_ID}"
```

#### **Frontend (npm) Setup**

1. **Generate Personal Access Token (PAT)**:

   - Azure DevOps → Profile → **Personal Access Tokens** → **+ New Token**
   - Scopes: **Packaging** → **Read** (or **Read & write** for publishing)
   - Copy token immediately

2. **Configure Authentication**:

   The `.npmrc` file can be committed to Git. For local authentication, use:

   ```bash
   cd frontend
   vsts-npm-auth -config .npmrc
   ```

   This enables npm to use the `.npmrc` file for downloading packages.

   **Alternative**: Create `npmrc.user` with PAT credentials for local authentication (contains sensitive credentials - **DO NOT COMMIT**).

3. **Test**:
   ```bash
   npm install
   ```

**Git Security**:

- ✅ Commit: `.npmrc` (feed configuration only)
- ❌ Never commit: `npmrc.user` (contains PAT credentials)

---

#### **Backend (PyPI) Setup**

1. **Generate PAT** (same as above, ensure **Packaging** → **Read** scope)

2. **Configure `pip.conf`** (local only - **DO NOT COMMIT**):

   Set environment variable:

   ```bash
   export AZURE_ARTIFACTS_PAT="<YOUR_PAT>"
   echo 'export AZURE_ARTIFACTS_PAT="<YOUR_PAT>"' >> ~/.bashrc
   source ~/.bashrc
   ```

   Create `backend/pip.conf` with:

   ```properties
   [global]
   index-url=https://build:${AZURE_ARTIFACTS_PAT}@pkgs.dev.azure.com/<ORG>/<PROJECT_ID>/_packaging/<FEED_NAME>/pypi/simple/
   ```

3. **Test**:
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

**Git Security**:

- ❌ Never commit: `pip.conf` (contains credentials)
- ✅ Add to `.gitignore`: `backend/pip.conf`

---

### **Step 4: Pipeline Authentication**

Pipelines use `System.AccessToken` (automatic, no PAT needed):

**npm**:

```yaml
- task: npmAuthenticate@0
  inputs:
    workingFile: "frontend/.npmrc"
```

**PyPI**:

```yaml
- task: PipAuthenticate@1
  inputs:
    artifactFeeds: "{PROJECT_ID}/{FEED_NAME}"
```

For Docker builds, credentials are passed via BuildKit secrets (never stored in image layers).

---

### **Troubleshooting**

| Issue                   | Solution                                                     |
| ----------------------- | ------------------------------------------------------------ |
| **401 Unauthorized**    | Regenerate PAT or verify Feed Reader permissions             |
| **Feed Not Found**      | Verify feed name, project ID, and organization in URLs       |
| **vsts-npm-auth fails** | Run `az login` first, ensure PAT has Packaging scope         |
| **Package Not Found**   | Add upstream source (npmjs.org/PyPI.org) in feed settings    |
| **Docker build fails**  | Ensure `pip.conf` is created in pipeline before Docker build |

---

## Pipeline Architecture Flow

::: mermaid
graph TD
A[Code Push/PR] --> B{Trigger}
B -->|main/staging/feat/fix| C[Stage 1: Validate]

    C --> D[Frontend Validation]
    C --> E[Backend Validation]

    D --> F[Install npm dependencies]
    F --> G[Run ESLint]

    E --> H[Install pip dependencies]
    H --> I[Django system check]

    G --> J{Branch Check}
    I --> J

    J -->|main or staging| K[Stage 2: Build & Push]
    J -->|feature/fix| L[End - Validation Only]

    K --> M[Authenticate Azure Artifacts]
    M --> N[Create pip.conf for Docker]
    N --> O[Build Multi-stage Docker Image]
    O --> P[Push to ACR]

    P --> Q{Environment Decision}

    Q -->|staging branch| R[Stage 3: Deploy Staging]
    Q -->|main branch| S[Stage 4: Deploy Production]

    R --> T[Update Container Image]
    T --> U[Update App Settings]
    U --> V[Restart Staging Slot]
    V --> W[Verify Deployment]

    S --> AB{Manual Approval Required}
    AB -->|Approved| X[Update Container Image]
    AB -->|Rejected| AC[Deployment Cancelled]
    X --> Y[Update App Settings]
    Y --> Z[Restart Production]
    Z --> AA[Verify Deployment]

    style C fill:#e1f5ff,stroke:#0078d4,stroke-width:2px
    style K fill:#fff4e1,stroke:#ff8c00,stroke-width:2px
    style R fill:#e8f5e9,stroke:#107c10,stroke-width:2px
    style S fill:#ffe8e8,stroke:#d13438,stroke-width:2px
    style AB fill:#fff9e6,stroke:#f59e0b,stroke-width:3px

:::

---

## Pipeline Stages

### **Stage 1: Validate**

Runs on all branches (main, staging, feature, fix branches)

| Job                     | Purpose                                 | Key Steps                                                                                                                                        |
| ----------------------- | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Frontend Validation** | Validates React/TypeScript code quality | • Install Node.js 20<br>• Authenticate with Azure Artifacts (npm)<br>• Run `npm ci` to install dependencies<br>• Execute ESLint for code linting |
| **Backend Validation**  | Validates Django/Python code            | • Install Python 3.12<br>• Authenticate with Azure Artifacts (PyPI)<br>• Install pip dependencies<br>• Run `python manage.py check`              |

**Outcome**: Ensures code quality before proceeding to build/deploy stages.

---

### **Stage 2: Build and Push Container**

Runs only on `main` and `staging` branches

| Step                          | Description                                                                                                                                       |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Authentication**            | Authenticate with Azure Artifacts for both npm and PyPI feeds                                                                                     |
| **Create pip.conf**           | Generate pip configuration file with authenticated credentials for Docker build secrets                                                           |
| **Docker Build**              | Build multi-stage Docker image with:<br>• Frontend build (Node.js 20)<br>• Backend dependencies (Python 3.12)<br>• Production-ready runtime image |
| **Environment-specific Args** | Inject build arguments based on branch:<br>• `main` → Production URLs<br>• `staging` → Staging URLs                                               |
| **Push to ACR**               | Push image to Azure Container Registry with tags:<br>• `<branch>-v<buildId>`<br>• `latest`                                                        |

**Docker Build Args**: `VITE_BASE_API_URL`, `VITE_APP_CLIENT_ID`, `VITE_APP_TENANT_ID`, `VITE_APP_REDIRECT_URL`, etc.

---

### **Stage 3: Deploy to Staging**

Triggers when: `staging` branch or manual override

| Step                    | Purpose                                                      |
| ----------------------- | ------------------------------------------------------------ |
| **Update Container**    | Update main application container image using Azure REST API |
| **Update App Settings** | Configure staging-specific settings (environment variables)  |
| **Restart Slot**        | Restart staging deployment slot to pull new image            |
| **Verify Deployment**   | Validate container image version matches expected tag        |

**Environment**: `AMA-Fullstack-Staging`

---

### **Stage 4: Deploy to Production**

Triggers when: `main` branch or manual override

| Step                    | Purpose                                                |
| ----------------------- | ------------------------------------------------------ |
| **Update Container**    | Update production container image using Azure REST API |
| **Update App Settings** | Configure production-specific settings                 |
| **Restart App**         | Restart production web app to pull new image           |
| **Verify Deployment**   | Validate deployed container image                      |

**Environment**: `AMA-Fullstack-Production` (approval gate required)

---

## Security & Compliance

### **1ES Pipeline Template**

- Uses Microsoft's official secure pipeline template: `1ES.Official.PipelineTemplate.yml@1ESPipelineTemplates`
- Enforces security best practices and compliance standards
- Uses MSSecurity-1ES build agent pools

### **Security Scans Enabled**

| Scan Type                | Status      | Purpose                                                          |
| ------------------------ | ----------- | ---------------------------------------------------------------- |
| **CodeQL**               | ✅ Enabled  | Analyzes JavaScript and Python code for security vulnerabilities |
| **Component Governance** | ✅ Enabled  | Scans open-source dependencies for known vulnerabilities         |
| **CredScan**             | ✅ Enabled  | Detects hardcoded credentials and secrets                        |
| **BinSkim**              | ❌ Disabled | Not applicable for interpreted languages                         |
| **PoliCheck**            | ❌ Disabled | Not applicable                                                   |

### **SDL Configuration**

- **Source Analysis Pool**: Windows-based agents for specialized scanning
- **Auto-baselining**: Enabled to track and manage existing violations
- **Suppression File**: `.config/CredScanSuppressions.json` for false positives

---

## Variables & Configuration

### **Variable Groups**

- **`fullstack-app-pipeline-vars`**: Contains deployment configuration
  - `prodWebAppName`: Production web app name
  - `resourceGroupName`: Azure resource group
  - `stagingSlotName`: Staging deployment slot name
  - Environment-specific URLs and credentials

### **Pipeline Variables**

| Variable                 | Value                         | Description                   |
| ------------------------ | ----------------------------- | ----------------------------- |
| `acrName`                | `commercialdmsacr`            | Azure Container Registry name |
| `acrLoginServer`         | `commercialdmsacr.azurecr.io` | ACR login server              |
| `imageName`              | `ama-fullstack`               | Docker image name             |
| `imageTag`               | `<branch>-v<buildId>`         | Dynamic image tag             |
| `azureServiceConnection` | `CMR CAP Sandbox`             | Azure subscription connection |
| `pythonVersion`          | `3.12`                        | Python runtime version        |
| `nodeVersion`            | `20.x`                        | Node.js version               |

---

## Trigger Configuration

### **Continuous Integration (CI)**

```yaml
Branches: main, staging, feat/*, fix/*
```

### **Pull Request (PR)**

```yaml
Target Branches: main, staging
```

### **Manual Deployment Override**

Pipeline parameter `deploymentEnvironment` allows manual selection of deployment target:

| Parameter               | Type   | Default | Options                  | Description                       |
| ----------------------- | ------ | ------- | ------------------------ | --------------------------------- |
| `deploymentEnvironment` | string | `auto`  | auto, dev, staging, prod | Manual deployment target override |

---

## Environment Strategy

| Environment    | Branch    | Approval Required | Purpose                    |
| -------------- | --------- | ----------------- | -------------------------- |
| **Validation** | All       | No                | Code quality checks        |
| **Staging**    | `staging` | No                | Pre-production testing     |
| **Production** | `main`    | Yes               | Live production deployment |

### **Environment Decision Logic**

```
IF branch == 'main' → Deploy to Production
ELSE IF branch == 'staging' → Deploy to Staging
ELSE → Validate only (no deployment)
```

---

## Docker Multi-Stage Build

The pipeline uses a 3-stage Dockerfile for optimized image size and security:

| Stage                       | Base Image    | Purpose                                              |
| --------------------------- | ------------- | ---------------------------------------------------- |
| **Stage 1: Frontend Build** | `nodejs:20`   | Build React/Vite application                         |
| **Stage 2: Backend Build**  | `python:3.12` | Install Python dependencies                          |
| **Stage 3: Production**     | `python:3.12` | Minimal runtime image with both frontend and backend |

### **Security Features**

- Non-root user (`appuser`) for runtime
- BuildKit secrets for pip authentication (credentials never stored in layers)
- Health check endpoint configured
- Minimal runtime dependencies

---

## Key Deployment Features

### **Sidecar Container Preservation**

The pipeline uses Azure REST API to update **only the main container**, preserving any sidecar containers (e.g., monitoring, logging agents).

### **Zero-Downtime Deployment**

- Staging slot for pre-production validation
- Graceful container restart with health checks
- Post-deployment verification

### **Rollback Strategy**

- Tagged images allow quick rollback to previous versions
- ACR retains image history for all builds

---

## Monitoring & Verification

### **Build Verification**

- Docker image successfully pushed to ACR
- Image tags include build ID for traceability

### **Deployment Verification**

- Container image version check post-deployment
- App settings validation
- Health endpoint monitoring (configured in Dockerfile)

### **Deployment Output**

Pipeline logs display:

- Environment deployed to
- Web app name and resource group
- Container image tag
- Deployment timestamp

---

## Troubleshooting

| Issue                           | Solution                                                      |
| ------------------------------- | ------------------------------------------------------------- |
| **Build fails on npm install**  | Verify Azure Artifacts npm feed authentication                |
| **pip install fails in Docker** | Ensure `pip.conf` is correctly generated with `PIP_INDEX_URL` |
| **Deployment slot not found**   | Verify `stagingSlotName` variable is set correctly            |
| **Container not updating**      | Check ACR credentials and image pull configuration            |
| **CodeQL scan timeout**         | Adjust scan timeout or exclude large dependencies             |

---

## Best Practices Implemented

✅ **Separation of Concerns**: Validation, build, and deployment are separate stages  
✅ **Environment Isolation**: Staging and production are completely isolated  
✅ **Security Scanning**: Multiple SDL tools ensure code compliance  
✅ **Dependency Management**: Private Azure Artifacts feeds for controlled packages  
✅ **Image Optimization**: Multi-stage builds reduce final image size  
✅ **Immutable Deployments**: Tagged images ensure reproducible deployments  
✅ **Least Privilege**: Non-root container execution  
✅ **Traceability**: Build IDs, commit SHAs, and labels track all deployments

---

## Support & Maintenance

**Pipeline Owner**: Microsoft AMA Team  
**Last Updated**: November 2025  
**Pipeline File**: `azure-pipelines.yml`  
**Documentation File**: `fullstackCICD.md`

For questions or issues, contact the DevOps team or create a ticket in Azure DevOps.
