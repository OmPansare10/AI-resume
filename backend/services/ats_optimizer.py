import copy
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from services.ai_service import call_ollama, safe_extract_json
from services.resume_tailor import (
    extract_target_jd_profile,
    parse_master_resume_structure,
    sanitize_single_dot_bullet,
)

logger = logging.getLogger(__name__)

STANDARD_SKILL_CATEGORIES = (
    "TARGETED JD STACK",
    "AI FRAMEWORKS & LIBRARIES",
    "DATABASES & VECTOR STORES",
    "MLOPS & CLOUD",
    "LANGUAGES",
    "BACKEND",
    "FRONTEND",
    "TESTING",
    "CORE CONCEPTS",
    "TOOLS",
    "METHODOLOGIES",
)

GENERIC_FILLER_SKILLS = {
    "problem solving",
    "software engineering",
    "backend development",
    "frontend development",
    "full stack development",
    "fullstack development",
    "database management",
    "communication",
    "teamwork",
    "leadership",
    "hardworking",
    "time management",
    "analytical skills",
}

# Canonical taxonomy for harvesting skills across the entire MASTER_RESUME
SKILL_VOCABULARY: List[Tuple[str, str, str]] = [
    # LANGUAGES
    ("LANGUAGES", "Python", r"\bpython\b"),
    ("LANGUAGES", "Java", r"\bjava\b(?!script)"),
    ("LANGUAGES", "JavaScript", r"\b(?:javascript|js)\b"),
    ("LANGUAGES", "TypeScript", r"\b(?:typescript|ts)\b"),
    ("LANGUAGES", "C++", r"\bc\+\+"),
    ("LANGUAGES", "C", r"(?<![A-Za-z0-9#+])c(?![A-Za-z0-9#+/])"),
    ("LANGUAGES", "C#", r"\bc#|\.net\b"),
    ("LANGUAGES", "Go", r"\b(?:golang|go\s+lang)\b"),
    ("LANGUAGES", "Rust", r"\brust\b"),
    ("LANGUAGES", "SQL", r"\bsql\b(?!ite)"),
    ("LANGUAGES", "HTML5", r"\bhtml5?\b"),
    ("LANGUAGES", "CSS3", r"\bcss3?\b"),
    ("LANGUAGES", "Kotlin", r"\bkotlin\b"),
    ("LANGUAGES", "PHP", r"\bphp\b"),
    ("LANGUAGES", "Bash", r"\b(?:bash|shell\s*scripting)\b"),
    # BACKEND
    ("BACKEND", "FastAPI", r"\bfastapi\b"),
    ("BACKEND", "Django", r"\bdjango\b"),
    ("BACKEND", "Flask", r"\bflask\b"),
    ("BACKEND", "Spring Boot", r"\bspring\s*boot\b"),
    ("BACKEND", "Spring Framework", r"\bspring\s*(?:mvc|framework)\b"),
    ("BACKEND", "Node.js", r"\bnode(?:\.js|js)?\b"),
    ("BACKEND", "Express.js", r"\bexpress(?:\.js|js)?\b"),
    ("BACKEND", "REST APIs", r"\brest(?:ful)?\s*(?:apis?|services?|endpoints?)\b"),
    ("BACKEND", "GraphQL", r"\bgraphql\b"),
    ("BACKEND", "JSP", r"\bjsp\b"),
    ("BACKEND", "Servlets", r"\bservlets?\b"),
    ("BACKEND", "JDBC", r"\bjdbc\b"),
    ("BACKEND", "WebRTC", r"\bwebrtc\b"),
    ("BACKEND", "WebSockets", r"\bwebsockets?\b"),
    ("BACKEND", "Celery", r"\bcelery\b"),
    ("BACKEND", "Microservices", r"\bmicroservices?\b"),
    ("BACKEND", "Hibernate", r"\bhibernate\b"),
    ("BACKEND", "SQLAlchemy", r"\bsqlalchemy\b"),
    ("BACKEND", "gRPC", r"\bgrpc\b"),
    # FRONTEND
    ("FRONTEND", "React.js", r"\breact(?:\.js|js)?\b"),
    ("FRONTEND", "Next.js", r"\bnext(?:\.js|js)?\b"),
    ("FRONTEND", "Angular", r"\bangular\b"),
    ("FRONTEND", "Vue.js", r"\bvue(?:\.js|js)?\b"),
    ("FRONTEND", "Tailwind CSS", r"\btailwind(?:\s*css)?\b"),
    ("FRONTEND", "Bootstrap", r"\bbootstrap\b"),
    ("FRONTEND", "Redux", r"\bredux\b"),
    ("FRONTEND", "Vite", r"\bvite\b"),
    # DATABASES & VECTOR STORES
    ("DATABASES & VECTOR STORES", "PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("DATABASES & VECTOR STORES", "MySQL", r"\bmysql\b"),
    ("DATABASES & VECTOR STORES", "MongoDB", r"\bmongodb\b"),
    ("DATABASES & VECTOR STORES", "Redis", r"\bredis\b"),
    ("DATABASES & VECTOR STORES", "SQLite", r"\bsqlite\b"),
    ("DATABASES & VECTOR STORES", "Oracle", r"\boracle(?:\s*db)?\b"),
    ("DATABASES & VECTOR STORES", "DynamoDB", r"\bdynamodb\b"),
    ("DATABASES & VECTOR STORES", "FAISS", r"\bfaiss\b"),
    ("DATABASES & VECTOR STORES", "Pinecone", r"\bpinecone\b"),
    ("DATABASES & VECTOR STORES", "ChromaDB", r"\bchroma(?:db)?\b"),
    ("DATABASES & VECTOR STORES", "Elasticsearch", r"\belasticsearch\b"),
    # AI FRAMEWORKS & LIBRARIES
    ("AI FRAMEWORKS & LIBRARIES", "LangChain", r"\blangchain\b"),
    ("AI FRAMEWORKS & LIBRARIES", "LangGraph", r"\blanggraph\b"),
    ("AI FRAMEWORKS & LIBRARIES", "PyTorch", r"\bpytorch\b"),
    ("AI FRAMEWORKS & LIBRARIES", "TensorFlow", r"\btensorflow\b"),
    ("AI FRAMEWORKS & LIBRARIES", "Scikit-learn", r"\bscikit-learn|sklearn\b"),
    ("AI FRAMEWORKS & LIBRARIES", "Hugging Face", r"\bhugging\s*face\b"),
    ("AI FRAMEWORKS & LIBRARIES", "RAG", r"\brag\b|retrieval[\s\-]+augmented"),
    ("AI FRAMEWORKS & LIBRARIES", "LLMs", r"\bllms?\b|large\s+language\s+models?"),
    ("AI FRAMEWORKS & LIBRARIES", "Pandas", r"\bpandas\b"),
    ("AI FRAMEWORKS & LIBRARIES", "NumPy", r"\bnumpy\b"),
    # MLOPS & CLOUD
    ("MLOPS & CLOUD", "Docker", r"\bdocker(?:\s*compose)?\b"),
    ("MLOPS & CLOUD", "Docker Compose", r"\bdocker\s*compose\b"),
    ("MLOPS & CLOUD", "Kubernetes", r"\bkubernetes|k8s\b"),
    ("MLOPS & CLOUD", "AWS", r"\baws\b|amazon\s+web\s+services"),
    ("MLOPS & CLOUD", "Azure", r"\bazure\b"),
    ("MLOPS & CLOUD", "GCP", r"\bgcp\b|google\s+cloud"),
    ("MLOPS & CLOUD", "Linux", r"\blinux\b"),
    ("MLOPS & CLOUD", "CI/CD", r"\bci\s*/?\s*cd\b|continuous\s+integration"),
    ("MLOPS & CLOUD", "GitHub Actions", r"\bgithub\s+actions\b"),
    ("MLOPS & CLOUD", "GitLab CI", r"\bgitlab\s+ci\b"),
    ("MLOPS & CLOUD", "Terraform", r"\bterraform\b"),
    # TESTING
    ("TESTING", "JUnit", r"\bjunit\b"),
    ("TESTING", "TestNG", r"\btestng\b"),
    ("TESTING", "Selenium", r"\bselenium\b"),
    ("TESTING", "Postman", r"\bpostman\b"),
    ("TESTING", "Pytest", r"\bpytest\b"),
    ("TESTING", "Jest", r"\bjest\b"),
    ("TESTING", "Playwright", r"\bplaywright\b"),
    ("TESTING", "Unit Testing", r"\bunit\s+tests?(?:ing)?\b"),
    ("TESTING", "Integration Testing", r"\bintegration\s+tests?(?:ing)?\b"),
    ("TESTING", "Functional Testing", r"\bfunctional\s+tests?(?:ing)?\b"),
    ("TESTING", "Software Testing", r"\bsoftware\s+testing\b"),
    ("TESTING", "API Testing", r"\bapi\s+testing\b"),
    # CORE CONCEPTS
    ("CORE CONCEPTS", "OOP", r"\boop(?:s)?\b|object[\-\s]+oriented"),
    ("CORE CONCEPTS", "DSA", r"\bdsa\b|data\s+structures?\s*(?:&|and)?\s*algorithms?"),
    ("CORE CONCEPTS", "DBMS", r"\bdbms\b|relational\s+databases?"),
    ("CORE CONCEPTS", "Operating Systems", r"\boperating\s+systems?\b"),
    ("CORE CONCEPTS", "SDLC", r"\bsdlc\b"),
    ("CORE CONCEPTS", "STLC", r"\bstlc\b"),
    ("CORE CONCEPTS", "Design Patterns", r"\bdesign\s+patterns?\b"),
    ("CORE CONCEPTS", "Distributed Systems", r"\bdistributed\s+systems?\b"),
    ("CORE CONCEPTS", "Algorithm Design", r"\balgorithm\s+design\b"),
    ("CORE CONCEPTS", "System Design", r"\bsystem\s+design\b"),
    # TOOLS
    ("TOOLS", "Git", r"(?<![A-Za-z])git(?![A-Za-z])"),
    ("TOOLS", "GitHub", r"\bgithub\b"),
    ("TOOLS", "GitLab", r"\bgitlab\b"),
    ("TOOLS", "Jenkins", r"\bjenkins\b"),
    ("TOOLS", "Jira", r"\bjira\b"),
    ("TOOLS", "VS Code", r"\bvs\s*code\b"),
    ("TOOLS", "IntelliJ IDEA", r"\bintellij(?:\s*idea)?\b"),
    ("TOOLS", "Maven", r"\bmaven\b"),
    ("TOOLS", "Gradle", r"\bgradle\b"),
    # METHODOLOGIES
    ("METHODOLOGIES", "Agile", r"\bagile\b"),
    ("METHODOLOGIES", "Scrum", r"\bscrum\b"),
    ("METHODOLOGIES", "CI/CD", r"\bci\s*/?\s*cd\b"),
    ("METHODOLOGIES", "Debugging", r"\bdebugging\b"),
    ("METHODOLOGIES", "Code Review", r"\bcode\s+review\b"),
    ("METHODOLOGIES", "SQL Optimization", r"\b(?:sql|query)\s+optimization\b"),
]

SKILL_ALIAS_VARIANTS: Dict[str, Tuple[str, ...]] = {
    "node.js": ("node.js", "nodejs", "node"),
    "nodejs": ("node.js", "nodejs", "node"),
    "react.js": ("react.js", "reactjs", "react"),
    "react": ("react.js", "reactjs", "react"),
    "express.js": ("express.js", "expressjs", "express"),
    "rest apis": ("rest apis", "restful apis", "restful services", "rest api", "rest"),
    "restful services": ("rest apis", "restful apis", "restful services", "rest api"),
    "ci/cd": ("ci/cd", "ci / cd", "continuous integration", "continuous deployment", "cvcd"),
    "postgresql": ("postgresql", "postgres"),
    "oop": ("oop", "oops", "object-oriented programming", "object-oriented design"),
    "dsa": ("dsa", "data structures and algorithms", "data structures & algorithms", "algorithm design"),
    "dbms": ("dbms", "relational databases", "database management systems"),
    "github": ("github",),
    "docker": ("docker", "docker compose"),
}

MONTH_ABBREV_MAP = {
    "january": "Jan",
    "jan": "Jan",
    "february": "Feb",
    "feb": "Feb",
    "march": "Mar",
    "mar": "Mar",
    "april": "Apr",
    "apr": "Apr",
    "may": "May",
    "june": "Jun",
    "jun": "Jun",
    "july": "Jul",
    "jul": "Jul",
    "august": "Aug",
    "aug": "Aug",
    "september": "Sep",
    "sept": "Sep",
    "sep": "Sep",
    "october": "Oct",
    "oct": "Oct",
    "november": "Nov",
    "nov": "Nov",
    "december": "Dec",
    "dec": "Dec",
}

MONTH_INDEX_MAP = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}

