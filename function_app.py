 #sudo docker build --rm -t docker-causal .
#sudo docker compose --profile all up

import azure.functions as func
import logging

logger = logging.getLogger(__name__)
# logging.getLogger().setLevel(logging.ERROR)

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

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# Register blueprints (modular endpoints)
from blueprints.bp_audience import bp_audience
from blueprints.bp_blog import bp_blog
from blueprints.bp_chat import bp_chat
from blueprints.bp_feedback import bp_feedback
from blueprints.bp_followup import bp_followup
from blueprints.bp_health import bp_health
from blueprints.bp_image import bp_image
from blueprints.bp_impact import bp_impact
from blueprints.bp_mlendpoint import bp_mlendpoint
from blueprints.bp_prompt import bp_prompt
from blueprints.bp_promptflow import bp_promptflow
from blueprints.bp_sharepoint import bp_sharepoint
from blueprints.bp_sidebar import bp_sidebar
from blueprints.bp_testing import bp_testing

app.register_functions(bp_audience)
app.register_functions(bp_blog)
app.register_functions(bp_chat)
app.register_functions(bp_feedback)
app.register_functions(bp_followup)
app.register_functions(bp_health)
app.register_functions(bp_image)
app.register_functions(bp_impact)
app.register_functions(bp_mlendpoint)
app.register_functions(bp_prompt)
app.register_functions(bp_promptflow)
app.register_functions(bp_sharepoint)
app.register_functions(bp_sidebar)
app.register_functions(bp_testing)

#######

@app.route(route="test")
def test(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request.')

    name = req.params.get('name')
    if not name:
        try:
            req_body = req.get_json()
        except ValueError:
            pass
        else:
            name = req_body.get('name')

    if name:
        return func.HttpResponse(f"Hello, {name}. This HTTP triggered function executed successfully.")
    else:
        return func.HttpResponse(
             "This HTTP triggered function executed successfully. Pass a name in the query string or in the request body for a personalized response.",
             status_code=200
        )    
