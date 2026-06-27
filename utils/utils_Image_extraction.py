"""
Image Upload — Validation, Metadata Extraction, Async SharePoint Upload
========================================================================

This module mirrors the document `validate_and_extract` flow in
`utils/utils_sharepoint.py`, but specialized for image uploads:

- Local validation: file size, supported extension, decodability, blank check
- LLM-based metadata extraction using a single Jinja prompt
  (`templates/image_extraction.jinja`) with Pydantic structured output.
  All valid images are sent in ONE vision call so the model can label them
  Option 1..N and produce cross-option-aligned analysis.
- Background SharePoint upload to the `User Uploaded Images` folder, with
  status/audit rows written to the shared `DocUpload` table

It deliberately reuses the existing SharePoint plumbing
(`upload_file`, `get_site_drive_info`, `get_access_token_*`) and the
`DocUpload` table helpers (`update_upload_status`) to keep one source of
truth for SharePoint + DB behavior.
"""

import base64
import logging
import os
from io import BytesIO
from typing import Dict, List

from jinja2 import Environment, FileSystemLoader
from openai import AzureOpenAI
from pydantic import BaseModel, Field

from utils.utils_db import update_upload_status
from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_sharepoint import (
    SITE_ID,
    SPN_CLIENT_ID,
    TENANT_ID,
    _get_content_type,
    get_access_token_managed_identity,
    get_access_token_via_workload_identity_federation,
    get_site_drive_info,
    upload_file,
)

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------

SHAREPOINT_IMAGE_FOLDER = os.getenv("SHAREPOINT_IMAGE_FOLDER", "User Uploaded Images")
SUPPORTED_IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg"]
SUPPORTED_IMAGE_FORMATS = "PNG, JPG, JPEG"
MAX_IMAGE_SIZE_MB = int(os.getenv("MAX_IMAGE_SIZE_MB", 10))
MAX_IMAGES = int(os.getenv("MAX_IMAGES", 4))

# Vision-capable deployment used for image metadata extraction. Default matches
# the GPT-5.2 deployment already used by `utils/utils_image.py::analyze_image`.
IMAGE_EXTRACTION_MODEL = os.getenv("IMAGE_EXTRACTION_MODEL", "gpt-5.2_ama_app_global")
# Intentionally NO hard-coded default to avoid accidentally sending user image
# data to a dev resource. Require explicit configuration; fall back only to the
# shared AZURE_OPENAI_ENDPOINT env var. A clear runtime error is raised at call
# time if neither is set.
IMAGE_EXTRACTION_ENDPOINT = os.getenv("IMAGE_EXTRACTION_ENDPOINT") or os.getenv("AZURE_OPENAI_ENDPOINT")
IMAGE_EXTRACTION_API_VERSION = os.getenv("IMAGE_EXTRACTION_API_VERSION", "2024-12-01-preview")
IMAGE_EXTRACTION_TEMPLATE = os.getenv("IMAGE_EXTRACTION_TEMPLATE", "image_extraction.jinja")


# ----------------------------------------------------------------------------
# Pydantic models (structured LLM output)
# ----------------------------------------------------------------------------

class OptionAnalysis(BaseModel):
    """Per-option analysis aligned 1:1 with each uploaded image."""

    option_label: str = Field(default="")
    copy_text: str = Field(default="")
    image_visual_position: str = Field(default="")
    ui_elements: str = Field(default="")
    layout_structure: str = Field(default="")


class ImageMetadataExtraction(BaseModel):
    """Structured output: one OptionAnalysis per uploaded image, in order."""

    options: List[OptionAnalysis] = Field(default_factory=list)


# ----------------------------------------------------------------------------
# Local image validation
# ----------------------------------------------------------------------------