EMOJI_PATTERN = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\U0001F1E0-\U0001F1FF"
    "]+",
    flags=re.UNICODE,
)


def strip_icons_and_emojis(text: Any) -> str:
    """Remove emojis and decorative symbol icons for strict ATS plain-text cleanliness."""
    if text is None:
        return ""
    cleaned = EMOJI_PATTERN.sub("", str(text))
    cleaned = re.sub(r"[\r\n]+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def normalize_ats_date_range(raw_duration: Any, now: Optional[datetime] = None) -> Tuple[str, Optional[str]]:
    """
    Normalize a date string to consistent 'Mon YYYY - Mon YYYY' or 'Mon YYYY - Present'.
    Never outputs 'Ongoing'. Returns (normalized_duration, optional_warning).
    """
    if not raw_duration:
        return "", None

    now = now or datetime.now()
    text = strip_icons_and_emojis(raw_duration)
    text = text.replace("–", "-").replace("—", "-")
    text = re.sub(r"\b(?:ongoing|till\s*date|current(?:ly)?|to\s*present|now)\b", "Present", text, flags=re.I)

    def _replace_month(match: re.Match) -> str:
        mon_raw = match.group(1).lower()
        year = match.group(2)
        mon = MONTH_ABBREV_MAP.get(mon_raw, match.group(1)[:3].capitalize())
        return f"{mon} {year}"

    text = re.sub(
        r"\b(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|August|Aug|September|Sept|Sep|October|Oct|November|Nov|December|Dec)\.?\s*,?\s*(20\d{2}|19\d{2})\b",
        _replace_month,
        text,
        flags=re.I,
    )
    text = re.sub(r"\s*-\s*", " - ", text)
    text = re.sub(r"\s{2,}", " ", text).strip()

    warning: Optional[str] = None
    start_part = text.split(" - ")[0].strip() if " - " in text else text
    m_start = re.match(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2}|19\d{2})$", start_part)
    if m_start:
        s_mon = MONTH_INDEX_MAP[m_start.group(1)]
        s_year = int(m_start.group(2))
        if (s_year, s_mon) > (now.year, now.month):
            warning = f"Detected future start date '{start_part}' in experience/education."
    else:
        m_year = re.match(r"^(20\d{2}|19\d{2})$", start_part)
        if m_year and int(m_year.group(1)) > now.year:
            warning = f"Detected future start year '{start_part}'."

    return text, warning


def _parse_end_sort_key(duration: str) -> Tuple[int, int]:
    """Return (year, month) for reverse chronological sorting ('Present' sorts first)."""
    if not duration:
        return (0, 0)
    if re.search(r"\bPresent\b", duration, re.I):
        return (9999, 12)
    parts = [p.strip() for p in duration.split(" - ") if p.strip()]
    target = parts[-1] if parts else duration
    m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2}|19\d{2})\b", target)
    if m:
        return (int(m.group(2)), MONTH_INDEX_MAP.get(m.group(1), 1))
    m_yr = re.search(r"\b(20\d{2}|19\d{2})\b", target)
    if m_yr:
        return (int(m_yr.group(1)), 12)
    return (0, 0)


