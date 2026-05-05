import os
from huggingface_hub import snapshot_download

# Download to the models/ directory relative to this script's location
script_dir = os.path.dirname(os.path.abspath(__file__))
local_dir = os.path.join(script_dir, "cross-encoder-ms-marco-MiniLM-L-6-v2")

snapshot_download(repo_id="cross-encoder/ms-marco-MiniLM-L-6-v2", repo_type="model", local_dir=local_dir)