def _validate_image_bytes(file_content: bytes, file_name: str) -> Dict:
    """
    Cheap, local image validation: size, extension, decodability, blank check.

    Returns dict with keys: success(bool), error(str optional), width, height,
    content_type, file_ext, size_bytes.
    """
    file_ext = os.path.splitext(file_name)[1].lower()

    if file_ext not in SUPPORTED_IMAGE_EXTENSIONS:
        return {
            "success": False,
            "error": f"File format '{file_ext}' is not supported. Supported formats: {SUPPORTED_IMAGE_FORMATS}",
        }

    size_bytes = len(file_content)
    if size_bytes == 0:
        return {"success": False, "error": "Image file is empty."}
    if size_bytes > MAX_IMAGE_SIZE_MB * 1024 * 1024:
        return {"success": False, "error": f"Image size exceeds {MAX_IMAGE_SIZE_MB}MB limit."}

    try:
        from PIL import Image, ImageStat
    except ImportError as imp_err:
        logger.error(f"[IMAGE_VALIDATE] Pillow not installed: {imp_err}")
        return {"success": False, "error": "Image validation library unavailable."}

    # Structural integrity check
    try:
        with Image.open(BytesIO(file_content)) as img:
            img.verify()
    except Exception as e:
        logger.warning("[IMAGE_VALIDATE] Image failed structural verification: %s", e)
        return {"success": False, "error": "Image is corrupted or unreadable."}

    # Re-open after verify() (verify() leaves the image unusable for further ops)
    try:
        with Image.open(BytesIO(file_content)) as img:
            width, height = img.size

            # Guard against highly-compressed but extremely large images (a small
            # byte payload can still decode to a huge bitmap and exhaust memory
            # during convert("L")/analysis). Reject by dimension/pixel count
            # before doing any full-image conversion.
            max_dimension = int(os.getenv("MAX_IMAGE_DIMENSION", 10_000))
            max_pixels = int(os.getenv("MAX_IMAGE_PIXELS", 40_000_000))
            if width > max_dimension or height > max_dimension or (width * height) > max_pixels:
                return {
                    "success": False,
                    "error": (
                        "Image dimensions are too large to process safely. "
                        f"Max dimension: {max_dimension}px; max pixels: {max_pixels}."
                    ),
                }

            content_type = (
                img.get_format_mimetype()
                if hasattr(img, "get_format_mimetype") else None
            ) or _get_content_type(file_name)

            # Blank-check: convert to grayscale and measure variance. A truly
            # uniform/blank image has stddev ~ 0.
            try:
                stat = ImageStat.Stat(img.convert("L"))
                stddev = stat.stddev[0] if stat.stddev else 0.0
            except Exception:
                stddev = 1.0

            if stddev < 1.0:
                return {
                    "success": False,
                    "error": "Image appears to be blank or contains no discernible content.",
                }
    except Exception as e:
        logger.warning("[IMAGE_VALIDATE] Unable to read image for stats: %s", e)
        return {"success": False, "error": "Unable to read image."}

    return {
        "success": True,
        "width": width,
        "height": height,
        "content_type": content_type,
        "file_ext": file_ext,
        "size_bytes": size_bytes,
    }


# ----------------------------------------------------------------------------
# LLM extraction
# ----------------------------------------------------------------------------