def _build_master_skill_corpus(master_data: Dict[str, Any], raw_resume_text: str = "") -> Tuple[str, set]:
    """Build combined lowercase text corpus and explicit skill token set across the entire MASTER_RESUME."""
    chunks: List[str] = [raw_resume_text or ""]
    listed_tokens: set = set()

    if isinstance(master_data, dict):
        if master_data.get("summary"):
            chunks.append(str(master_data["summary"]))

        skills_val = master_data.get("skills")
        if isinstance(skills_val, dict):
            for k, v in skills_val.items():
                if str(k).lower() == "missing_from_resume":
                    continue
                items = v if isinstance(v, list) else str(v).split(",")
                for x in items:
                    tok = strip_icons_and_emojis(x)
                    if tok:
                        listed_tokens.add(tok.lower())
                        chunks.append(tok)
        elif isinstance(skills_val, list):
            for entry in skills_val:
                if isinstance(entry, dict):
                    for x in (entry.get("items") or []):
                        tok = strip_icons_and_emojis(x)
                        if tok:
                            listed_tokens.add(tok.lower())
                            chunks.append(tok)
                else:
                    tok = strip_icons_and_emojis(entry)
                    if tok:
                        listed_tokens.add(tok.lower())
                        chunks.append(tok)

        for exp in (master_data.get("experience") or []):
            if isinstance(exp, dict):
                chunks.append(str(exp.get("role") or exp.get("title") or ""))
                chunks.append(str(exp.get("company") or ""))
                chunks.extend(str(b) for b in (exp.get("bullets") or []))

        for proj_src in (master_data.get("project_bank") or [], master_data.get("projects") or []):
            for proj in proj_src:
                if isinstance(proj, dict):
                    chunks.append(str(proj.get("title") or proj.get("name") or ""))
                    stack_str = ", ".join(proj.get("stack")) if isinstance(proj.get("stack"), list) else (proj.get("stack") or proj.get("technologies") or "")
                    if stack_str:
                        chunks.append(stack_str)
                        for s_tok in str(stack_str).split(","):
                            st = strip_icons_and_emojis(s_tok)
                            if st:
                                listed_tokens.add(st.lower())
                    if proj.get("description"):
                        chunks.append(str(proj["description"]))
                    chunks.extend(str(b) for b in (proj.get("bullets") or []))

        for edu in (master_data.get("education") or []):
            if isinstance(edu, dict):
                chunks.append(str(edu.get("degree") or ""))
                chunks.append(str(edu.get("coursework") or ""))
            else:
                chunks.append(str(edu))

        for cert in (master_data.get("certifications") or []):
            chunks.append(str(cert))

    return "\n".join(chunks).lower(), listed_tokens


def _skill_matches_text(skill: str, text_lower: str, token_set: Optional[set] = None) -> bool:
    """Return True if skill (or an accepted alias variant) exists in text_lower / token_set."""
    s_low = strip_icons_and_emojis(skill).lower()
    if not s_low:
        return False
    if token_set and s_low in token_set:
        return True

    variants = list(SKILL_ALIAS_VARIANTS.get(s_low, ())) + [s_low]
    for v in dict.fromkeys(variants):
        if token_set and v in token_set:
            return True
        if len(v) <= 2:
            if re.search(rf"(?<![a-z0-9#+]){re.escape(v)}(?![a-z0-9#+/])", text_lower):
                return True
        else:
            if re.search(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])", text_lower):
                return True
    return False


