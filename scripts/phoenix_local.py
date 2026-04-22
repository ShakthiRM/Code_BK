"""
Phoenix Local Development Server
=================================
Starts an Arize Phoenix server locally for LLM trace visualization during development.

Prerequisites:
    pip install arize-phoenix   (local dev only — not in requirements.txt)

Usage:
    python scripts/phoenix_local.py

Then start the Function App in a separate terminal:
    func host start

Open http://localhost:6006 to view LLM traces in real-time.
"""

import phoenix as px

if __name__ == "__main__":
    session = px.launch_app()
    print(f"\n{'='*60}")
    print(f"Phoenix UI running at: http://localhost:6006")
    print(f"OTLP endpoint:         http://localhost:6006/v1/traces")
    print(f"{'='*60}")
    print(f"\nStart the Function App in another terminal: func host start")
    print(f"Press Ctrl+C to stop Phoenix.\n")
    try:
        input("Press Enter to stop Phoenix server...")
    except KeyboardInterrupt:
        pass
    print("Phoenix server stopped.")
