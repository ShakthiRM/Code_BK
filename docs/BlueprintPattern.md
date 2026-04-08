# Azure Functions Blueprint Pattern — Team Guide

### What Changed

The new **Sidebar Content API** (`fetch_sidebar_content`) was built using the **Azure Functions Blueprint** pattern instead of adding code directly to `function_app.py`.

All new API endpoints going forward should follow this same pattern.

### Why

`function_app.py` is currently **3,600+ lines** with **~37 endpoints** in a single file. Adding more endpoints directly to it makes the codebase harder to maintain, review, and debug.

The Blueprint pattern lets us:

- **Isolate endpoints** into their own files — easier to read, test, and review
- **Reduce merge conflicts** — team members work in separate files
- **Improve ownership** — each Blueprint file is self-contained with its own imports, env vars, and logic

### How It Works

#### 1. Create a new Blueprint file in `blueprints/`

```python
# blueprints/bp_my_feature.py
import azure.functions as func
import json, os, logging

bp_my_feature = func.Blueprint()

MyTable = os.getenv("MyTable", "MyTable")

@bp_my_feature.function_name("my_endpoint")
@bp_my_feature.route(route="my_endpoint", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def my_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    # your logic here
    ...
```

#### 2. Register it in `function_app.py`

Add two lines after `app = func.FunctionApp(...)`:

```python
from blueprints.bp_my_feature import bp_my_feature
app.register_functions(bp_my_feature)
```

That's it. The endpoint will be available at `/api/my_endpoint`.

### Reference

- Example: [`blueprints/bp_sidebar.py`](../blueprints/bp_sidebar.py)
- Azure docs: [Azure Functions Blueprints (Python v2)](https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python?tabs=asgi%2Capplication-level&pivots=python-mode-decorators#blueprints)

### Checklist for New Endpoints

- [ ] Create `blueprints/bp_<feature>.py` with a `func.Blueprint()` instance
- [ ] Keep all endpoint logic, env vars, and helpers inside the Blueprint file
- [ ] Register the Blueprint in `function_app.py`
- [ ] Add any new env vars to `local.settings.json` (ensure consistency with schema-based patterns like `ama_db_schema`)
- [ ] Add Key Vault secrets and Function App settings for staging/production