def validate_and_extract_image_content(
    images: List[Dict],
    template_path: str = "templates",
) -> Dict:
    """
    Validate a batch of images and run a SINGLE multi-image vision LLM call so
    the model can label them Option 1..N (matching upload order).

    Args:
        images: list of dicts, each with keys ``file_name`` and ``file_content``
                (bytes). Order is preserved end-to-end.
        template_path: directory containing ``image_extraction.jinja``.

    Returns:
        {
          "success": True/False,
          "options": [ {option_label, file_name, copy_text,
                        image_visual_position, ui_elements, layout_structure,
                        fileMetadata}, ... ],
          "validation_errors": [ {file_name, error}, ... ],
          "error": "..."   # only present when success=False at batch level
        }
    """
    validation_errors: List[Dict] = []
    valid_items: List[Dict] = []

    try:
        # --- Hard cap to prevent oversized requests / cost DoS. Anything beyond
        # MAX_IMAGES is rejected with a validation error rather than processed.
        images_to_process = images[:MAX_IMAGES]
        if len(images) > MAX_IMAGES:
            for img in images[MAX_IMAGES:]:
                validation_errors.append({
                    "file_name": img.get("file_name"),
                    "error": f"Too many images submitted. Max allowed is {MAX_IMAGES}.",
                })

        # --- Per-image local validation (size/extension/decodability/blank)
        for img in images_to_process:
            file_name = img.get("file_name")
            file_content = img.get("file_content")
            v = _validate_image_bytes(file_content, file_name)
            if not v.get("success"):
                validation_errors.append({
                    "file_name": file_name,
                    "error": v.get("error"),
                })
                continue
            valid_items.append({
                "file_name": file_name,
                "file_content": file_content,
                "content_type": v["content_type"],
                "file_ext": v["file_ext"],
                "size_bytes": v["size_bytes"],
                "width": v["width"],
                "height": v["height"],
            })

        if not valid_items:
            return {
                "success": False,
                "options": [],
                "validation_errors": validation_errors,
                "error": "No valid images to process.",
            }

        # --- Render multi-image prompt
        try:
            template_env = Environment(loader=FileSystemLoader(searchpath=template_path))
            template = template_env.get_template(IMAGE_EXTRACTION_TEMPLATE)
        except Exception as tmpl_err:
            logger.error(f"[IMAGE_EXTRACT] Template '{IMAGE_EXTRACTION_TEMPLATE}' not found: {tmpl_err}")
            return {
                "success": False,
                "options": [],
                "validation_errors": validation_errors,
                "error": f"Extraction prompt template '{IMAGE_EXTRACTION_TEMPLATE}' not available.",
            }

        prompt = template.render(
            num_images=len(valid_items),
            images=[
                {
                    "file_name": it["file_name"],
                    "width": it["width"],
                    "height": it["height"],
                    "size_bytes": it["size_bytes"],
                }
                for it in valid_items
            ],
        )

        # --- Build a single multimodal user message with all valid images.
        # Each image is preceded by its "Option N: <file_name>" label so the
        # model knows the exact order and what to label each entry.
        user_content: List[Dict] = []
        for idx, it in enumerate(valid_items, start=1):
            b64 = base64.b64encode(it["file_content"]).decode("ascii")
            data_url = f"data:{it['content_type']};base64,{b64}"
            user_content.append({"type": "text", "text": f"Option {idx}: {it['file_name']}"})
            user_content.append({"type": "image_url", "image_url": {"url": data_url}})
        user_content.append({"type": "text", "text": prompt})

        if not IMAGE_EXTRACTION_ENDPOINT:
            logger.error(
                "[IMAGE_EXTRACT] No vision endpoint configured. Set IMAGE_EXTRACTION_ENDPOINT "
                "(or AZURE_OPENAI_ENDPOINT) in the environment."
            )
            return {
                "success": False,
                "options": [],
                "validation_errors": validation_errors,
                "error": "Image extraction endpoint is not configured.",
            }

        credential = get_secure_credential()
        oai_client = AzureOpenAI(
            azure_endpoint=IMAGE_EXTRACTION_ENDPOINT,
            api_version=IMAGE_EXTRACTION_API_VERSION,
            azure_ad_token_provider=lambda: credential.get_token(
                "https://cognitiveservices.azure.com/.default"
            ).token,
        )

        completion = oai_client.beta.chat.completions.parse(
            model=IMAGE_EXTRACTION_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": "You are a precise marketing-image analyst. Always return the requested structured JSON exactly.",
                },
                {"role": "user", "content": user_content},
            ],
            response_format=ImageMetadataExtraction,
        )

        parsed: ImageMetadataExtraction = completion.choices[0].message.parsed
        model_options = list(parsed.options or [])

        # --- Pair model output to inputs by index; fall back to empty entries
        # if the model returns fewer items (shouldn't happen with structured
        # output + explicit count, but guard anyway).
        options_out: List[Dict] = []
        for idx, it in enumerate(valid_items, start=1):
            opt = model_options[idx - 1] if idx - 1 < len(model_options) else OptionAnalysis()
            options_out.append({
                "option_label": opt.option_label or f"Option {idx}",
                "file_name": it["file_name"],
                "copy_text": opt.copy_text,
                "image_visual_position": opt.image_visual_position,
                "ui_elements": opt.ui_elements,
                "layout_structure": opt.layout_structure,
                "fileMetadata": {
                    "fileName": it["file_name"],
                    "contentType": it["content_type"],
                    "sizeBytes": it["size_bytes"],
                    "width": it["width"],
                    "height": it["height"],
                },
            })

        return {
            "success": True,
            "options": options_out,
            "validation_errors": validation_errors,
        }

    except Exception as e:
        # Log full detail server-side, but return a generic message so internal
        # service/system details (endpoints, SDK/request info) are not leaked.
        logger.error("[IMAGE_EXTRACT_ERROR] Unexpected error during image extraction", exc_info=True)
        return {
            "success": False,
            "options": [],
            "validation_errors": validation_errors,
            "error": "An unexpected error occurred while processing images.",
        }


