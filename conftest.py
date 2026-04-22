"""Root conftest — loads local.settings.json so pytest has the same env vars as func host start."""

import json
import os

settings_path = os.path.join(os.path.dirname(__file__), "local.settings.json")
if os.path.exists(settings_path):
    with open(settings_path) as f:
        settings = json.load(f)
    for key, value in settings.get("Values", {}).items():
        os.environ.setdefault(key, str(value))
