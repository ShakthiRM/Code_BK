# Azure Function Setup Guide - Local Development

---

## 📋 Table of Contents

<table>
  <tr><th>Section</th><th>Description</th></tr>
  <tr><td><a href="#prerequisites">Prerequisites</a></td><td>Required software and systems</td></tr>
  <tr><td><a href="#windows-setup">Windows Setup</a></td><td>WSL2 and Windows configuration</td></tr>
  <tr><td><a href="#vs-code-configuration">VS Code Configuration</a></td><td>Extensions and IDE setup</td></tr>
  <tr><td><a href="#docker-integration">Docker Integration</a></td><td>Docker Desktop and WSL2 integration</td></tr>
  <tr><td><a href="#azure-access-setup">Azure Access Setup</a></td><td>Azure Portal and permissions configuration</td></tr>
  <tr><td><a href="#azure-devops-setup">Azure DevOps Setup</a></td><td>Personal Access Token (PAT) creation</td></tr>
  <tr><td><a href="#repository-clone">Repository Clone</a></td><td>Clone project from Azure DevOps</td></tr>
  <tr><td><a href="#python-environment">Python Environment</a></td><td>Python installation and virtual environment</td></tr>
  <tr><td><a href="#azure-cli-setup">Azure CLI Setup</a></td><td>Azure CLI and Developer CLI authentication</td></tr>
  <tr><td><a href="#local-configuration">Local Configuration</a></td><td>local.settings.json configuration</td></tr>
  <tr><td><a href="#running-locally">Running Locally</a></td><td>Debug and test locally</td></tr>
  <tr><td><a href="#troubleshooting">Troubleshooting</a></td><td>Common issues and solutions</td></tr>
  <tr><td><a href="#best-practices">Best Practices</a></td><td>Do's and Don'ts</td></tr>
  <tr><td><a href="#quick-reference-commands">Quick Reference Commands</a></td><td>Essential commands</td></tr>
  <tr><td><a href="#support--resources">Support & Resources</a></td><td>Helpful links</td></tr>
</table>

---

## Prerequisites

Before starting the setup, ensure you have the following:

