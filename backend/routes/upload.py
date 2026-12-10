import os
import base64
import math
import re
from pathlib import Path
from typing import Any, Dict, Optional, List

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Body
from fastapi.responses import Response
from pydantic import BaseModel, Field

from services.resume_parser import extract_resume_text
from services.jd_parser import extract_jd_from_text, extract_jd_from_link
from services.ai_service import analyze_resume_against_jd, analyze_and_tailor_unified, get_ollama_client_info
from services.resume_tailor import (
    generate_tailored_resume,
    edit_tailored_resume,
    extract_contact_info,
    tailor_resume_intelligently
)
from services.resume_generator import generate_docx_bytes, generate_pdf_bytes
from services.fresher_resume_service import (
    tailor_fresher_resume_single_page,
    edit_single_page_fresher_resume,
    generate_single_page_pdf_bytes,
    generate_single_page_docx_bytes,
)

router = APIRouter()

# Directories
BACKEND_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BACKEND_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".pdf", ".docx"}
MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15MB


# Pydantic Request Models
class AnalyzeRequest(BaseModel):
    jd_text: str = Field(..., min_length=10, description="Job description text")
    resume_text: str = Field(..., min_length=10, description="Master resume text")
    resume_filename: Optional[str] = Field("", description="Original resume filename")
    base_tailored_resume: Optional[Dict[str, Any]] = Field(default=None, description="Tailored content from Resume 1")


class EditResumeRequest(BaseModel):
    resume_content: Dict[str, Any]
    instruction: Optional[str] = Field(default="", description="Instruction for AI modification")
    image_data: Optional[str] = Field(default=None, description="Base64 encoded image or screenshot")
    images_data: Optional[List[str]] = Field(default=None, description="List of multiple base64 encoded images or screenshots")
    original_resume_text: Optional[str] = ""
    jd_text: Optional[str] = ""
    base_tailored_resume: Optional[Dict[str, Any]] = Field(default=None, description="Tailored content from Resume 1")


class DownloadDocxRequest(BaseModel):
    tailored_content: Optional[Dict[str, Any]] = None
    resume_data: Optional[Dict[str, Any]] = None


class DownloadPdfRequest(BaseModel):
    preview_image: Optional[str] = Field(default=None, max_length=15000000)
    tailored_content: Optional[Dict[str, Any]] = None
    resume_data: Optional[Dict[str, Any]] = None


@router.post("/upload")
async def upload_resume(
    jd_method: str = Form(...),
    jd_text: str = Form(""),
    jd_link: str = Form(""),
    resume: UploadFile = File(...)
):
    """
    1. Validates JD method & extracts JD text
    2. Validates & safely saves Master Resume to backend/uploads
    3. Extracts resume text
    4. Returns extracted JD text and Master Resume text
    """
    # 1. Validate JD method
    if jd_method not in ["text", "link"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid JD method. Use 'text' or 'link'."
        )

    # 2. Process Job Description
    try:
        if jd_method == "text":
            if not jd_text or not jd_text.strip():
                raise HTTPException(
                    status_code=400,
                    detail="Job Description cannot be empty."
                )
            processed_jd = extract_jd_from_text(jd_text)
        else:
            if not jd_link or not jd_link.strip():
                raise HTTPException(
                    status_code=400,
                    detail="Job Description link cannot be empty."
                )
            if not (jd_link.startswith("http://") or jd_link.startswith("https://")):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid Job Description URL. URL must start with http:// or https://"
                )
            try:
                processed_jd = extract_jd_from_link(jd_link)
            except Exception as e:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not retrieve the Job Description from this URL: {str(e)}"
                )

        if not processed_jd or len(processed_jd.strip()) < 20 or "javascript is disabled" in processed_jd.lower():
            raise HTTPException(
                status_code=400,
                detail=(
                    "Could not extract text from this job link because this website (e.g. Naukri, LinkedIn) "
                    "requires JavaScript or blocks automated scrapers. Please open the job page, copy the job description text, "
                    "and paste it into the 'Paste JD' tab."
                )
            )

    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status_code=400,
            detail=f"Could not process Job Description: {error}"
        )

    # 3. Validate Resume file
    if not resume.filename:
        raise HTTPException(
            status_code=400,
            detail="Resume file is required."
        )

    clean_filename = Path(resume.filename).name
    extension = Path(clean_filename).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF and DOCX resumes are supported."
        )

    # 4. Save Master Resume securely
    resume_path = UPLOAD_DIR / clean_filename

    try:
        content = await resume.read()
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=400,
                detail="Resume file exceeds the 15MB size limit."
            )
        if len(content) == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded resume file is empty."
            )

        with open(resume_path, "wb") as buffer:
            buffer.write(content)

    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not save master resume: {error}"
        )

    # 5. Extract Resume Text
    try:
        extracted_text = extract_resume_text(str(resume_path))
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not extract text from the uploaded resume: {error}"
        )

    if not extracted_text or not extracted_text.strip():
        raise HTTPException(
            status_code=400,
            detail="Could not extract any text from the uploaded resume. Please verify the document is not an image scan."
        )

    # 6. Return processed data
    return {
        "message": "JD and Resume processed successfully",
        "jd_method": jd_method,
        "jd_text": processed_jd,
        "resume_filename": clean_filename,
        "resume_text": extracted_text
    }


