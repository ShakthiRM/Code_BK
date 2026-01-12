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
    
    Raises:
        Exception: If model download fails
    """
    try:
        
        logger.info("Importing sentence_transformers...")
        from sentence_transformers import CrossEncoder
        
        model_name = "cross-encoder/ms-marco-MiniLM-L-6-v2"
        logger.info(f"Downloading model: {model_name}")
        logger.info("This may take few minutes on first download...")
        
        # Download and cache the model
        model = CrossEncoder(model_name, max_length=512)
        
        logger.info("✅ Model downloaded and cached successfully!")
        logger.info(f"Model loaded: {model_name}")
        logger.info("=" * 70)
        
        return True
        
    except Exception as e:
        logger.error("=" * 70)
        logger.error(f"❌ FAILED to preload model: {str(e)}")
        logger.error("=" * 70)
        raise


def main():
    """Main entry point for model preloading."""
    try:
        logger.info("Starting model preload process...")
        
        # Preload Sentence Transformer
        preload_sentence_transformer()
        
        logger.info("\n✅ Model preloaded successfully!")
        return 0
        
    except Exception as e:
        logger.error(f"\n❌ Model preload failed: {str(e)}\n")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