# ----------------------------------------------------------------------------
# Background SharePoint upload 
# ----------------------------------------------------------------------------

def async_upload_image_and_update(
    doc_id: str,
    file_name: str,
    file_content: bytes,
    user_email: str,
):
    """
    Background SharePoint upload for user-uploaded images. Mirrors the
    document `async_upload_and_update` but targets `SHAREPOINT_IMAGE_FOLDER`
    and writes status to the shared `DocUpload` table.
    """
    try:
        logging.info(
            f"[ASYNC_IMG_UPLOAD] Starting background image upload "
            f"(doc_id={doc_id}, file={file_name})"
        )

        token = (
            get_access_token_via_workload_identity_federation()
            if SPN_CLIENT_ID and TENANT_ID
            else get_access_token_managed_identity()
        )
        site_drive = get_site_drive_info(SITE_ID, token)
        drive_id = site_drive.get("id")

        upload_result = upload_file(
            drive_id=drive_id,
            folder_path=SHAREPOINT_IMAGE_FOLDER,
            file_name=file_name,
            file_content=file_content,
            token=token,
            user_email=user_email,
        )

        if upload_result.get("status") != "success":
            error_msg = upload_result.get("error", "SharePoint upload failed")
            logging.error(f"[ASYNC_IMG_UPLOAD] Upload failed: {error_msg}")
            update_upload_status(
                doc_id=doc_id,
                user_email=user_email,
                status="failed",
                file_name=file_name,
                error_message="Image upload to storage failed.",
                status_code=502,
                upload_status="failed",
                upload_status_code=502,
            )
            return

        update_upload_status(
            doc_id=doc_id,
            file_name=file_name,
            user_email=user_email,
            status="success",
            created_time=upload_result.get("created"),
            sharepoint_item_id=upload_result.get("file_id"),
            sharepoint_folder_path=SHAREPOINT_IMAGE_FOLDER,
            sharepoint_drive_id=drive_id,
            sharepoint_web_url=upload_result.get("webUrl"),
            file_size_bytes=upload_result.get("size"),
            status_code=200,
            upload_status="success",
            upload_status_code=200,
        )

        logging.info(
            f"[ASYNC_IMG_UPLOAD] Upload completed "
            f"(doc_id={doc_id}, url={upload_result.get('webUrl')})"
        )

    except Exception as e:
        logging.error(
            f"[ASYNC_IMG_UPLOAD] CRITICAL ERROR (doc_id={doc_id}): {str(e)}",
            exc_info=True,
        )
        try:
            update_upload_status(
                doc_id=doc_id,
                user_email=user_email,
                status="failed",
                file_name=file_name,
                error_message="Image upload failed unexpectedly.",
                status_code=500,
                upload_status="failed",
                upload_status_code=500,
            )
        except Exception:
            logging.error(f"[ASYNC_IMG_UPLOAD] Failed to update DB for doc_id={doc_id}")