@router.post("/analyze")
async def analyze_and_tailor(payload: AnalyzeRequest):
    """
    Sends JD and Master Resume text to local Ollama AI.
    Runs deep requirement analysis and generates tailored resume sections.
    """
    if not payload.jd_text.strip():
        raise HTTPException(status_code=400, detail="Job Description cannot be empty.")
    if not payload.resume_text.strip():
        raise HTTPException(status_code=400, detail="Master Resume text cannot be empty.")

    # 1. Check AI readiness (Cloud AI or local Ollama)
    health = get_ollama_client_info()
    if not health["running"]:
        raise HTTPException(
            status_code=503,
            detail=health.get("error") or "AI service is not ready. Please configure GROQ_API_KEY in backend/.env or start local Ollama."
        )
    if not health["model_found"] and not health["available_models"]:
        raise HTTPException(
            status_code=503,
            detail=f"Configured model '{health['model_configured']}' was not found. Please check your configuration."
        )

    try:
        # High-speed zero-loss tailoring: preserves 100% authentic sections & weaves in target keywords (~10-15s)
        result = tailor_resume_intelligently(
            jd_text=payload.jd_text,
            resume_text=payload.resume_text,
            filename=payload.resume_filename or ""
        )

        # Dedicated single-page fresher optimization pipeline
        try:
            fresher_result = tailor_fresher_resume_single_page(
                jd_text=payload.jd_text,
                resume_text=payload.resume_text,
                filename=payload.resume_filename or "",
                base_tailored_resume=result.get("tailored_content")
            )
            result["single_page_tailored_content"] = fresher_result.get("single_page_tailored_content")
            result["single_page_advice"] = fresher_result.get("single_page_advice")
        except Exception as f_err:
            import logging
            logging.getLogger(__name__).warning(f"Fresher pipeline initial generation warning: {f_err}")

        return result

    except RuntimeError as re_err:
        raise HTTPException(status_code=502, detail=str(re_err))
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"AI analysis failed: {str(err)}")


@router.post("/edit-resume")
@router.post("/edit-tailored-resume")
async def edit_resume_endpoint(payload: EditResumeRequest):
    """
    Edit with AI: Modify tailored content based on user instructions and/or attached image(s)
    while strictly preserving Master Resume ground truth.
    """
    has_instruction = bool((payload.instruction or "").strip())
    has_images = bool(payload.image_data or (payload.images_data and len(payload.images_data) > 0))
    if not has_instruction and not has_images:
        raise HTTPException(status_code=400, detail="Please provide an instruction or attach an image.")

    try:
        result = edit_tailored_resume(
            resume_content=payload.resume_content,
            instruction=payload.instruction or "",
            original_resume_text=payload.original_resume_text or "",
            jd_text=payload.jd_text or "",
            image_data=payload.image_data,
            images_data=payload.images_data
        )
        return result
    except RuntimeError as re_err:
        raise HTTPException(status_code=502, detail=str(re_err))
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Edit with AI failed: {str(err)}")


def _build_download_response(
    file_bytes: bytes,
    candidate_name: Any,
    default_name: str,
    suffix: str,
    media_type: str,
) -> Response:
    """Stream generated document bytes directly to client without persisting on disk."""
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", str(candidate_name or default_name)).strip("_") or default_name
    download_filename = f"{safe_name}_{suffix}"
    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{download_filename}"'},
    )


@router.post("/download-docx")
async def download_docx_endpoint(payload: DownloadDocxRequest):
    """
    Generates a professional DOCX resume in memory and streams it directly to the client.
    """
    content = payload.tailored_content or payload.resume_data
    if not content:
        raise HTTPException(status_code=400, detail="Tailored resume content is required.")

    try:
        if content.get("single_page") or content.get("compact_layout"):
            file_bytes = generate_single_page_docx_bytes(content)
        else:
            file_bytes = generate_docx_bytes(content)
        if not file_bytes:
            raise HTTPException(status_code=500, detail="Failed to generate DOCX document.")

        return _build_download_response(
            file_bytes=file_bytes,
            candidate_name=content.get("name"),
            default_name="Tailored_Resume",
            suffix="Tailored_Resume.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Could not generate DOCX: {str(err)}")


