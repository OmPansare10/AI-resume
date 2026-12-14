import copy
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional
import requests
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables reliably from backend/.env or execution context
_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    load_dotenv(dotenv_path=_env_path)
load_dotenv()

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()


def get_ollama_client_info() -> Dict[str, Any]:
    """
    Check AI connectivity:
    1. If GROQ_API_KEY is configured, uses ultra-fast zero-storage Cloud LLM.
    2. If OPENAI_API_KEY is configured, uses OpenAI Cloud.
    3. Otherwise, checks local Ollama server connectivity.
    """
    # 1. Groq Cloud Check
    if GROQ_API_KEY:
        groq_models = list(dict.fromkeys([
            m for m in [GROQ_MODEL, "openai/gpt-oss-20b", "llama-3.1-8b-instant", "qwen/qwen3.8-27b"] if m
        ]))
        return {
            "running": True,
            "provider": "groq",
            "model_configured": f"Groq Cloud ({GROQ_MODEL})",
            "model_found": True,
            "available_models": groq_models,
            "error": None
        }

    # 2. OpenAI Cloud Check
    if OPENAI_API_KEY:
        return {
            "running": True,
            "provider": "openai",
            "model_configured": f"OpenAI Cloud ({OPENAI_MODEL})",
            "model_found": True,
            "available_models": [OPENAI_MODEL],
            "error": None
        }

    # 3. Local Ollama Check
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
        if response.status_code == 200:
            data = response.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            model_configured = OLLAMA_MODEL
            model_found = any(
                m == model_configured
                or m.startswith(f"{model_configured}:")
                or m.startswith(model_configured.split(":")[0])
                for m in models
            )
            return {
                "running": True,
                "provider": "ollama",
                "model_configured": model_configured,
                "model_found": model_found,
                "available_models": models,
                "error": None if model_found else f"Configured model '{model_configured}' was not found. Please run 'ollama pull {model_configured}'."
            }
        else:
            return {
                "running": False,
                "provider": "ollama",
                "model_configured": OLLAMA_MODEL,
                "model_found": False,
                "available_models": [],
                "error": f"Ollama returned HTTP status {response.status_code}."
            }
    except requests.exceptions.RequestException:
        return {
            "running": False,
            "provider": "ollama",
            "model_configured": OLLAMA_MODEL,
            "model_found": False,
            "available_models": [],
            "error": "Ollama is not running. Please start Ollama or set GROQ_API_KEY in backend/.env for zero-storage Cloud AI."
        }


def safe_extract_json(raw_text: str) -> Optional[Dict[str, Any]]:
    """
    Safely extract and parse JSON from an LLM response string.
    Handles markdown code blocks, preambles, and postambles.
    """
    if not raw_text or not raw_text.strip():
        return None

    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()

    # 1. Strip markdown code fences if present
    fence_pattern = r"```(?:json)?\s*([\s\S]*?)\s*```"
    match = re.search(fence_pattern, cleaned, re.IGNORECASE)
    if match:
        cleaned = match.group(1).strip()

    # 2. Try direct json parse
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # 3. Find outermost curly braces
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start:end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # Fix common trailing comma issues
            fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                pass

    logger.error("Failed to parse JSON from LLM response. Raw output:\n%s", raw_text)
    return None


