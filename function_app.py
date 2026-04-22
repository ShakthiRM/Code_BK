import azure.functions as func
import logging

logger = logging.getLogger(__name__)
# logging.getLogger().setLevel(logging.ERROR)

# Initialize LLM observability before any blueprint imports
# This ensures all LLM/embedding/retrieval calls are auto-instrumented
from utils.utils_observability import init_observability
init_observability()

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
from blueprints.bp_sample import bp_sample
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
app.register_functions(bp_sample)
app.register_functions(bp_sharepoint)
app.register_functions(bp_sidebar)
app.register_functions(bp_testing)
