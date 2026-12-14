import io
from pathlib import Path
import re

import pymupdf as fitz
from docx import Document
from PIL import Image


def _extract_pdf_ocr_fallback(document: "fitz.Document", max_pages: int = 6) -> str:
    """Render image-only / scanned PDF pages and extract reading-order text via local OCR."""
    try:
        from services.image_ocr import extract_text_from_pil_image
    except Exception:
        return ""

    ocr_pages = []
    for idx, page in enumerate(document):
        if idx >= max_pages:
            break
        pix = page.get_pixmap(dpi=220)
        mode = "RGBA" if pix.alpha else "RGB"
        img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
        if mode != "RGB":
            img = img.convert("RGB")
        page_text = extract_text_from_pil_image(img)
        if page_text and page_text.strip():
            ocr_pages.append(page_text.strip())
    return "\n".join(ocr_pages).strip()


def _extract_pdf_from_document(document: "fitz.Document") -> str:
    text = ""
    try:
        for page in document:
            text += page.get_text("text", sort=True) + "\n"

        stripped = text.strip()
        if len(re.findall(r"[A-Za-z0-9]{2,}", stripped)) < 15:
            ocr_text = _extract_pdf_ocr_fallback(document)
            if len(re.findall(r"[A-Za-z0-9]{2,}", ocr_text)) > len(re.findall(r"[A-Za-z0-9]{2,}", stripped)):
                stripped = ocr_text
        return stripped
    finally:
        document.close()


def extract_pdf_text_from_bytes(file_bytes: bytes) -> str:
    """Extract text directly from PDF bytes in memory without saving to disk."""
    document = fitz.open(stream=file_bytes, filetype="pdf")
    return _extract_pdf_from_document(document)


def extract_pdf_text(file_path: str) -> str:
    """
    Extract text from a PDF file. Falls back to local OCR when the PDF contains
    only rasterized images / scans and yields no embedded text.
    """
    document = fitz.open(file_path)
    return _extract_pdf_from_document(document)


def _extract_docx_from_document(document: Document) -> str:
    paragraphs = []
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            paragraphs.append(paragraph.text.strip())
    return "\n".join(paragraphs)


def extract_docx_text_from_bytes(file_bytes: bytes) -> str:
    """Extract text directly from DOCX bytes in memory without saving to disk."""
    document = Document(io.BytesIO(file_bytes))
    return _extract_docx_from_document(document)


def extract_docx_text(file_path: str) -> str:
    """Extract text from a DOCX file."""
    document = Document(file_path)
    return _extract_docx_from_document(document)


def extract_resume_text_from_bytes(file_bytes: bytes, filename: str) -> str:
    """Detect resume format from filename and extract text strictly in memory."""
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        return extract_pdf_text_from_bytes(file_bytes)
    if extension == ".docx":
        return extract_docx_text_from_bytes(file_bytes)
    raise ValueError(f"Unsupported resume format: {extension}")


def extract_resume_text(file_path: str) -> str:
    """Detect resume file type and extract text."""
    extension = Path(file_path).suffix.lower()
    if extension == ".pdf":
        return extract_pdf_text(file_path)
    if extension == ".docx":
        return extract_docx_text(file_path)
    raise ValueError(f"Unsupported resume format: {extension}")
