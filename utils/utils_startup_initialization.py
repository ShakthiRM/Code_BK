import logging

logger = logging.getLogger(__name__)

# ============================================================================
# STARTUP INITIALIZATION: Verify SentenceTransformer Model is Available
# ============================================================================
def _verify_model_availability():
    """
    Verify that the SentenceTransformer model is available at startup.
    This function runs when the function app starts and ensures the model
    is ready for the reranking component.
    
    Logs model availability status for debugging deployment issues.
    """
    try:
        from utils.utils_retrievers import get_query_fusion_reranker
        
        logger.info("[STARTUP] Verifying SentenceTransformer model availability...")
        
        # Attempt to get the reranker (this will load the model if not already loaded)
        reranker, top_n = get_query_fusion_reranker()
        
        logger.info("[STARTUP] SentenceTransformer model verified and ready!")
        logger.info(f"[STARTUP]    Model: cross-encoder/ms-marco-MiniLM-L-6-v2")
        logger.info(f"[STARTUP]    Top-N: {top_n}")
        
    except Exception as e:
        logger.warning(f"[STARTUP] Model verification failed: {str(e)}")
        logger.warning("[STARTUP]    Model will be downloaded on first request (may cause delay)")


# Run model verification at startup (non-blocking)
try:
    _verify_model_availability()
except Exception as e:
    logger.warning(f"[STARTUP] Model verification error (non-fatal): {str(e)}")