**Required Software:**
- [VS Code](https://code.visualstudio.com/download)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Ubuntu 22.04](https://apps.microsoft.com/detail/9PN20MSR04DW?hl=en-us&gl=US&ocid=pdpshare)
- Windows 10/11 (System requirement)

---

## Windows Setup

Follow these steps to enable Windows Subsystem for Linux (WSL) and install Ubuntu.

### Step 1: Enable Windows Subsystem for Linux

1. Press **Windows Key** and search for "Turn Windows features On or Off"
2. Open the Windows Features dialog
3. Check:
   - Windows Subsystem for Linux
   - Virtual Machine Platform (required for WSL2)
4. Click OK and restart your system

### Step 2: Install Ubuntu 22.04 via WSL

1. Open PowerShell as Administrator
2. Run:
   ```
   wsl --install -d Ubuntu-22.04
   ```
3. Wait for installation to complete
4. Set Ubuntu 22.04 as default:
   ```
   wsl --set-default Ubuntu-22.04
   ```

### Step 3: Verify WSL Installation (Windows 10 Only)

If you're using Windows 10, verify and update WSL2:
```
wsl --list
wsl --set-version Ubuntu-22.04 2
```

---

## VS Code Configuration

Set up Visual Studio Code with all required extensions for Azure Function development.

### Step 1: Install Required Extensions

Install these extensions from the VS Code Marketplace:

<table>
  <tr><th>Extension</th><th>Publisher</th><th>Purpose</th></tr>
  <tr><td>WSL</td><td>Microsoft</td><td>Connect VS Code to WSL environment</td></tr>
  <tr><td>Python</td><td>Microsoft</td><td>Python development and debugging</td></tr>
  <tr><td>Docker</td><td>Microsoft</td><td>Docker container management</td></tr>
  <tr><td>Jupyter</td><td>Microsoft</td><td>Notebook support for testing</td></tr>
  <tr><td>Azure Resources</td><td>Microsoft</td><td>View and manage Azure resources</td></tr>
  <tr><td>Azure Tools</td><td>Microsoft</td><td>General Azure tooling</td></tr>
  <tr><td>Azure Functions</td><td>Microsoft</td><td>Azure Functions development</td></tr>
  <tr><td>Azure CLI Tools</td><td>Microsoft</td><td>Azure CLI support</td></tr>
</table>

### Step 2: Connect to WSL

1. Press **Ctrl + Shift + P** to open Command Palette
2. Select: "WSL: Connect to WSL"
3. Choose "Ubuntu-22.04" as your distro
4. VS Code will reload and connect to WSL

---

## Docker Integration

Configure Docker Desktop to work seamlessly with WSL2.

### Step 1: Enable WSL2 Integration in Docker

1. Open Docker Desktop
2. Go to Settings → Resources → WSL Integration
3. Enable:
   - WSL 2 based engine
   - Ubuntu-22.04 (under "Enable integration with additional distros")
4. Click Apply & Restart

### Step 2: Verify Docker Access from WSL

In VS Code terminal (connected to WSL), run:
```
docker --version
docker run hello-world
```
Both commands should execute successfully.

---

## Azure Access Setup

Configure permissions and activate required roles in Azure.

### Step 1: Activate Azure Roles

1. Go to [Azure Portal](https://portal.azure.com)
2. Search for "Privileged Identity Management"
3. Click "Manage" → "Azure resources"
4. Click "Activate role" and activate all required roles

### Step 2: Whitelist Your IP

1. In Azure Portal, find SQL Server and search 'cap-dev-dms-gai-sql' and whitelist your IP in networking.
2. Whitelist your IP here for all other resources: [CMR CAP Azure Firewall Config](https://cmr-cap-fw-app.azurewebsites.net/)

---

## Azure DevOps Setup

Create a Personal Access Token (PAT) for cloning repositories.

### Step 1: Generate Personal Access Token

1. Go to [Azure DevOps](https://dev.azure.com)
2. Click your profile icon → "User Settings" → "Personal access token"
3. Create a new token:
   - Name: Enter a descriptive name
   - Organization: cmr-cap
   - Expiration: Seven days
   - Scopes: Select all scopes for full access
4. Click "Create"

### Step 2: Save Your PAT Securely

**IMPORTANT:** Copy the generated PAT immediately - you will NOT be able to see it again!

---

## Repository Clone

Clone the project from Azure DevOps to your local machine.

### Step 1: Create Project Folder

1. Open File Explorer
2. Navigate to: Linux → Home
3. Create a new folder for your projects

### Step 2: Clone Repository in VS Code

1. Go to Azure DevOps → Repos → Files
2. Click "Clone" then clone in VS Code
3. Select the folder you created above
4. Paste your PAT when prompted
5. Click "Open" when clone completes

---

## Python Environment

Set up Python 3.10 and create a virtual environment.

### Step 1: Install Python 3.10

In VS Code terminal (WSL), run:
```
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt-get update
sudo apt-get install python3.10
sudo apt-get install python3.10-venv
python3.10 --version
```

### Step 2: Create Virtual Environment

Navigate to your project folder and run:
```
python3.10 -m venv venv
source venv/bin/activate
```

### Step 3: Install Dependencies

```
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Azure CLI Setup

Authenticate with Azure using Azure CLI and Developer CLI.

### Step 1: Install Azure CLI

```
curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash
az --version
```

### Step 2: Authenticate with Azure CLI

```
az login
```

### Step 3: Install Azure Developer CLI (Optional)

```
curl -sL https://aka.ms/install-azd.sh | sudo bash
azd auth login
```

### Step 4: Verify Authentication

```
az account show
azd config list
```

---

## Local Configuration

Configure the `local.settings.json` file with Azure resources.

### Step 1: Create `local.settings.json`

In your VS Code project root, create a new file named `local.settings.json`

### Step 2: Download Remote Settings

1. In VS Code, open the Azure extension (sidebar icon)
2. Login to Azure if prompted
3. Navigate to:
   - Resources → CMR Cap Sandbox → Function App → 'cap-dev-dms-gai-function-app' → Slots → staging
4. Right-click on "Application Settings"
5. Select "Download Remote Settings"

### Step 3: Update Configuration

After downloading, make the following changes to `local.settings.json`:
```json
{
  "IsEncrypted": false,
  "Values": {
    "AZURE_TOKEN_CREDENTIALS": "dev",
    "AZURE_CREDENTIAL_IDENTIFIER": "3",
    ...
  }
}
```
**IMPORTANT:** Change `AZURE_CREDENTIAL_IDENTIFIER` to `"3"`. Keep this file secure.

---

## Running Locally

Debug and test your Azure Functions locally.

### Step 1: Start the Local Function Runtime

In VS Code, press F5 or go to Run → Start Debugging.

You should see:
```
Azure Functions Core Tools
Worker process started and initialized.
Functions host is running...
```

### Step 2: Access Function URLs

Once running, you'll see output showing available endpoints:
```
Http Functions:
  promptflow: [GET,POST] http://localhost:7071/api/promptflow
  chat: [GET,POST] http://localhost:7071/api/chat
  ...
```

### Step 3: Test Your Functions

Use any API Service app to run the function in local. Example request:
```http
POST http://localhost:7071/api/promptflow
Content-Type: application/json

{
  "query": "Tell me about the product",
  "audiences_list": [
    {
      "audience_row_key": "audience1",
      "audience_selected": "Developers"
    }
  ],
  "task_type": "general"
}
```

---

## Troubleshooting

### Common Issues and Solutions

**WSL Not Connecting:**  
- Verify WSL is installed: `wsl --list` in PowerShell  
- Ensure Windows features are enabled (see Windows Setup)  
- Restart VS Code  
- Try: WSL: Reopen in WSL from Command Palette  

**Docker Permission Denied:**  
- Restart Docker Desktop  
- Re-enable WSL Integration (see Docker Integration)  

**Python Virtual Environment Not Activating:**  
- Verify correct folder: `cd /path/to/your/project`  
- Recreate venv:  
  ```
  rm -rf venv
  python3.10 -m venv venv
  source venv/bin/activate
  pip install -r requirements.txt
  ```

**Azure Authentication Failed:**  
- Clear old credentials: `az logout`  
- Login again: `az login`  
- Check account: `az account show`  
- If using PAT for DevOps, verify it hasn't expired  
- Verify IP is whitelisted in Azure (see Azure Access Setup)  

**local.settings.json Not Found:**  
- Create file in project root: `touch local.settings.json`  
- Download settings from Azure (see Local Configuration)  
- Never delete this file  
- Ensure AZURE_CREDENTIAL_IDENTIFIER is set to "3"  

**Port 7071 Already in Use:**  
- Stop previous function instance (F5 → Stop debugging)  
- Kill process on port 7071:  
  ```
  sudo lsof -i :7071
  sudo kill -9 <PID>
  ```
- Or use different port in local.settings.json:  
  ```json
  "AzureFunctionsPort": "7072"
  ```

---

## Best Practices

**Do's:**
- Regularly update VS Code and extensions
- Use virtual environments for each project
- Activate Azure roles before starting work
- Test locally before deploying to Azure
- Keep PAT tokens secure and rotate regularly

**Don'ts:**
- Don't commit secrets to repository
- Don't share your PAT token
- Don't work outside virtual environment
- Don't deploy without local testing
- Don't keep old PAT tokens active

---

## Quick Reference Commands

```
# WSL
wsl --install -d Ubuntu-22.04
wsl --set-default Ubuntu-22.04

# Python
python3.10 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Azure CLI
az login
az account show

# Git
git clone <repository-url>
git pull

# Docker
docker --version
docker run hello-world

# Azure Functions
func start
func azure functionapp publish <function-app-name>
```

---

## Support & Resources

<table>
  <tr><th>Resource</th><th>Link</th></tr>
  <tr><td>Azure Portal</td><td>https://portal.azure.com</td></tr>
  <tr><td>Azure DevOps</td><td>https://dev.azure.com</td></tr>
  <tr><td>VS Code Download</td><td>https://code.visualstudio.com</td></tr>
  <tr><td>Docker Desktop</td><td>https://www.docker.com/products/docker-desktop</td></tr>
  <tr><td>Azure Functions Docs</td><td>https://learn.microsoft.com/en-us/azure/azure-functions/</td></tr>
  <tr><td>WSL Documentation</td><td>https://learn.microsoft.com/en-us/windows/wsl/</td></tr>
  <tr><td>Python.org</td><td>https://www.python.org/</td></tr>
  <tr><td>Git Documentation</td><td>https://git-scm.com/doc</td></tr>
</table>