def call_groq(
    prompt: str,
    system_prompt: str = "",
    temperature: float = 0.1,
    timeout_seconds: int = 60,
    max_tokens: Optional[int] = None,
    response_format: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Call Groq Cloud API with automatic model failover across configured and secondary models
    when encountering rate limits (429), transient timeouts, or unavailable models.
    """
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    candidate_models = list(dict.fromkeys(
        m for m in [GROQ_MODEL, "openai/gpt-oss-20b", "llama-3.1-8b-instant", "qwen/qwen3.8-27b"] if m
    ))
    last_error: Optional[Exception] = None

    for model_name in candidate_models:
        if max_tokens is not None:
            model_max_tokens = 900 if "qwen3.8" in model_name.lower() else max_tokens
        else:
            model_max_tokens = 900 if "qwen3.8" in model_name.lower() else 3200
        payload: Dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": model_max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=timeout_seconds)
            if response.status_code == 400 and response_format and "response_format" in response.text.lower():
                fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
                response = requests.post(url, headers=headers, json=fallback_payload, timeout=timeout_seconds)

            if response.status_code == 200:
                data = response.json()
                return data.get("choices", [{}])[0].get("message", {}).get("content", "")

            error_msg = response.text
            try:
                error_data = response.json()
                error_msg = error_data.get("error", {}).get("message", error_msg)
            except Exception:
                pass

            err = RuntimeError(f"Groq API error ({response.status_code}): {error_msg}")
            # Fail immediately on authentication errors; retry alternate models on rate limit / transient errors
            if response.status_code in (401, 403):
                raise err
            logger.warning("Groq model '%s' failed (%s): %s. Trying fallback model if available.", model_name, response.status_code, error_msg)
            last_error = err
        except requests.exceptions.Timeout:
            logger.warning("Groq model '%s' timed out. Trying fallback model if available.", model_name)
            last_error = RuntimeError("Groq Cloud request timed out. Please try again.")
        except Exception as e:
            if isinstance(e, RuntimeError) and ("(401)" in str(e) or "(403)" in str(e)):
                raise e
            logger.warning("Groq model '%s' connection error: %s", model_name, e)
            last_error = e if isinstance(e, RuntimeError) else RuntimeError(f"Groq API connection error: {str(e)}")

    if last_error is not None:
        raise last_error
    raise RuntimeError("No Groq models available to handle request.")


def call_openai(prompt: str, system_prompt: str = "", temperature: float = 0.1, timeout_seconds: int = 60) -> str:
    """
    Call OpenAI Cloud API.
    """
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": OPENAI_MODEL,
        "messages": messages,
        "temperature": temperature
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=timeout_seconds)
        if response.status_code != 200:
            raise RuntimeError(f"OpenAI error ({response.status_code}): {response.text}")
        data = response.json()
        return data.get("choices", [{}])[0].get("message", {}).get("content", "")
    except Exception as e:
        raise RuntimeError(f"OpenAI API connection error: {str(e)}")


def call_ollama_local(prompt: str, system_prompt: str = "", temperature: float = 0.1, timeout_seconds: int = 300) -> str:
    """
    Send prompt to local Ollama API via /api/chat.
    """
    health = get_ollama_client_info()
    if not health["running"]:
        raise RuntimeError("Ollama is not running. Please start Ollama or configure GROQ_API_KEY in backend/.env.")

    url = f"{OLLAMA_BASE_URL}/api/chat"
    payload = {
        "model": OLLAMA_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ],
        "stream": False,
        "keep_alive": "60m",
        "options": {
            "temperature": temperature,
            "top_p": 0.9,
            "num_thread": 8,
            "num_ctx": 4096
        }
    }

    try:
        response = requests.post(url, json=payload, timeout=timeout_seconds)
        if response.status_code == 404:
            raise RuntimeError(f"Configured Ollama model '{OLLAMA_MODEL}' was not found. Please run 'ollama pull {OLLAMA_MODEL}'.")
        response.raise_for_status()
        data = response.json()
        return data.get("message", {}).get("content", "")
    except requests.exceptions.Timeout:
        raise RuntimeError("Ollama request timed out. Please try again or ensure your computer has sufficient free RAM.")
    except requests.exceptions.ConnectionError:
        raise RuntimeError("Ollama is not running. Please start Ollama or set GROQ_API_KEY for Cloud AI.")
    except Exception as e:
        if isinstance(e, RuntimeError):
            raise e
        raise RuntimeError(f"Ollama error: {str(e)}")


def call_ollama(
    prompt: str,
    system_prompt: str = "",
    temperature: float = 0.1,
    timeout_seconds: int = 300,
    max_tokens: Optional[int] = None,
    response_format: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Universal AI caller:
    Prioritizes Cloud AI (Groq/OpenAI) to preserve device disk space.
    Falls back gracefully to local Ollama if no cloud API key is configured.
    """
    if GROQ_API_KEY:
        try:
            return call_groq(
                prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                timeout_seconds=timeout_seconds,
                max_tokens=max_tokens,
                response_format=response_format,
            )
        except Exception as groq_err:
            if OPENAI_API_KEY:
                logger.warning("Groq failed (%s); falling back to OpenAI.", groq_err)
                return call_openai(prompt, system_prompt=system_prompt, temperature=temperature, timeout_seconds=timeout_seconds)
            raise
    elif OPENAI_API_KEY:
        return call_openai(prompt, system_prompt=system_prompt, temperature=temperature, timeout_seconds=timeout_seconds)
    else:
        return call_ollama_local(prompt, system_prompt=system_prompt, temperature=temperature, timeout_seconds=timeout_seconds)



def calculate_match_score(required_skills: List[str], matching_skills: List[str], missing_skills: List[str]) -> Dict[str, Any]:
    """
    Calculates transparent match percentage based on matched required skills.
    Formula: matched / total_required * 100
    """
    clean_req = [s.strip() for s in required_skills if s.strip()]
    clean_match = [s.strip() for s in matching_skills if s.strip()]
    clean_miss = [s.strip() for s in missing_skills if s.strip()]

    total_criteria = len(clean_req)
    if total_criteria == 0:
        total_criteria = len(clean_match) + len(clean_miss)

    if total_criteria > 0:
        matched_count = len(clean_match)
        percentage = round((matched_count / total_criteria) * 100)
        percentage = max(0, min(100, percentage))
    else:
        percentage = 50

    return {
        "match_percentage": percentage,
        "matched_count": len(clean_match),
        "total_criteria": total_criteria,
        "criteria_note": f"{len(clean_match)} of {total_criteria} required criteria identified in Master Resume"
    }


def analyze_and_tailor_unified(jd_text: str, resume_text: str) -> Dict[str, Any]:
    """
    Unified single-round LLM execution that performs deep requirement analysis
    AND generates tailored resume sections in one high-efficiency pass (~40s vs 140s).
    Strictly follows anti-fabrication guidelines.
    """
    system_prompt = (
        "You are an elite, truthful ATS and resume tailoring assistant.\n"
        "STRICT ANTI-FABRICATION RULE:\n"
        "- The Master Resume is the ONLY source of truth.\n"
        "- NEVER invent companies, job titles, employment dates, years of experience, degrees, certifications, "
        "skills, projects, clients, achievements, metrics, responsibilities, or salary.\n"
        "- If the Job Description requires something that does NOT appear in the Master Resume, "
        "you MUST place it in 'missing_skills'. DO NOT claim the candidate possesses it.\n"
        "- Place in 'matching_skills' ONLY skills that are explicitly present in the Master Resume.\n"
        "- Rephrase and strengthen bullet points using strong action verbs, strictly preserving real metrics.\n"
        "- Return ONLY valid JSON matching the exact schema."
    )

    user_prompt = f"""
Analyze the following Job Description (JD) against the Master Resume and generate both the analysis and the tailored resume content.

=== JOB DESCRIPTION ===
{jd_text[:3500]}

=== MASTER RESUME (SOURCE OF TRUTH) ===
{resume_text[:3500]}

=== OUTPUT INSTRUCTIONS ===
Return a single JSON object with two main sections: 'analysis' and 'tailored_resume'.
1. 'analysis':
   - job_title, required_skills, preferred_skills, soft_skills, responsibilities, education_requirements, experience_requirements, keywords, matching_skills, missing_skills, relevant_experience, relevant_projects, resume_summary, improvement_suggestions.
2. 'tailored_resume':
   - summary: 3-4 sentence professional summary tailored to JD using ONLY real Master Resume facts.
   - skills: object with technical, tools, soft_skills, matching_with_jd, missing_from_resume.
   - experience: array of roles from Master Resume. Rewrite 2-4 bullets per role with strong action verbs. Preserve exact companies, roles, and dates.
   - projects: array of relevant projects found in Master Resume.
   - education: array of authentic degrees and institutions from Master Resume.
   - certifications: array of certifications from Master Resume (or empty if none).

Return ONLY this JSON structure:
{{
  "analysis": {{
    "job_title": "string",
    "required_skills": ["string"],
    "preferred_skills": ["string"],
    "soft_skills": ["string"],
    "responsibilities": ["string"],
    "education_requirements": ["string"],
    "experience_requirements": ["string"],
    "keywords": ["string"],
    "matching_skills": ["string"],
    "missing_skills": ["string"],
    "relevant_experience": ["string"],
    "relevant_projects": ["string"],
    "resume_summary": "string",
    "improvement_suggestions": ["string"]
  }},
  "tailored_resume": {{
    "summary": "string",
    "skills": {{
      "technical": ["string"],
      "tools": ["string"],
      "soft_skills": ["string"],
      "matching_with_jd": ["string"],
      "missing_from_resume": ["string"]
    }},
    "experience": [
      {{
        "role": "string",
        "company": "string",
        "duration": "string",
        "location": "string",
        "bullets": ["string"]
      }}
    ],
    "projects": [
      {{
        "name": "string",
        "technologies": "string",
        "bullets": ["string"]
      }}
    ],
    "education": [
      {{
        "degree": "string",
        "institution": "string",
        "year": "string"
      }}
    ],
    "certifications": ["string"]
  }}
}}
"""

    raw_response = call_ollama(prompt=user_prompt, system_prompt=system_prompt, temperature=0.1, timeout_seconds=300)
    parsed = safe_extract_json(raw_response)

    if not parsed or "analysis" not in parsed:
        logger.error("Failed to parse unified response: %s", raw_response)
        raise ValueError("Could not parse structured analysis from local AI model. Please try again.")

    analysis = parsed.get("analysis", {})
    tailored = parsed.get("tailored_resume", {})

    # Compute match metrics
    match_metrics = calculate_match_score(
        analysis.get("required_skills", []),
        analysis.get("matching_skills", []),
        analysis.get("missing_skills", [])
    )
    analysis["match_metrics"] = match_metrics

    return {
        "analysis": analysis,
        "tailored_resume": tailored
    }


def analyze_resume_against_jd(jd_text: str, resume_text: str) -> Dict[str, Any]:
    """
    Backwards-compatible analysis function.
    """
    unified = analyze_and_tailor_unified(jd_text, resume_text)
    return unified["analysis"]


CORE_RESUME_SECTIONS = (
    "name",
    "contact",
    "summary",
    "skills",
    "experience",
    "projects",
    "education",
    "certifications",
)


def _strip_resume_images(resume_obj: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep copy of resume_obj without large base64 image payloads for LLM context."""
    sanitized = copy.deepcopy(resume_obj)
    sanitized.pop("photo", None)
    projects = sanitized.get("projects")
    if isinstance(projects, list):
        for proj in projects:
            if isinstance(proj, dict):
                proj.pop("image", None)
                proj.pop("photo", None)
    return sanitized


def _restore_resume_images(
    updated_resume: Dict[str, Any],
    original_resume: Dict[str, Any],
    remove_candidate_photo: bool = False,
) -> Dict[str, Any]:
    """Preserve candidate photo and project screenshots on updated_resume unless explicitly removed."""
    if not remove_candidate_photo and original_resume.get("photo") and not updated_resume.get("photo"):
        updated_resume["photo"] = original_resume["photo"]

    orig_projects = original_resume.get("projects")
    upd_projects = updated_resume.get("projects")
    if isinstance(orig_projects, list) and isinstance(upd_projects, list):
        images_by_name = {
            str(p.get("name") or "").strip().lower(): (p.get("image") or p.get("photo"))
            for p in orig_projects
            if isinstance(p, dict) and (p.get("image") or p.get("photo"))
        }
        for idx, proj in enumerate(upd_projects):
            if not isinstance(proj, dict) or proj.get("image") or proj.get("photo"):
                continue
            p_key = str(proj.get("name") or "").strip().lower()
            matched_img = images_by_name.get(p_key)
            if not matched_img and idx < len(orig_projects) and isinstance(orig_projects[idx], dict):
                matched_img = orig_projects[idx].get("image") or orig_projects[idx].get("photo")
            if matched_img:
                proj["image"] = matched_img

    for meta_key in ("tailoring_metadata", "job_title", "target_role", "ats_mode", "locked_fields"):
        if meta_key in original_resume and meta_key not in updated_resume:
            updated_resume[meta_key] = copy.deepcopy(original_resume[meta_key])

    return updated_resume


def _validate_copilot_response(
    parsed: Any,
    current_resume: Dict[str, Any],
) -> Optional[str]:
    """
    Validate that the LLM returned {updated_resume, changes[], assistant_message}
    and that every existing resume section is still present with the expected type.
    Returns None when valid, or an error description string when invalid.
    """
    if not isinstance(parsed, dict):
        return "Response is not a JSON object."

    updated_resume = parsed.get("updated_resume")
    if not isinstance(updated_resume, dict) or len(updated_resume) == 0:
        return "Missing or invalid 'updated_resume' object."

    changes = parsed.get("changes")
    if not isinstance(changes, list) or not any(isinstance(c, str) and c.strip() for c in changes):
        return "Missing or empty 'changes' string array."

    assistant_message = parsed.get("assistant_message")
    if not isinstance(assistant_message, str) or not assistant_message.strip():
        return "Missing or empty 'assistant_message' string."

    for sec in CORE_RESUME_SECTIONS:
        if sec not in current_resume or current_resume[sec] is None:
            continue
        if sec not in updated_resume or updated_resume[sec] is None:
            return f"Missing required resume section '{sec}' in 'updated_resume'."

        val = updated_resume[sec]
        if sec == "name":
            if not isinstance(val, str) or (str(current_resume[sec]).strip() and not val.strip()):
                return "Section 'name' must be a non-empty string."
        elif sec == "summary":
            if not isinstance(val, str):
                return "Section 'summary' must be a string."
        elif sec == "contact":
            if not isinstance(val, dict):
                return "Section 'contact' must be an object."
        elif sec == "skills":
            if not isinstance(val, (dict, list)):
                return "Section 'skills' must be an object or array."
        elif sec in ("experience", "projects"):
            if not isinstance(val, list) or not all(isinstance(item, dict) for item in val):
                return f"Section '{sec}' must be an array of objects."
        elif sec in ("education", "certifications"):
            if not isinstance(val, list):
                return f"Section '{sec}' must be an array."

    return None


def copilot_chat_edit_resume(
    current_resume: Dict[str, Any],
    mode: str = "multi",
    user_instruction: str = "",
    image_data: Optional[str] = None,
    images_data: Optional[List[str]] = None,
    jd_text: str = "",
    master_resume: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Send {currentResume, mode, userInstruction} to the LLM (Groq openai/gpt-oss-120b)
    forcing JSON output {updated_resume, changes[], assistant_message}.
    Validates that all existing sections remain present and retries once on invalid JSON/schema.
    """
    if not isinstance(current_resume, dict) or not current_resume:
        raise ValueError("No resume data found. Please generate your resume first.")

    normalized_mode = "single" if str(mode).strip().lower() == "single" else "multi"
    raw_instruction = (user_instruction or "").strip()

    # Gather attached images and extract OCR text if present
    all_images: List[str] = []
    if isinstance(images_data, list):
        for img in images_data:
            if isinstance(img, str) and len(img) > 30 and img not in all_images:
                all_images.append(img)
    if isinstance(image_data, str) and len(image_data) > 30 and image_data not in all_images:
        all_images.append(image_data)

    combined_ocr_text = ""
    if all_images:
        try:
            from services.image_ocr import extract_text_from_image_b64

            ocr_parts = []
            for idx, img in enumerate(all_images):
                extracted = extract_text_from_image_b64(img)
                if extracted and extracted.strip():
                    ocr_parts.append(f"[Screenshot {idx + 1} Extracted Text]:\n{extracted.strip()}")
            combined_ocr_text = "\n\n".join(ocr_parts).strip()
        except Exception as ocr_err:
            logger.warning("Copilot image OCR warning: %s", ocr_err)

    inst_lower = raw_instruction.lower()
    wants_profile_photo = bool(
        all_images
        and any(
            kw in inst_lower
            for kw in (
                "use as photo",
                "use this photo",
                "profile photo",
                "profile picture",
                "candidate photo",
                "my photo",
                "headshot",
                "avatar",
            )
        )
    )
    remove_photo = any(kw in inst_lower for kw in ("remove photo", "delete photo", "remove profile photo"))

    if wants_profile_photo and not any(
        kw in inst_lower for kw in ("summary", "skill", "experience", "project", "education", "certif", "email", "phone")
    ):
        updated_with_photo = copy.deepcopy(current_resume)
        updated_with_photo["photo"] = all_images[0]
        changes = ["Updated candidate profile photo from the attached image."]
        return {
            "updated_resume": updated_with_photo,
            "updated_content": updated_with_photo,
            "changes": changes,
            "assistant_message": "Updated your candidate profile photo on the resume.",
            "image_extracted_text": combined_ocr_text,
        }

    effective_instruction = raw_instruction
    if combined_ocr_text:
        if effective_instruction:
            effective_instruction = f"{effective_instruction}\n\n{combined_ocr_text}"
        else:
            effective_instruction = (
                "Incorporate the relevant details from this attached screenshot into the resume:\n\n"
                f"{combined_ocr_text}"
            )

    if not effective_instruction:
        raise ValueError("Please enter an instruction or attach a readable screenshot.")

    sanitized_resume = _strip_resume_images(current_resume)
    from services.ats_optimizer import _extract_locked_fields, enforce_locks

    locked_source = master_resume if isinstance(master_resume, dict) and master_resume.get("experience") else sanitized_resume
    locked_fields = sanitized_resume.get("locked_fields") or _extract_locked_fields(locked_source)
    request_payload = {
        "currentResume": sanitized_resume,
        "mode": normalized_mode,
        "userInstruction": effective_instruction,
        "LOCKED_FIELDS": locked_fields,
    }

    system_prompt = (
        "You are an expert AI Resume Copilot editor.\n"
        "You receive a JSON input containing {currentResume, mode, userInstruction, LOCKED_FIELDS}.\n"
        "userInstruction acts as USER_OVERRIDE. You MUST apply userInstruction accurately to currentResume and return ONLY a single valid JSON object.\n\n"
        "REQUIRED OUTPUT JSON SCHEMA:\n"
        "{\n"
        '  "updated_resume": { ...complete updated resume JSON... },\n'
        '  "changes": ["concise description of each change made"],\n'
        '  "assistant_message": "friendly 1-2 sentence response summarizing what was updated"\n'
        "}\n\n"
        "STRICT RULES:\n"
        "1. Output ONLY raw valid JSON matching the exact schema above. No markdown fences, no commentary, no extra top-level keys.\n"
        "2. Apply userInstruction directly and faithfully to updated_resume (additions, rewrites, edits, deletions, reformatting, ordering, word-count constraints, etc.).\n"
        "3. LOCKED_FIELDS RULE: For every experience/internship entry, company, role, dates (duration), and location are LOCKED and must be copied EXACTLY from LOCKED_FIELDS unless userInstruction explicitly says to change that specific field (and only that field).\n"
        "4. Preserve ALL existing top-level sections present in currentResume (name, contact, summary, skills, experience, projects, education, certifications). Never drop any section key or wipe unrelated sections.\n"
        "5. Preserve all untouched entries, companies, roles, dates, degrees, and bullet points verbatim.\n"
        "6. Mode guidance: if mode is 'single', keep added/edited text crisp and concise so it fits cleanly on 1 A4 page; if mode is 'multi', apply full professional detail.\n"
        "7. Keep bullet points clean strings ending with a single period and no newline characters inside bullets.\n"
        "8. ATS rules: never use 'Ongoing' in dates (use 'Present' and 'Mon YYYY - Mon YYYY'), never use emojis/icons, never invent metrics or unverified skills, preserve the skills schema format from currentResume (e.g. [{\"category\": \"LANGUAGES\", \"items\": [...]}]), handle skill commands directly on updated_resume.skills (e.g. 'add Docker to skills', 'move Spring Boot to Targeted JD Stack', or creating TARGETED JD STACK first if missing), and for 'single' mode merge small skill categories rather than dropping verified skills.\n"
        "9. 'changes' MUST be a non-empty array of clear strings listing every modification made.\n"
        "10. 'assistant_message' MUST be a clear, friendly message confirming the exact update."
    )

    jd_context = f"\n\nTarget Job Description (reference only):\n{jd_text[:1500]}" if jd_text else ""
    base_user_prompt = (
        "Apply the userInstruction in the following payload and return ONLY valid JSON "
        "with keys updated_resume, changes, assistant_message:\n\n"
        f"{json.dumps(request_payload, ensure_ascii=False)}{jd_context}"
    )

    last_validation_error = "Invalid JSON output."
    parsed_result: Optional[Dict[str, Any]] = None

    for attempt in range(2):
        prompt_to_send = base_user_prompt
        if attempt == 1:
            prompt_to_send = (
                f"{base_user_prompt}\n\n"
                f"RETRY NOTICE: Your previous response was rejected because: {last_validation_error}\n"
                "Return ONLY a single valid JSON object containing exact keys "
                '"updated_resume", "changes" (non-empty string array), and "assistant_message" (string), '
                "preserving every section key from currentResume."
            )

        raw_response = call_ollama(
            prompt=prompt_to_send,
            system_prompt=system_prompt,
            temperature=0.1,
            timeout_seconds=60,
            max_tokens=6144,
            response_format={"type": "json_object"},
        )
        candidate = safe_extract_json(raw_response)
        validation_err = _validate_copilot_response(candidate, sanitized_resume)
        if validation_err is None:
            parsed_result = candidate
            break
        last_validation_error = validation_err
        logger.warning("Copilot chat attempt %d failed validation: %s", attempt + 1, validation_err)

    if parsed_result is None:
        raise ValueError(
            "The AI model returned an invalid JSON format after retrying. "
            "Please try rephrasing your instruction and try again."
        )

    updated_resume = _restore_resume_images(
        parsed_result["updated_resume"],
        current_resume,
        remove_candidate_photo=remove_photo,
    )
    from services.ats_optimizer import _parse_explicit_lock_overrides

    updated_resume, lock_warnings = enforce_locks(
        updated_resume,
        locked_fields,
        user_instruction=effective_instruction,
    )
    overrides = _parse_explicit_lock_overrides(effective_instruction)
    if any(overrides.values()) and isinstance(updated_resume.get("experience"), list):
        refreshed_locks = []
        for idx, exp in enumerate(updated_resume["experience"]):
            if isinstance(exp, dict):
                refreshed_locks.append({
                    "index": idx,
                    "company": exp.get("company", ""),
                    "role": exp.get("role") or exp.get("title") or "",
                    "dates": exp.get("duration") or exp.get("dates") or "",
                    "location": exp.get("location") or "",
                })
        updated_resume["locked_fields"] = refreshed_locks
    elif locked_fields:
        updated_resume["locked_fields"] = locked_fields
    if wants_profile_photo and all_images:
        updated_resume["photo"] = all_images[0]

    clean_changes = [str(c).strip() for c in parsed_result["changes"] if str(c).strip()]
    for lw in lock_warnings:
        if lw not in clean_changes:
            clean_changes.append(lw)
    assistant_message = str(parsed_result["assistant_message"]).strip()

    if isinstance(updated_resume.get("tailoring_metadata"), dict):
        prev_changes = updated_resume["tailoring_metadata"].get("changes_applied", [])
        if isinstance(prev_changes, list):
            updated_resume["tailoring_metadata"]["changes_applied"] = clean_changes + prev_changes

    return {
        "updated_resume": updated_resume,
        "updated_content": updated_resume,
        "changes": clean_changes,
        "assistant_message": assistant_message,
        "image_extracted_text": combined_ocr_text,
    }
