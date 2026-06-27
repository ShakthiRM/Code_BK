#!/usr/bin/env python3
"""
Preload Sentence Transformer models during deployment.

This script downloads and caches the sentence-transformers model used
for reranking in the Query Fusion retriever. Running this during Docker
build ensures the model is available immediately without cold-start delays
on first requests.

Usage:
    python scripts/preload_models.py
"""

import logging
import sys
import os

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def preload_sentence_transformer():
    """
    Preload the SentenceTransformer model used for reranking.
    
    Model: cross-encoder/ms-marco-MiniLM-L-6-v2
    Size: ~260MB
    Purpose: Reranking retrieved chunks in Query Fusion retriever
    
    Loads from the local ./models/ directory to avoid network downloads
    and reduce cold-start latency.
    
    Raises:
        Exception: If model loading fails
    """
    try:
        
        logger.info("Importing sentence_transformers...")
        from sentence_transformers import CrossEncoder
        
        # Resolve local model path relative to the project root
        script_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(script_dir)
        local_model_path = os.path.join(project_root, "models", "cross-encoder-ms-marco-MiniLM-L-6-v2")
        
        if not os.path.isdir(local_model_path):
            raise FileNotFoundError(f"Local model not found at: {local_model_path}")
        
        logger.info(f"Loading model from local path: {local_model_path}")
        
        # Load from local directory — no network download needed
        model = CrossEncoder(local_model_path, max_length=512)
        
        logger.info("Model loaded successfully from local path!")
        logger.info(f"Model path: {local_model_path}")
        logger.info("=" * 70)
        
        return True
        
    except Exception as e:
        logger.error("=" * 70)
        logger.error(f"FAILED to preload model: {str(e)}")
        logger.error("=" * 70)
        raise


def main():
    """Main entry point for model preloading."""
    try:
        logger.info("Starting model preload process...")
        
        # Preload Sentence Transformer
        preload_sentence_transformer()
        
        logger.info("\nModel preloaded successfully!")
        return 0
        
    except Exception as e:
        logger.error(f"\nModel preload failed: {str(e)}\n")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