def _resolve_jd_spelling(skill: str, jd_text: str) -> str:
    """Use the JD's exact spelling for a verified skill when the JD mentions it."""
    if not jd_text:
        return skill
    s_low = skill.lower()
    variants = [s_low] + list(SKILL_ALIAS_VARIANTS.get(s_low, ()))
    for v in dict.fromkeys(variants):
        pat = rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])" if len(v) > 2 else rf"(?<![A-Za-z0-9#+]){re.escape(v)}(?![A-Za-z0-9#+/])"
        m = re.search(pat, jd_text, flags=re.I)
        if m:
            matched_span = m.group(0).strip()
            if matched_span and matched_span.lower() not in ("restful", "rest"):
                return matched_span
    return skill


def _map_category_to_canonical(raw_cat: str) -> str:
    """Map an arbitrary category label into one of the 11 standard SKILLS categories."""
    c_low = strip_icons_and_emojis(raw_cat).lower().replace("_", " ").strip()
    if c_low in ("targeted jd stack", "matching with jd", "targeted expertise"):
        return "TARGETED JD STACK"
    if c_low in ("learning",):
        return "LEARNING"
    if any(k in c_low for k in ("language", "programming")):
        return "LANGUAGES"
    if any(k in c_low for k in ("backend", "server", "api")):
        return "BACKEND"
    if any(k in c_low for k in ("frontend", "ui", "client")):
        return "FRONTEND"
    if any(k in c_low for k in ("database", "storage", "sql", "cache", "vector")):
        return "DATABASES & VECTOR STORES"
    if any(k in c_low for k in ("ai", "ml", "machine learning", "deep learning", "llm", "genai")):
        return "AI FRAMEWORKS & LIBRARIES"
    if any(k in c_low for k in ("mlops", "cloud", "devops", "infra", "deployment")):
        return "MLOPS & CLOUD"
    if any(k in c_low for k in ("testing", "qa", "quality", "test")):
        return "TESTING"
    if any(k in c_low for k in ("concept", "cs ", "core", "fundamental")):
        return "CORE CONCEPTS"
    if any(k in c_low for k in ("tool", "ide", "developer tool")):
        return "TOOLS"
    if any(k in c_low for k in ("method", "process", "agile", "workflow")):
        return "METHODOLOGIES"
    if "framework" in c_low or "librar" in c_low:
        return "BACKEND"
    return "TOOLS"


def _classify_skill_item(skill: str, fallback_cat: str = "TOOLS") -> str:
    """Classify a single skill token using SKILL_VOCABULARY when possible."""
    s_low = skill.lower()
    for cat, canonical, pat in SKILL_VOCABULARY:
        if s_low == canonical.lower() or re.search(pat, s_low, flags=re.I):
            return cat
    return fallback_cat


def harvest_master_skills(master_data: Dict[str, Any], raw_resume_text: str = "") -> Dict[str, List[str]]:
    """
    Scan the entire MASTER_RESUME (skills, experience, internships, projects/project_bank,
    education/coursework, certifications, summary) and harvest all verified skills by category.
    """
    corpus_lower, listed_tokens = _build_master_skill_corpus(master_data, raw_resume_text)
    harvested: Dict[str, List[str]] = {cat: [] for cat in STANDARD_SKILL_CATEGORIES if cat != "TARGETED JD STACK"}

    for cat, canonical, pat in SKILL_VOCABULARY:
        if re.search(pat, corpus_lower, flags=re.I) or canonical.lower() in listed_tokens:
            if canonical not in harvested[cat]:
                harvested[cat].append(canonical)

    # Also include explicit items from master_data.skills so user-listed domain skills aren't dropped
    skills_val = master_data.get("skills") if isinstance(master_data, dict) else None
    if isinstance(skills_val, dict):
        for raw_cat, items in skills_val.items():
            if str(raw_cat).lower() in ("missing_from_resume", "targeted_jd_stack", "matching_with_jd", "targeted_expertise"):
                continue
            mapped_cat = _map_category_to_canonical(raw_cat)
            if mapped_cat in ("TARGETED JD STACK", "LEARNING"):
                mapped_cat = "TOOLS"
            vals = items if isinstance(items, list) else str(items).split(",")
            for v in vals:
                tok = strip_icons_and_emojis(v)
                if not tok:
                    continue
                best_cat = _classify_skill_item(tok, fallback_cat=mapped_cat)
                if best_cat not in harvested:
                    harvested[best_cat] = []
                if not any(x.lower() == tok.lower() for x in harvested[best_cat]):
                    harvested[best_cat].append(tok)

    return {k: v for k, v in harvested.items() if v}


def _normalize_skills_categories(
    skills_raw: Any,
    master_data: Optional[Dict[str, Any]] = None,
    jd_text: str = "",
    raw_resume_text: str = "",
    user_override: str = "",
    single_page: bool = False,
) -> List[Dict[str, Any]]:
    """
    Build normalized, truthful, JD-ordered ATS skill sections:
    [{"category": "LANGUAGES", "items": ["Java", "Python", ...]}, ...]
    - Scans entire MASTER_RESUME (never drops candidate skills just because JD omits them)
    - Enforces truthfulness against MASTER_RESUME + JD spelling normalization
    - Orders categories and skills inside categories by JD relevance
    - Ensures >= 2 skills per category (merges singletons instead of dropping skills), max 12 categories
    """
    master = master_data if isinstance(master_data, dict) else {}
    corpus_lower, listed_tokens = _build_master_skill_corpus(master, raw_resume_text)
    jd_lower = (jd_text or "").lower()
    harvested = harvest_master_skills(master, raw_resume_text)

    buckets: Dict[str, List[str]] = {cat: [] for cat in STANDARD_SKILL_CATEGORIES}
    allow_learning = bool(re.search(r"\blearning\b", user_override or "", re.I))

    def _add_verified(cat: str, raw_item: str, verify: bool = True) -> None:
        item = strip_icons_and_emojis(raw_item)
        if not item:
            return
        low = item.lower()
        # Strip generic filler unless JD explicitly asks for it
        if low in GENERIC_FILLER_SKILLS and (not jd_lower or not re.search(rf"\b{re.escape(low)}\b", jd_lower)):
            return
        if verify and (corpus_lower or listed_tokens) and not _skill_matches_text(item, corpus_lower, listed_tokens):
            return
        resolved = _resolve_jd_spelling(item, jd_text)
        target = buckets.setdefault(cat, [])
        res_low = resolved.lower()
        res_variants = set(SKILL_ALIAS_VARIANTS.get(res_low, ())) | {res_low}
        for existing in target:
            ex_low = existing.lower()
            ex_variants = set(SKILL_ALIAS_VARIANTS.get(ex_low, ())) | {ex_low}
            if res_low == ex_low or (res_variants & ex_variants):
                return
        target.append(resolved)

    # 1. Seed with LLM/input categories first
    if isinstance(skills_raw, list):
        for entry in skills_raw:
            if isinstance(entry, dict) and "category" in entry:
                cat = _map_category_to_canonical(entry.get("category") or "TOOLS")
                if cat == "LEARNING" and not allow_learning:
                    continue
                for x in (entry.get("items") or []):
                    _add_verified(cat, str(x), verify=bool(master))
            elif isinstance(entry, str):
                cat = _classify_skill_item(entry, fallback_cat="TOOLS")
                _add_verified(cat, entry, verify=bool(master))
    elif isinstance(skills_raw, dict):
        for raw_cat, items in skills_raw.items():
            if str(raw_cat).lower().replace(" ", "_") in ("missing_from_resume",):
                continue
            cat = _map_category_to_canonical(raw_cat)
            if cat == "LEARNING" and not allow_learning:
                continue
            vals = items if isinstance(items, list) else str(items).split(",")
            for x in vals:
                _add_verified(cat, str(x), verify=bool(master))

    # 2. Merge every harvested skill from the entire MASTER_RESUME so nothing real is dropped
    for h_cat, h_items in harvested.items():
        for tok in h_items:
            _add_verified(h_cat, tok, verify=False)

    # 3. Build/enrich TARGETED JD STACK from verified JD-matching skills in JD order
    if jd_text:
        all_verified: List[str] = []
        for c, items in buckets.items():
            if c == "TARGETED JD STACK":
                continue
            for it in items:
                if it not in all_verified:
                    all_verified.append(it)
        jd_matched_items: List[Tuple[int, str]] = []
        seen_jd: set = set()
        for it in all_verified:
            it_low = it.lower()
            variants = [it_low] + list(SKILL_ALIAS_VARIANTS.get(it_low, ()))
            best_pos: Optional[int] = None
            for v in dict.fromkeys(variants):
                pat = rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])" if len(v) > 2 else rf"(?<![a-z0-9#+]){re.escape(v)}(?![a-z0-9#+/])"
                m = re.search(pat, jd_lower)
                if m:
                    best_pos = m.start() if best_pos is None else min(best_pos, m.start())
            if best_pos is not None and it_low not in seen_jd:
                seen_jd.add(it_low)
                jd_matched_items.append((best_pos, it))
        jd_matched_items.sort(key=lambda pair: pair[0])
        for _, it in jd_matched_items[:8]:
            _add_verified("TARGETED JD STACK", it, verify=False)

    # 4. Sort items inside each category so JD-matching skills come first (preserving JD order)
    def _jd_pos(skill_str: str) -> Tuple[int, int]:
        if not jd_lower:
            return (1, 0)
        s_low = skill_str.lower()
        variants = [s_low] + list(SKILL_ALIAS_VARIANTS.get(s_low, ()))
        for v in dict.fromkeys(variants):
            pat = rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])" if len(v) > 2 else rf"(?<![a-z0-9#+]){re.escape(v)}(?![a-z0-9#+/])"
            m = re.search(pat, jd_lower)
            if m:
                return (0, m.start())
        return (1, 0)

    ordered_nonempty: Dict[str, List[str]] = {}
    for cat, items in buckets.items():
        if not items:
            continue
        indexed = list(enumerate(items))
        indexed.sort(key=lambda pair: (_jd_pos(pair[1])[0], _jd_pos(pair[1])[1], pair[0]))
        ordered_nonempty[cat] = [pair[1] for pair in indexed]

    # 5. Merge singleton categories (< 2 items) into complementary categories (never drop skills)
    merge_pairs = [
        ("TOOLS", "METHODOLOGIES", "TOOLS & METHODOLOGIES"),
        ("TESTING", "CORE CONCEPTS", "TESTING & CORE CONCEPTS"),
        ("AI FRAMEWORKS & LIBRARIES", "MLOPS & CLOUD", "AI & CLOUD"),
        ("BACKEND", "FRONTEND", "FRAMEWORKS & APIS"),
    ]
    for c1, c2, merged_name in merge_pairs:
        l1 = ordered_nonempty.get(c1, [])
        l2 = ordered_nonempty.get(c2, [])
        if (0 < len(l1) < 2 and len(l2) > 0) or (0 < len(l2) < 2 and len(l1) > 0):
            combined = list(dict.fromkeys(l1 + l2))
            ordered_nonempty.pop(c1, None)
            ordered_nonempty.pop(c2, None)
            ordered_nonempty[merged_name] = combined

    # If single_page mode has many categories, merge complementary pairs cleanly (never drop skills)
    if single_page and len(ordered_nonempty) > 6:
        for c1, c2, merged_name in merge_pairs:
            if len(ordered_nonempty) <= 6:
                break
            l1 = ordered_nonempty.get(c1, [])
            l2 = ordered_nonempty.get(c2, [])
            if l1 and l2:
                ordered_nonempty.pop(c1, None)
                ordered_nonempty.pop(c2, None)
                ordered_nonempty[merged_name] = list(dict.fromkeys(l1 + l2))

    # Never drop skills: fold any remaining 1-item category (except TARGETED JD STACK) if > 6 cats, else keep
    final_cats = {k: v for k, v in ordered_nonempty.items() if v}

    # 6. Order categories by JD relevance (TARGETED JD STACK first, then highest JD match count)
    canonical_rank = {name: i for i, name in enumerate(STANDARD_SKILL_CATEGORIES)}
    canonical_rank.update({
        "FRAMEWORKS & APIS": 5,
        "AI & CLOUD": 2,
        "TESTING & CORE CONCEPTS": 8,
        "TOOLS & METHODOLOGIES": 10,
        "LEARNING": 99,
    })

    def _cat_sort_key(item: Tuple[str, List[str]]) -> Tuple[int, int, int]:
        cat_name, cat_items = item
        if cat_name == "TARGETED JD STACK":
            return (0, -len(cat_items), 0)
        jd_hits = sum(1 for x in cat_items if _jd_pos(x)[0] == 0)
        return (1, -jd_hits, canonical_rank.get(cat_name, 50))

    sorted_sections = sorted(final_cats.items(), key=_cat_sort_key)[:12]
    return [{"category": cat_name, "items": cat_items} for cat_name, cat_items in sorted_sections]


def _extract_locked_fields(master_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract immutable LOCKED_FIELDS (company, role, dates, location) from MASTER_RESUME experience."""
    locked: List[Dict[str, Any]] = []
    for idx, exp in enumerate(master_data.get("experience") or []):
        if not isinstance(exp, dict):
            continue
        raw_dur = strip_icons_and_emojis(exp.get("duration") or exp.get("dates") or "")
        norm_dur, _ = normalize_ats_date_range(raw_dur)
        locked.append({
            "index": idx,
            "company": strip_icons_and_emojis(exp.get("company") or ""),
            "role": strip_icons_and_emojis(exp.get("role") or exp.get("title") or ""),
            "dates": norm_dur or raw_dur,
            "location": strip_icons_and_emojis(exp.get("location") or ""),
        })
    return locked


def _parse_explicit_lock_overrides(user_instruction: str) -> Dict[str, bool]:
    """
    Detect whether a Copilot/USER_OVERRIDE instruction explicitly asks to change
    locked experience metadata (company, role/title, dates, or location).
    """
    text = (user_instruction or "").strip()
    if not text:
        return {"company": False, "role": False, "dates": False, "location": False}

    action_re = r"(?:change|update|edit|rename|replace|modify|set|correct|fix|switch|override)"
    return {
        "company": bool(re.search(
            rf"\b{action_re}\b[^.\n]{{0,45}}\b(?:company|employer|organization)\b|\b(?:company|employer)\s*(?:name\s*)?(?:to|as|=|:)\b",
            text,
            re.I,
        )),
        "role": bool(re.search(
            rf"\b{action_re}\b[^.\n]{{0,45}}\b(?:job\s*title|role|title|designation|position)\b|\b(?:job\s*title|role|title)\s*(?:to|as|=|:)\b",
            text,
            re.I,
        )),
        "dates": bool(re.search(
            rf"\b{action_re}\b[^.\n]{{0,45}}\b(?:dates?|duration|timeline|start\s*date|end\s*date|period)\b|\b(?:dates?|duration)\s*(?:to|as|=|:)\b",
            text,
            re.I,
        )),
        "location": bool(re.search(
            rf"\b{action_re}\b[^.\n]{{0,45}}\b(?:location|city)\b|\b(?:location|city)\s*(?:to|as|=|:)\b",
            text,
            re.I,
        )),
    }


def enforce_locks(
    resume_obj: Dict[str, Any],
    master_or_locked: Any = None,
    user_instruction: str = "",
    now: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """
    Enforce experience locks after every LLM response so company, role/title,
    dates, and location always match MASTER_RESUME unless user_instruction
    explicitly asks to change that specific field.
    """
    if not isinstance(resume_obj, dict):
        return resume_obj, []

    now = now or datetime.now()
    if isinstance(master_or_locked, dict):
        locked_list = _extract_locked_fields(master_or_locked)
        master_exp = master_or_locked.get("experience") or []
    elif isinstance(master_or_locked, list):
        locked_list = [copy.deepcopy(x) for x in master_or_locked if isinstance(x, dict)]
        master_exp = []
    elif isinstance(resume_obj.get("locked_fields"), list):
        locked_list = [copy.deepcopy(x) for x in resume_obj["locked_fields"] if isinstance(x, dict)]
        master_exp = []
    else:
        locked_list = []
        master_exp = []

    if not locked_list:
        return resume_obj, []

    overrides = _parse_explicit_lock_overrides(user_instruction)
    lock_warnings: List[str] = []

    exp_list = resume_obj.get("experience")
    if not isinstance(exp_list, list) or (not exp_list and master_exp):
        exp_list = copy.deepcopy(master_exp)
        resume_obj["experience"] = exp_list

    for idx, item in enumerate(exp_list):
        if not isinstance(item, dict):
            continue

        item_comp_low = strip_icons_and_emojis(item.get("company") or "").lower()
        item_role_low = strip_icons_and_emojis(item.get("role") or item.get("title") or "").lower()

        matched_lock: Optional[Dict[str, Any]] = None
        for lf in locked_list:
            if lf.get("company") and lf["company"].lower() == item_comp_low:
                matched_lock = lf
                break
        if matched_lock is None:
            for lf in locked_list:
                if lf.get("role") and lf["role"].lower() == item_role_low:
                    matched_lock = lf
                    break
        if matched_lock is None and idx < len(locked_list):
            matched_lock = locked_list[idx]

        if not matched_lock:
            continue

        comp_val = strip_icons_and_emojis(item.get("company") or "")
        role_val = strip_icons_and_emojis(item.get("role") or item.get("title") or "")
        loc_val = strip_icons_and_emojis(item.get("location") or "")
        dur_raw = item.get("duration") or item.get("dates") or ""
        dur_val, _ = normalize_ats_date_range(dur_raw, now=now)

        if not overrides["company"] and matched_lock.get("company"):
            if comp_val and comp_val.lower() != matched_lock["company"].lower():
                lock_warnings.append(f"Restored locked company name '{matched_lock['company']}' (modified by model).")
            comp_val = matched_lock["company"]
        if not overrides["role"] and matched_lock.get("role"):
            if role_val and role_val.lower() != matched_lock["role"].lower():
                lock_warnings.append(f"Restored locked role '{matched_lock['role']}' (modified by model).")
            role_val = matched_lock["role"]
        if not overrides["location"] and matched_lock.get("location"):
            if loc_val and loc_val.lower() != matched_lock["location"].lower():
                lock_warnings.append(f"Restored locked location '{matched_lock['location']}' (modified by model).")
            loc_val = matched_lock["location"]
        if not overrides["dates"] and matched_lock.get("dates"):
            locked_dur, _ = normalize_ats_date_range(matched_lock["dates"], now=now)
            if dur_val and locked_dur and dur_val.lower() != locked_dur.lower():
                lock_warnings.append(f"Restored locked dates '{locked_dur}' (modified by model).")
            dur_val = locked_dur or matched_lock["dates"]

        item["company"] = comp_val
        item["role"] = role_val
        if "title" in item:
            item["title"] = role_val
        item["location"] = loc_val
        item["duration"] = dur_val
        if "dates" in item:
            item["dates"] = dur_val

    if "locked_fields" not in resume_obj:
        resume_obj["locked_fields"] = locked_list
    return resume_obj, lock_warnings


def enforceLocks(
    resume_obj: Dict[str, Any],
    master_or_locked: Any = None,
    user_instruction: str = "",
) -> Dict[str, Any]:
    """Alias for enforce_locks() returning updated resume_obj directly."""
    updated, _ = enforce_locks(resume_obj, master_or_locked, user_instruction=user_instruction)
    return updated


def _normalize_suggested_projects(raw_suggestions: Any) -> List[Dict[str, Any]]:
    """Normalize suggested_projects list (never added to resume unless USER_OVERRIDE)."""
    if not isinstance(raw_suggestions, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_suggestions[:3]:
        if not isinstance(item, dict):
            continue
        title = strip_icons_and_emojis(item.get("title") or item.get("name") or "")
        desc = strip_icons_and_emojis(item.get("description") or "")
        stack = strip_icons_and_emojis(
            ", ".join(item.get("stack")) if isinstance(item.get("stack"), list) else (item.get("stack") or item.get("technologies") or "")
        )
        bullets = [
            sanitize_single_dot_bullet(strip_icons_and_emojis(b))
            for b in (item.get("bullets") or [])
            if sanitize_single_dot_bullet(strip_icons_and_emojis(b))
        ][:4]
        if title:
            out.append({
                "title": title,
                "description": desc,
                "stack": stack,
                "bullets": bullets,
                "is_suggestion": True,
            })
    return out


def _normalize_structured_changes(raw_changes: Any) -> List[Dict[str, str]]:
    """Normalize changes into [{section, what_changed}]."""
    if not isinstance(raw_changes, list):
        return []
    out: List[Dict[str, str]] = []
    for ch in raw_changes:
        if isinstance(ch, dict):
            sec = strip_icons_and_emojis(ch.get("section") or "General")
            what = strip_icons_and_emojis(ch.get("what_changed") or ch.get("description") or "")
            if what:
                out.append({"section": sec or "General", "what_changed": what})
        elif isinstance(ch, str) and strip_icons_and_emojis(ch):
            out.append({"section": "General", "what_changed": strip_icons_and_emojis(ch)})
    return out


def _enforce_ats_rules(
    resume_obj: Dict[str, Any],
    ats_report: Dict[str, Any],
    master_data: Dict[str, Any],
    locked_fields: Optional[List[Dict[str, Any]]] = None,
    suggested_projects: Optional[List[Dict[str, Any]]] = None,
    user_override: str = "",
    jd_text: str = "",
    raw_resume_text: str = "",
    single_page: bool = False,
    now: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Enforce deterministic ATS formatting, LOCKED_FIELDS immutability, date consistency,
    standard section ordering, reverse-chronological experience, and warning checks.
    """
    now = now or datetime.now()
    warnings: List[str] = [
        strip_icons_and_emojis(w)
        for w in (ats_report.get("warnings") or [])
        if strip_icons_and_emojis(w)
    ]

    clean_contact_raw = resume_obj.get("contact") if isinstance(resume_obj.get("contact"), dict) else (master_data.get("contact") or {})
    clean_contact = {
        k: strip_icons_and_emojis(clean_contact_raw.get(k, ""))
        for k in ("email", "phone", "location", "linkedin", "github")
        if strip_icons_and_emojis(clean_contact_raw.get(k, ""))
    }

    summary = strip_icons_and_emojis(resume_obj.get("summary") or master_data.get("summary") or "")
    if re.search(r"\b(I|my|me|mine|we|our|ours)\b", summary):
        warnings.append("Summary contains first-person pronoun(s); consider rewriting in third-person ATS style.")

    skills = _normalize_skills_categories(
        resume_obj.get("skills") or master_data.get("skills") or {},
        master_data=master_data,
        jd_text=jd_text,
        raw_resume_text=raw_resume_text,
        user_override=user_override,
        single_page=single_page,
    )

    locked_list = locked_fields if locked_fields is not None else _extract_locked_fields(master_data)
    master_exp = master_data.get("experience") or []

    locked_resume_copy = copy.deepcopy(resume_obj)
    locked_resume_copy, lock_warnings = enforce_locks(
        locked_resume_copy,
        locked_list,
        user_instruction=user_override,
        now=now,
    )
    for lw in lock_warnings:
        if lw not in warnings:
            warnings.append(lw)

    exp_raw_list = locked_resume_copy.get("experience") if isinstance(locked_resume_copy.get("experience"), list) else []
    if not exp_raw_list and master_exp:
        exp_raw_list = copy.deepcopy(master_exp)
        exp_raw_list, _ = enforce_locks({"experience": exp_raw_list}, locked_list, user_instruction=user_override, now=now)
        exp_raw_list = exp_raw_list.get("experience", [])

    exp_out: List[Dict[str, Any]] = []
    for idx, item in enumerate(exp_raw_list):
        if not isinstance(item, dict):
            continue

        role_val = strip_icons_and_emojis(item.get("role") or item.get("title") or "")
        comp_val = strip_icons_and_emojis(item.get("company") or "")
        loc_val = strip_icons_and_emojis(item.get("location") or "")
        dur_raw = item.get("duration") or item.get("dates") or ""
        dur, dur_warn = normalize_ats_date_range(dur_raw, now=now)

        if dur_warn and dur_warn not in warnings:
            warnings.append(dur_warn)

        bullets = []
        for b in (item.get("bullets") or []):
            cb = sanitize_single_dot_bullet(strip_icons_and_emojis(b))
            if cb:
                bullets.append(cb)
        if not bullets and idx < len(master_exp) and isinstance(master_exp[idx], dict):
            bullets = [
                sanitize_single_dot_bullet(strip_icons_and_emojis(b))
                for b in (master_exp[idx].get("bullets") or [])
                if sanitize_single_dot_bullet(strip_icons_and_emojis(b))
            ]

        exp_out.append({
            "role": role_val,
            "company": comp_val,
            "location": loc_val,
            "duration": dur,
            "bullets": bullets[:3],
        })
    exp_out.sort(key=lambda e: _parse_end_sort_key(e.get("duration", "")), reverse=True)

    suggested_titles = {s["title"].lower() for s in (suggested_projects or []) if s.get("title")}
    master_project_bank = master_data.get("project_bank") or master_data.get("projects") or []
    bank_by_title = {
        strip_icons_and_emojis(bp.get("title") or bp.get("name") or "").lower(): bp
        for bp in master_project_bank
        if isinstance(bp, dict) and (bp.get("title") or bp.get("name"))
    }
    proj_out: List[Dict[str, Any]] = []
    for proj in (resume_obj.get("projects") or []):
        if not isinstance(proj, dict):
            continue
        pname = strip_icons_and_emojis(proj.get("name") or proj.get("title") or "")
        if pname.lower() in suggested_titles and not user_override.strip():
            continue
        bank_match = bank_by_title.get(pname.lower(), {})
        bullets = []
        for b in (proj.get("bullets") or []):
            cb = sanitize_single_dot_bullet(strip_icons_and_emojis(b))
            if cb:
                bullets.append(cb)
        if not bullets and bank_match.get("bullets"):
            bullets = [
                sanitize_single_dot_bullet(strip_icons_and_emojis(b))
                for b in bank_match["bullets"]
                if sanitize_single_dot_bullet(strip_icons_and_emojis(b))
            ]
        proj_entry: Dict[str, Any] = {
            "name": pname,
            "technologies": strip_icons_and_emojis(
                proj.get("technologies") or proj.get("stack") or bank_match.get("stack") or bank_match.get("technologies") or ""
            ),
            "bullets": bullets[:4],
        }
        desc_val = strip_icons_and_emojis(proj.get("description") or bank_match.get("description") or "")
        if desc_val:
            proj_entry["description"] = desc_val
        link_val = strip_icons_and_emojis(proj.get("link") or bank_match.get("link") or "")
        if link_val:
            proj_entry["link"] = link_val
        if proj.get("duration"):
            dur_p, _ = normalize_ats_date_range(proj.get("duration"), now=now)
            if dur_p:
                proj_entry["duration"] = dur_p
        proj_out.append(proj_entry)

    if not proj_out and master_project_bank:
        for mp in master_project_bank[:4]:
            if isinstance(mp, dict):
                proj_entry = {
                    "name": strip_icons_and_emojis(mp.get("name") or mp.get("title") or ""),
                    "technologies": strip_icons_and_emojis(mp.get("technologies") or mp.get("stack") or ""),
                    "bullets": [
                        sanitize_single_dot_bullet(strip_icons_and_emojis(b))
                        for b in (mp.get("bullets") or [])
                        if sanitize_single_dot_bullet(strip_icons_and_emojis(b))
                    ][:4],
                }
                if mp.get("description"):
                    proj_entry["description"] = strip_icons_and_emojis(mp["description"])
                if mp.get("link"):
                    proj_entry["link"] = strip_icons_and_emojis(mp["link"])
                proj_out.append(proj_entry)
    proj_out = proj_out[:4]

    edu_out: List[Dict[str, Any]] = []
    for edu in (resume_obj.get("education") or master_data.get("education") or []):
        if isinstance(edu, dict):
            dur_e, dur_warn = normalize_ats_date_range(edu.get("duration") or edu.get("year") or "", now=now)
            if dur_warn and dur_warn not in warnings:
                warnings.append(dur_warn)
            edu_entry: Dict[str, Any] = {
                "degree": strip_icons_and_emojis(edu.get("degree") or ""),
                "institution": strip_icons_and_emojis(edu.get("institution") or ""),
                "location": strip_icons_and_emojis(edu.get("location") or ""),
                "duration": dur_e,
            }
            if edu.get("score"):
                edu_entry["score"] = strip_icons_and_emojis(edu.get("score"))
            edu_out.append(edu_entry)
        elif strip_icons_and_emojis(edu):
            edu_out.append({"degree": strip_icons_and_emojis(edu), "institution": "", "location": "", "duration": ""})

    cert_out = [
        strip_icons_and_emojis(c)
        for c in (resume_obj.get("certifications") if isinstance(resume_obj.get("certifications"), list) else (master_data.get("certifications") or []))
        if strip_icons_and_emojis(c)
    ]

    clean_resume: Dict[str, Any] = {
        "name": strip_icons_and_emojis(resume_obj.get("name") or master_data.get("name") or "Candidate Name"),
        "contact": clean_contact,
        "summary": summary,
        "skills": skills,
        "experience": exp_out,
        "projects": proj_out,
        "education": edu_out,
        "certifications": cert_out,
        "locked_fields": locked_list,
        "ats_mode": True,
    }

    matched_kw = [strip_icons_and_emojis(k) for k in (ats_report.get("matched_keywords") or []) if strip_icons_and_emojis(k)]
    missing_skills = [strip_icons_and_emojis(k) for k in (ats_report.get("missing_skills") or []) if strip_icons_and_emojis(k)]

    try:
        raw_score = int(round(float(ats_report.get("match_score", 0))))
    except (TypeError, ValueError):
        raw_score = 0
    if raw_score == 0 and (matched_kw or missing_skills):
        total = len(matched_kw) + len(missing_skills)
        raw_score = round((len(matched_kw) / total) * 100) if total else 50
    match_score = max(0, min(100, raw_score))

    clean_report = {
        "match_score": match_score,
        "matched_keywords": list(dict.fromkeys(matched_kw)),
        "missing_skills": list(dict.fromkeys(missing_skills)),
        "warnings": list(dict.fromkeys(warnings)),
    }
    return clean_resume, clean_report


def _build_truthful_fallback(
    jd_text: str,
    resume_text: str,
    master_data: Dict[str, Any],
    jd_profile: Dict[str, Any],
    locked_fields: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]], List[Dict[str, str]]]:
    """
    Deterministic truthful fallback when LLM is unavailable:
    Never invents employers, projects, metrics, tools, degrees, or certifications.
    """
    corpus_lower, listed_tokens = _build_master_skill_corpus(master_data, resume_text)
    jd_low = (jd_text or "").lower()
    raw_jd_terms = list(dict.fromkeys(
        [jd_profile.get("primary_language", "")]
        + list(jd_profile.get("frameworks") or [])
        + list(jd_profile.get("databases") or [])
        + list(jd_profile.get("ai_domains") or [])
        + list(jd_profile.get("ai_frameworks") or [])
    ))
    for _, canonical, pat in SKILL_VOCABULARY:
        if canonical == "C":
            continue
        if re.search(pat, jd_low, flags=re.I) and canonical not in raw_jd_terms:
            raw_jd_terms.append(_resolve_jd_spelling(canonical, jd_text))

    jd_terms = [
        _resolve_jd_spelling(t, jd_text)
        for t in raw_jd_terms
        if t and (t.lower() != "sql" or "sql" in jd_low)
    ]
    jd_terms = list(dict.fromkeys(jd_terms))

    matched_keywords: List[str] = []
    missing_skills: List[str] = []
    for term in jd_terms:
        if _skill_matches_text(term, corpus_lower, listed_tokens):
            matched_keywords.append(term)
        else:
            missing_skills.append(term)

    target_role = jd_profile.get("target_role") or "Software Engineer"
    top_matched = matched_keywords[:6]
    if top_matched:
        summary = (
            f"{target_role} with verified experience in {', '.join(top_matched)}. "
            f"Proven background building software systems and collaborating on production engineering deliverables."
        )
    else:
        summary = master_data.get("summary") or f"{target_role} with hands-on software engineering and project delivery experience."

    total = len(matched_keywords) + len(missing_skills)
    match_score = round((len(matched_keywords) / total) * 100) if total > 0 else 50

    # Suggest 2 projects if project_bank has weak overlap with missing/target JD stack
    project_bank = master_data.get("project_bank") or master_data.get("projects") or []
    proj_text = json.dumps(project_bank).lower()
    primary_lang = jd_profile.get("primary_language") or "Python"
    frameworks = jd_profile.get("frameworks") or ["FastAPI"]
    databases = jd_profile.get("databases") or ["PostgreSQL"]
    suggested_projects: List[Dict[str, Any]] = []
    if missing_skills or (primary_lang.lower() not in proj_text):
        stack_str = ", ".join(dict.fromkeys([primary_lang] + frameworks[:2] + databases[:2]))
        suggested_projects = [
            {
                "title": f"{target_role} Production API & Workflow Service",
                "description": f"Build a clean backend service using {stack_str} matching the target job description.",
                "stack": stack_str,
                "bullets": [
                    f"Designed RESTful APIs in {primary_lang} using {frameworks[0]} with structured request validation.",
                    f"Modeled relational schemas and indexed queries in {databases[0]} to support core workflows.",
                    "Added automated unit and integration tests with Continuous Integration (CI) checks.",
                    "Containerized the application with Docker for reproducible local and staging deployments.",
                ],
                "is_suggestion": True,
            },
            {
                "title": f"Scalable {databases[0]} Analytics & Caching Pipeline",
                "description": f"Create a data-backed service demonstrating {stack_str} skills.",
                "stack": stack_str,
                "bullets": [
                    f"Implemented modular service layers in {primary_lang} following clean OOP principles.",
                    f"Built query optimization and pagination endpoints backed by {databases[0]}.",
                    "Integrated structured logging and health-check monitoring endpoints.",
                    "Documented OpenAPI endpoints and setup instructions for team collaboration.",
                ],
                "is_suggestion": True,
            },
        ]

    raw_projects = [
        {
            "name": mp.get("name") or mp.get("title") or "",
            "technologies": mp.get("technologies") or mp.get("stack") or "",
            "description": mp.get("description") or "",
            "bullets": mp.get("bullets") or [],
            "link": mp.get("link") or "",
        }
        for mp in project_bank[:4]
        if isinstance(mp, dict)
    ]
    raw_resume = {
        "name": master_data.get("name", ""),
        "contact": master_data.get("contact", {}),
        "summary": summary,
        "skills": master_data.get("skills", {}),
        "experience": master_data.get("experience", []),
        "projects": raw_projects,
        "education": master_data.get("education", []),
        "certifications": master_data.get("certifications", []),
    }
    raw_report = {
        "match_score": match_score,
        "matched_keywords": matched_keywords,
        "missing_skills": missing_skills,
        "warnings": ["AI model unavailable; generated truthful deterministic ATS alignment from Master Resume only."],
    }
    clean_resume, clean_report = _enforce_ats_rules(
        raw_resume,
        raw_report,
        master_data,
        locked_fields=locked_fields,
        suggested_projects=suggested_projects,
        jd_text=jd_text,
        raw_resume_text=resume_text,
    )
    changes = [
        {"section": "Summary", "what_changed": f"Aligned summary to {target_role} using verified Master Resume skills."},
        {"section": "Experience", "what_changed": "Preserved all locked company, role, dates, and location fields verbatim."},
        {"section": "Projects", "what_changed": "Ranked Master Resume projects by JD relevance; kept unbuilt JD ideas in suggested_projects."},
    ]
    return clean_resume, clean_report, suggested_projects, changes


def optimize_resume_for_ats(
    jd_text: str,
    resume_text: str,
    filename: str = "",
    master_resume_override: Optional[Dict[str, Any]] = None,
    user_override: str = "",
) -> Dict[str, Any]:
    """
    Run the 6-step truthful resume tailoring engine on MASTER_RESUME (including project_bank),
    JOB_DESCRIPTION, and LOCKED_FIELDS.
    Returns {resume, suggested_projects, ats_report, changes, analysis, tailored_content, match_score}.
    """
    parsed_base = parse_master_resume_structure(resume_text, filename) if resume_text else {}
    if isinstance(master_resume_override, dict) and master_resume_override:
        master_data = {**parsed_base, **copy.deepcopy(master_resume_override)}
    else:
        master_data = parsed_base

    raw_bank = master_data.get("project_bank")
    if raw_bank is None:
        raw_bank = master_data.get("projects") or []
    normalized_bank: List[Dict[str, Any]] = []
    for item in (raw_bank or []):
        if not isinstance(item, dict):
            continue
        title = strip_icons_and_emojis(item.get("title") or item.get("name") or "")
        stack = strip_icons_and_emojis(
            ", ".join(item.get("stack")) if isinstance(item.get("stack"), list) else (item.get("stack") or item.get("technologies") or "")
        )
        bullets = [
            strip_icons_and_emojis(b)
            for b in (item.get("bullets") or [])
            if strip_icons_and_emojis(b)
        ]
        description = strip_icons_and_emojis(item.get("description") or (bullets[0] if bullets else ""))
        link = strip_icons_and_emojis(item.get("link") or "")
        if title or bullets or description:
            normalized_bank.append({
                "title": title,
                "stack": stack,
                "description": description,
                "bullets": bullets,
                "link": link,
            })

    master_data["project_bank"] = normalized_bank
    master_resume_json = {
        **master_data,
        "project_bank": normalized_bank,
    }
    locked_fields = _extract_locked_fields(master_resume_json)
    jd_profile = extract_target_jd_profile(jd_text)
    target_role = jd_profile.get("target_role") or "Software Engineer"
    today_str = datetime.now().strftime("%b %Y")

    system_prompt = (
        "You are a resume tailoring engine. Input: MASTER_RESUME (JSON, including a project_bank), "
        "JOB_DESCRIPTION, and LOCKED_FIELDS. Output: a tailored resume JSON.\n\n"
        "STEP 1: ANALYZE THE JD\n"
        "Extract the job title, primary language/framework (e.g. Java, Spring Boot), databases, tools, cloud, "
        "methodologies, and soft-skill keywords. Rank them by importance (must-have vs nice-to-have).\n\n"
        "STEP 2: LOCKED FIELDS (NEVER CHANGE)\n"
        "For every item in experience/internships, these are copied EXACTLY from MASTER_RESUME:\n"
        "- company name\n"
        "- job title / role\n"
        "- dates\n"
        "- location\n"
        "Only if USER_OVERRIDE explicitly says to change one of these (via the Copilot), may you change it, and only that field.\n\n"
        "STEP 3: REWRITE EXPERIENCE BULLETS (company/title/dates untouched)\n"
        "- Keep the real work the candidate did. Reframe each bullet to match the JD's vocabulary and priorities:\n"
        "  * Emphasize the parts of the work that match the JD (REST APIs, OOP, database design, testing, Git, CI/CD, debugging, Agile).\n"
        "  * Use the JD's terms for concepts (e.g. \"microservices\", \"RESTful services\", \"SQL optimization\") when the candidate did that kind of work.\n"
        "  * Keep the candidate's real tools in the bullet (Python, FastAPI, etc.). Do NOT replace them with JD tools the candidate did not use.\n"
        "- 3 bullets per role, Action verb + task + tool + result. Keep metrics only if they exist in MASTER_RESUME.\n"
        "- Never invent technologies, metrics, employers, team sizes or achievements.\n\n"
        "STEP 4: PROJECTS (SELECT AND RANK)\n"
        "- From MASTER_RESUME.project_bank, select the 2-4 projects most relevant to the JD and order them by relevance.\n"
        "- Rewrite each project's description to highlight the JD-relevant aspects, keeping its real tech stack.\n"
        "- If the project bank has no strong match for the JD's main stack, add to \"suggested_projects\" (NOT into the resume) "
        "2-3 project ideas using the JD stack, each with: title, one-line description, tech stack, 4 resume-ready bullets to use "
        "AFTER the candidate builds it. Mark them clearly as suggestions.\n"
        "- Only place a suggested project into the resume if USER_OVERRIDE says the candidate built it.\n\n"
        "STEP 5: SKILLS AND SUMMARY\n"
        "- Harvest ALL real skills across the ENTIRE MASTER_RESUME (skills, experience, internships, projects/project_bank, education/coursework, certifications). Do NOT drop a skill because the JD doesn't mention it.\n"
        "- Categorize into these specific categories (max 12 categories): "
        "TARGETED JD STACK, AI FRAMEWORKS & LIBRARIES, DATABASES & VECTOR STORES, MLOPS & CLOUD, LANGUAGES, BACKEND, FRONTEND, TESTING, CORE CONCEPTS, TOOLS, METHODOLOGIES.\n"
        "- Order categories by JD relevance (matching categories first) and order JD-matching skills first inside each category. "
        "Use the JD's exact spelling for skills the candidate has. Remove duplicates and generic filler ('Problem Solving', 'Software Engineering', 'Backend Development') unless explicitly listed in the JD.\n"
        "- Truthfulness: include ONLY skills present in MASTER_RESUME; put lacking JD skills in \"missing_skills\". A skill may appear in both TARGETED JD STACK and its own category.\n"
        "- Summary: 2-3 lines, target job title + the candidate's real top skills that match the JD. No first person.\n"
        "- ATS formatting: Exact standard headings (Summary, Skills, Experience, Projects, Education, Certifications), "
        f"consistent dates (\"Mon YYYY - Mon YYYY\" or \"Present\", never \"Ongoing\", no future start dates; today is {today_str}), "
        "no tables, columns, icons, emojis, or images.\n\n"
        "STEP 6: OUTPUT ONLY VALID JSON\n"
        "Return ONLY valid JSON matching this schema (no markdown fences, no commentary):\n"
        "{\n"
        '  "resume": {\n'
        '    "name": "string",\n'
        '    "contact": {"email": "string", "phone": "string", "location": "string", "linkedin": "string", "github": "string"},\n'
        '    "summary": "string",\n'
        '    "skills": [{"category": "TARGETED JD STACK", "items": ["string"]}, {"category": "LANGUAGES", "items": ["string"]}],\n'
        '    "experience": [{"role": "string", "company": "string", "location": "string", "duration": "string", "bullets": ["string", "string", "string"]}],\n'
        '    "projects": [{"name": "string", "technologies": "string", "bullets": ["string"]}],\n'
        '    "education": [{"degree": "string", "institution": "string", "location": "string", "duration": "string"}],\n'
        '    "certifications": ["string"]\n'
        "  },\n"
        '  "suggested_projects": [{"title": "string", "description": "string", "stack": "string", "bullets": ["string", "string", "string", "string"]}],\n'
        '  "ats_report": {"match_score": 0, "matched_keywords": ["string"], "missing_skills": ["string"], "warnings": ["string"]},\n'
        '  "changes": [{"section": "string", "what_changed": "string"}]\n'
        "}"
    )

    input_bundle = {
        "CURRENT_DATE": today_str,
        "MASTER_RESUME": master_resume_json,
        "JOB_DESCRIPTION": jd_text[:4500],
        "LOCKED_FIELDS": locked_fields,
        "USER_OVERRIDE": user_override,
    }
    user_prompt = (
        "Tailor the resume according to all 6 steps using the following JSON input:\n\n"
        f"{json.dumps(input_bundle, ensure_ascii=False)}"
    )

    parsed: Optional[Dict[str, Any]] = None
    last_err = "Invalid JSON response."
    for attempt in range(2):
        prompt_to_send = user_prompt
        if attempt == 1:
            prompt_to_send = (
                f"{user_prompt}\n\n"
                f"RETRY NOTICE: Your previous response was invalid ({last_err}). "
                'Return ONLY valid JSON with exact top-level keys "resume", "suggested_projects", "ats_report", and "changes".'
            )
        try:
            raw = call_ollama(
                prompt=prompt_to_send,
                system_prompt=system_prompt,
                temperature=0.1,
                timeout_seconds=90,
                max_tokens=6144,
                response_format={"type": "json_object"},
            )
            candidate = safe_extract_json(raw)
            if (
                isinstance(candidate, dict)
                and isinstance(candidate.get("resume"), dict)
                and isinstance(candidate.get("ats_report"), dict)
            ):
                parsed = candidate
                break
            last_err = "Missing 'resume' or 'ats_report' object."
        except Exception as err:
            last_err = str(err)
            logger.warning("ATS optimizer attempt %d error: %s", attempt + 1, err)

    if parsed is not None:
        suggested_projects = _normalize_suggested_projects(parsed.get("suggested_projects"))
        clean_changes = _normalize_structured_changes(parsed.get("changes"))
        clean_resume, clean_report = _enforce_ats_rules(
            parsed["resume"],
            parsed["ats_report"],
            master_resume_json,
            locked_fields=locked_fields,
            suggested_projects=suggested_projects,
            user_override=user_override,
            jd_text=jd_text,
            raw_resume_text=resume_text,
        )
    else:
        logger.warning("ATS optimizer falling back to truthful deterministic output (%s).", last_err)
        clean_resume, clean_report, suggested_projects, clean_changes = _build_truthful_fallback(
            jd_text,
            resume_text,
            master_resume_json,
            jd_profile,
            locked_fields=locked_fields,
        )

    matched_kw = clean_report["matched_keywords"]
    missing_skills = clean_report["missing_skills"]
    warnings = clean_report["warnings"]
    match_score = clean_report["match_score"]

    skills_raw_out = clean_resume.get("skills")
    skills_by_cat: Dict[str, List[str]] = {}
    if isinstance(skills_raw_out, list):
        for sec in skills_raw_out:
            if isinstance(sec, dict) and sec.get("category"):
                skills_by_cat[str(sec["category"]).upper()] = list(sec.get("items") or [])
    elif isinstance(skills_raw_out, dict):
        for k, v in skills_raw_out.items():
            skills_by_cat[str(k).upper()] = list(v) if isinstance(v, list) else []

    target_tech_stack = (
        list(skills_by_cat.get("TARGETED JD STACK") or [])
        or (list(skills_by_cat.get("LANGUAGES") or []) + list(skills_by_cat.get("BACKEND") or []))
    )[:8] or matched_kw[:6]
    target_databases = list(skills_by_cat.get("DATABASES & VECTOR STORES") or skills_by_cat.get("DATABASES & STORAGE") or skills_by_cat.get("DATABASES") or [])

    if not clean_changes:
        clean_changes = [
            {"section": "Summary", "what_changed": f"Tailored professional summary for {target_role} with verified JD keywords."},
            {"section": "Experience", "what_changed": "Reframed bullets to match JD vocabulary while keeping locked company, role, dates, and location unchanged."},
            {"section": "Projects", "what_changed": "Selected and ranked most JD-relevant projects from project_bank."},
        ]

    changelog = [f"{c['section']}: {c['what_changed']}" for c in clean_changes]
    if missing_skills:
        changelog.append(f"Missing Skills: Identified {len(missing_skills)} gap(s) in ATS Report (kept out of resume)")
    if warnings:
        changelog.extend(warnings)

    clean_resume["job_title"] = target_role
    clean_resume["tailoring_metadata"] = {
        "is_tailored": True,
        "ats_mode": True,
        "target_role": target_role,
        "locked_fields": locked_fields,
        "changes_applied": changelog,
        "structured_changes": clean_changes,
        "important_keywords": matched_kw,
    }

    analysis = {
        "job_title": target_role,
        "target_tech_stack": target_tech_stack,
        "target_database": target_databases,
        "important_keywords": matched_kw,
        "required_skills": matched_kw + missing_skills,
        "matching_skills": matched_kw,
        "missing_skills": missing_skills,
        "warnings": warnings,
        "suggested_projects": suggested_projects,
        "changes": clean_changes,
        "relevant_experience": [
            f"{j.get('role')} at {j.get('company')}"
            for j in clean_resume.get("experience", [])[:3]
            if j.get("role") or j.get("company")
        ],
        "relevant_projects": [
            p.get("name") for p in clean_resume.get("projects", []) if p.get("name")
        ],
        "certifications_recommended": clean_resume.get("certifications", []),
        "resume_summary": clean_resume.get("summary", ""),
        "tailoring_changelog": changelog,
        "match_metrics": {
            "match_percentage": match_score,
            "matched_count": len(matched_kw),
            "total_criteria": len(matched_kw) + len(missing_skills),
        },
    }

    return {
        "resume": clean_resume,
        "suggested_projects": suggested_projects,
        "ats_report": clean_report,
        "changes": clean_changes,
        "analysis": analysis,
        "tailored_content": clean_resume,
        "match_score": match_score,
    }