@router.post("/download-pdf")
async def download_pdf_endpoint(payload: DownloadPdfRequest):
    """
    Generates an executive-level, ATS-friendly PDF resume in memory and streams it directly.
    """
    content = payload.tailored_content or payload.resume_data
    if not content:
        raise HTTPException(status_code=400, detail="Tailored resume content is required.")

    try:
        if content.get("single_page") or content.get("compact_layout"):
            file_bytes = generate_single_page_pdf_bytes(content)
        else:
            file_bytes = generate_pdf_bytes(content)
        if not file_bytes:
            raise HTTPException(status_code=500, detail="Failed to generate PDF document.")

        return _build_download_response(
            file_bytes=file_bytes,
            candidate_name=content.get("name"),
            default_name="Tailored_Resume",
            suffix="Tailored_Resume.pdf",
            media_type="application/pdf",
        )
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Could not generate PDF: {str(err)}")


@router.post("/analyze-single-page")
async def analyze_single_page_endpoint(payload: AnalyzeRequest):
    """
    Dedicated AI single-page fresher resume generation & optimization pipeline.
    """
    if not payload.jd_text.strip():
        raise HTTPException(status_code=400, detail="Job Description cannot be empty.")
    if not payload.resume_text.strip():
        raise HTTPException(status_code=400, detail="Master Resume text cannot be empty.")

    try:
        result = tailor_fresher_resume_single_page(
            jd_text=payload.jd_text,
            resume_text=payload.resume_text,
            filename=payload.resume_filename or "",
            base_tailored_resume=payload.base_tailored_resume
        )
        return result
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Single-page fresher analysis failed: {str(err)}")


@router.post("/edit-single-page-resume")
async def edit_single_page_resume_endpoint(payload: EditResumeRequest):
    """
    Chat 2: Edit Single-Page Fresher Resume exclusively without modifying Resume 1.
    """
    has_instruction = bool((payload.instruction or "").strip())
    has_images = bool(payload.image_data or (payload.images_data and len(payload.images_data) > 0))
    if not has_instruction and not has_images:
        raise HTTPException(status_code=400, detail="Please provide an instruction or attach an image.")

    try:
        result = edit_single_page_fresher_resume(
            resume_content=payload.resume_content,
            instruction=payload.instruction or "",
            original_resume_text=payload.original_resume_text or "",
            jd_text=payload.jd_text or "",
            image_data=payload.image_data,
            images_data=payload.images_data,
            base_tailored_resume=payload.base_tailored_resume
        )
        return result
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Single-page edit failed: {str(err)}")


@router.post("/download-single-page-pdf")
async def download_single_page_pdf_endpoint(payload: DownloadPdfRequest):
    """
    Generates a verified 1-page A4 PDF in memory and streams it directly without saving on disk.
    """
    content = payload.tailored_content or payload.resume_data
    if not content:
        raise HTTPException(status_code=400, detail="Single-page resume content is required.")

    try:
        if payload.preview_image:
            import pymupdf
            from PIL import Image
            from io import BytesIO

            prefix = "data:image/png;base64,"
            if not payload.preview_image.startswith(prefix):
                raise ValueError("Invalid preview image")
            image_bytes = base64.b64decode(payload.preview_image[len(prefix):], validate=True)
            with Image.open(BytesIO(image_bytes)) as image:
                width, height = image.size
                if image.format != "PNG" or width <= 0 or height <= 0 or width * height > 40000000:
                    raise ValueError("Invalid preview image dimensions")
                # Keep the preview's scale and split unusually tall content across pages.
                page_width, page_height = pymupdf.paper_size("a4")
                slice_height = max(1, math.ceil(width * page_height / page_width))
                with pymupdf.open() as pdf:
                    for top in range(0, height, slice_height):
                        crop = image.crop((0, top, width, min(top + slice_height, height)))
                        buffer = BytesIO()
                        crop.save(buffer, format="PNG")
                        page = pdf.new_page(width=page_width, height=page_height)
                        drawn_height = crop.height * page_width / width
                        page.insert_image(pymupdf.Rect(0, 0, page_width, drawn_height), stream=buffer.getvalue())
                    file_bytes = pdf.tobytes()
        else:
            file_bytes = generate_single_page_pdf_bytes(content)
        if not file_bytes:
            raise HTTPException(status_code=500, detail="Failed to generate single-page PDF.")

        return _build_download_response(
            file_bytes=file_bytes,
            candidate_name=content.get("name"),
            default_name="Fresher_Resume",
            suffix="SinglePage_Fresher_Resume.pdf",
            media_type="application/pdf",
        )
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Could not generate single-page PDF: {str(err)}")


@router.post("/download-single-page-docx")
async def download_single_page_docx_endpoint(payload: DownloadDocxRequest):
    """
    Generates a compact, 1-page optimized DOCX in memory and streams it directly without saving on disk.
    """
    content = payload.tailored_content or payload.resume_data
    if not content:
        raise HTTPException(status_code=400, detail="Single-page resume content is required.")

    try:
        file_bytes = generate_single_page_docx_bytes(content)
        if not file_bytes:
            raise HTTPException(status_code=500, detail="Failed to generate single-page DOCX.")

        return _build_download_response(
            file_bytes=file_bytes,
            candidate_name=content.get("name"),
            default_name="Fresher_Resume",
            suffix="SinglePage_Fresher_Resume.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Could not generate single-page DOCX: {str(err)}")


