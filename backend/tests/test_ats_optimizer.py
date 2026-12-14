"""
Tests for the 4-Step ATS Resume Optimization Engine (backend/services/ats_optimizer.py),
POST /api/analyze integration, and ATS-clean DOCX/PDF exports.
"""

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import docx
import pymupdf as fitz
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from main import app
from services.ats_optimizer import normalize_ats_date_range, optimize_resume_for_ats
from services.resume_generator import (
    build_resume_html_and_css,
    render_docx_bytes_from_resume_data,
    render_pdf_bytes_from_resume_data,
)

client = TestClient(app)

SAMPLE_MASTER_RESUME = """
OM PANSARE
om.pansare10@gmail.com | +91 9284975854 | Pune, Maharashtra | linkedin.com/in/ompansare | github.com/OmPansare10

SUMMARY
Software Engineer with hands-on experience in Python, FastAPI, React, and PostgreSQL.

SKILLS
Languages: Python, JavaScript, SQL
Frameworks: FastAPI, React.js
Databases: PostgreSQL, MySQL
Developer Tools: Git, Docker

EXPERIENCE
Software Engineer Intern | Automaton AI Infosystem | Pune | April 2025 - Ongoing
- Built REST APIs using FastAPI and PostgreSQL for internal workflow tools.
- Containerized backend services using Docker and automated tests.

PROJECTS
TaskFlow AI | React.js, FastAPI, PostgreSQL
- Implemented task management RESTful APIs and database queries.

EDUCATION
Bachelor of Engineering in ENTC | Smt. Kashibai Navale College of Engineering | Pune | 2023 - 2026

CERTIFICATIONS
AWS Cloud Practitioner
"""

SAMPLE_JD = """
Backend Software Engineer
Requirements:
- Strong proficiency in Python, FastAPI, REST APIs, PostgreSQL, Docker
- Nice to have: Kubernetes, GraphQL
"""


class TestAtsOptimizer(unittest.TestCase):
    def test_date_normalization_ongoing_to_present_and_future_warning(self):
        norm, warn = normalize_ats_date_range("April 2025 - Ongoing", now=datetime(2026, 12, 14))
        self.assertEqual(norm, "Apr 2025 - Present")
        self.assertIsNone(warn)

        norm_future, warn_future = normalize_ats_date_range("January 2028 - Present", now=datetime(2026, 12, 14))
        self.assertEqual(norm_future, "Jan 2028 - Present")
        self.assertIsNotNone(warn_future)
        self.assertIn("future start date", warn_future.lower())

    def test_analyze_endpoint_returns_ats_resume_and_report(self):
        llm_output = {
            "resume": {
                "name": "OM PANSARE",
                "contact": {
                    "email": "om.pansare10@gmail.com",
                    "phone": "+91 9284975854",
                    "location": "Pune, Maharashtra",
                    "linkedin": "linkedin.com/in/ompansare",
                    "github": "github.com/OmPansare10",
                },
                "summary": "Backend Software Engineer experienced with Python, FastAPI, REST APIs, PostgreSQL, and Docker.",
                "skills": {
                    "Languages": ["Python", "SQL", "JavaScript"],
                    "Frameworks": ["FastAPI", "React.js"],
                    "Databases": ["PostgreSQL", "MySQL"],
                    "Tools/Cloud": ["Docker", "Git"],
                    "Targeted JD Stack": ["ShouldBeRemoved"],
                },
                "experience": [
                    {
                        "role": "Software Engineer Intern",
                        "company": "Automaton AI Infosystem",
                        "location": "Pune",
                        "duration": "April 2025 - Ongoing",
                        "bullets": [
                            "Develop REST APIs using FastAPI and PostgreSQL for internal workflow tools.",
                            "Containerize backend services using Docker for reliable deployments.",
                        ],
                    }
                ],
                "projects": [
                    {
                        "name": "TaskFlow AI",
                        "technologies": "React.js, FastAPI, PostgreSQL",
                        "bullets": ["Implemented task management REST APIs and PostgreSQL queries."],
                    }
                ],
                "education": [
                    {
                        "degree": "Bachelor of Engineering in ENTC",
                        "institution": "Smt. Kashibai Navale College of Engineering",
                        "location": "Pune",
                        "duration": "2023 - 2026",
                    }
                ],
                "certifications": ["AWS Cloud Practitioner"],
            },
            "ats_report": {
                "match_score": 82,
                "matched_keywords": ["Python", "FastAPI", "REST APIs", "PostgreSQL", "Docker"],
                "missing_skills": ["Kubernetes", "GraphQL"],
                "warnings": [],
            },
        }

        with patch("services.ats_optimizer.call_ollama", return_value=json.dumps(llm_output)):
            res = client.post(
                "/api/analyze",
                json={
                    "jd_text": SAMPLE_JD,
                    "resume_text": SAMPLE_MASTER_RESUME,
                    "resume_filename": "master.pdf",
                },
            )

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("resume", data)
        self.assertIn("ats_report", data)
        self.assertEqual(data["ats_report"]["match_score"], 82)
        self.assertIn("Kubernetes", data["ats_report"]["missing_skills"])

        resume = data["resume"]
        self.assertTrue(resume.get("ats_mode"))
        self.assertEqual(resume["experience"][0]["duration"], "Apr 2025 - Present")
        self.assertIsInstance(resume["skills"], list)
        cat_map = {sec["category"]: sec["items"] for sec in resume["skills"]}
        all_skill_items = [item for sec in resume["skills"] for item in sec["items"]]
        self.assertNotIn("ShouldBeRemoved", all_skill_items)
        self.assertIn("LANGUAGES", cat_map)
        self.assertIn("Python", cat_map["LANGUAGES"])
        self.assertTrue(all(len(sec["items"]) >= 2 for sec in resume["skills"]))
        self.assertLessEqual(len(resume["skills"]), 12)

    def test_truthful_fallback_never_invents_missing_skills(self):
        with patch("services.ats_optimizer.call_ollama", return_value="invalid json"):
            out = optimize_resume_for_ats(SAMPLE_JD, SAMPLE_MASTER_RESUME, "master.pdf")

        resume = out["resume"]
        report = out["ats_report"]
        skills_text = json.dumps(resume["skills"]).lower()
        self.assertNotIn("kubernetes", skills_text)
        self.assertNotIn("graphql", skills_text)
        self.assertTrue(len(report["warnings"]) >= 1)

    def test_ats_mode_exports_standard_headings_without_tables_or_images(self):
        ats_resume = {
            "name": "OM PANSARE",
            "job_title": "Backend Software Engineer",
            "ats_mode": True,
            "photo": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
            "contact": {
                "email": "om.pansare10@gmail.com",
                "phone": "+91 9284975854",
                "location": "Pune, India",
                "linkedin": "https://www.linkedin.com/in/ompansare",
                "github": "https://github.com/OmPansare10",
            },
            "summary": "Backend Software Engineer skilled in Python, FastAPI, PostgreSQL, and Docker.",
            "skills": {"Languages": ["Python", "SQL"], "Frameworks": ["FastAPI"], "Databases": ["PostgreSQL"], "Tools/Cloud": ["Docker"]},
            "experience": [
                {
                    "role": "Software Engineer Intern",
                    "company": "Automaton AI Infosystem",
                    "location": "Pune",
                    "duration": "Apr 2025 - Present",
                    "bullets": ["Build REST APIs with FastAPI and PostgreSQL."],
                }
            ],
            "projects": [
                {
                    "name": "TaskFlow AI",
                    "technologies": "FastAPI, PostgreSQL",
                    "bullets": ["Implemented REST APIs with PostgreSQL storage."],
                }
            ],
            "education": [
                {"degree": "B.E. ENTC", "institution": "SKNCOE", "location": "Pune", "duration": "2023 - 2026"}
            ],
            "certifications": ["AWS Cloud Practitioner"],
        }

        html_body, css, _, _ = build_resume_html_and_css(ats_resume, single_page=False)
        self.assertNotIn("<table", html_body.lower())
        self.assertNotIn("<img", html_body.lower())
        self.assertNotIn("float: right", css.lower())
        self.assertIn("linkedin.com/in/ompansare", html_body)
        self.assertIn("github.com/OmPansare10", html_body)
        for heading in ("Summary", "Skills", "Experience", "Projects", "Education", "Certifications"):
            self.assertIn(f">{heading}<", html_body)

        # PDF: A4 for India, 1 page for <5 yrs exp, real text, metadata, zero images
        pdf_bytes = render_pdf_bytes_from_resume_data(ats_resume, single_page=False)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            self.assertEqual(len(doc), 1)
            self.assertAlmostEqual(doc[0].rect.width, 595.0, delta=2.0)
            self.assertAlmostEqual(doc[0].rect.height, 842.0, delta=2.0)
            self.assertEqual(len(doc[0].get_images()), 0)
            self.assertEqual(doc.metadata.get("title"), "OM PANSARE - Backend Software Engineer Resume")
            self.assertEqual(doc.metadata.get("author"), "OM PANSARE")
            pdf_text = "\n".join(page.get_text("text") for page in doc)
        for expected in ("Summary", "Skills", "Experience", "Projects", "Education", "Certifications", "linkedin.com/in/ompansare", "github.com/OmPansare10", "Apr 2025 - Present"):
            self.assertIn(expected, pdf_text)

        # DOCX: A4, 0.5-0.75 in margins, List Bullet style, inline role/date, metadata
        docx_bytes = render_docx_bytes_from_resume_data(ats_resume, single_page=False)
        import io
        doc_obj = docx.Document(io.BytesIO(docx_bytes))
        self.assertEqual(len(doc_obj.tables), 0)
        self.assertEqual(doc_obj.core_properties.title, "OM PANSARE - Backend Software Engineer Resume")
        sec = doc_obj.sections[0]
        self.assertAlmostEqual(sec.page_width.inches, 8.27, delta=0.05)
        self.assertGreaterEqual(sec.left_margin.inches, 0.5)
        self.assertLessEqual(sec.left_margin.inches, 0.75)
        bullet_paras = [p for p in doc_obj.paragraphs if p.style.name == "List Bullet"]
        self.assertGreaterEqual(len(bullet_paras), 2)
        exp_hdr = next(p for p in doc_obj.paragraphs if "Software Engineer Intern" in p.text)
        self.assertIn("Apr 2025 - Present", exp_hdr.text)
        self.assertNotIn("\t", exp_hdr.text)

    def test_us_letter_page_size_and_download_filename_and_opt_in_photo(self):
        us_resume = {
            "name": "Jane Doe",
            "job_title": "Senior Data Engineer",
            "ats_mode": True,
            "font_family": "Calibri",
            "photo": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
            "contact": {"email": "jane@example.com", "phone": "+1 415-555-0199", "location": "San Francisco, CA"},
            "summary": "Data Engineer experienced in Python and SQL.",
            "skills": {"Languages": ["Python", "SQL"]},
            "experience": [{"role": "Data Engineer", "company": "Acme", "location": "San Francisco, CA", "duration": "Jan 2023 - Present", "bullets": ["Built ETL pipelines."]}],
            "projects": [],
            "education": [{"degree": "B.S. CS", "institution": "UC Berkeley", "duration": "2018 - 2022"}],
            "certifications": [],
        }
        res_pdf = client.post("/api/download-pdf", json={"tailored_content": us_resume})
        self.assertEqual(res_pdf.status_code, 200)
        self.assertIn("Jane_Doe_Senior_Data_Engineer.pdf", res_pdf.headers.get("content-disposition", ""))
        with fitz.open(stream=res_pdf.content, filetype="pdf") as doc:
            self.assertAlmostEqual(doc[0].rect.width, 612.0, delta=2.0)
            self.assertAlmostEqual(doc[0].rect.height, 792.0, delta=2.0)
            self.assertEqual(len(doc[0].get_images()), 0)

        res_docx = client.post("/api/download-docx", json={"tailored_content": {**us_resume, "include_photo": True}})
        self.assertEqual(res_docx.status_code, 200)
        self.assertIn("Jane_Doe_Senior_Data_Engineer.docx", res_docx.headers.get("content-disposition", ""))

    def test_locked_fields_never_overwritten_and_suggested_projects_kept_out_of_resume(self):
        # Simulate an LLM that tries to mutate locked company/role/dates AND slip a suggested project into resume.projects
        rogue_llm_output = {
            "resume": {
                "name": "OM PANSARE",
                "contact": {"email": "om.pansare10@gmail.com", "phone": "+91 9284975854", "location": "Pune, Maharashtra"},
                "summary": "Java Backend Engineer experienced with Python, FastAPI, and PostgreSQL.",
                "skills": {
                    "Languages": ["Python", "SQL"],
                    "Frameworks": ["FastAPI"],
                    "Databases": ["PostgreSQL"],
                    "Learning": ["Java"],
                },
                "experience": [
                    {
                        "role": "Senior Java Architect",
                        "company": "Invented Corp",
                        "location": "Bangalore",
                        "duration": "Jan 2020 - Present",
                        "bullets": [
                            "Built REST APIs with FastAPI and PostgreSQL.",
                            "Containerized backend services with Docker.",
                            "Automated integration testing pipelines.",
                        ],
                    }
                ],
                "projects": [
                    {
                        "name": "TaskFlow AI",
                        "technologies": "React.js, FastAPI, PostgreSQL",
                        "bullets": ["Implemented RESTful APIs and database queries."],
                    },
                    {
                        "name": "Spring Boot Microservice Idea",
                        "technologies": "Java, Spring Boot",
                        "bullets": ["Built Spring Boot service."],
                    },
                ],
                "education": [
                    {"degree": "B.E. ENTC", "institution": "Smt. Kashibai Navale College of Engineering", "duration": "2023 - 2026"}
                ],
                "certifications": ["AWS Cloud Practitioner"],
            },
            "suggested_projects": [
                {
                    "title": "Spring Boot Microservice Idea",
                    "description": "Build a Spring Boot microservice.",
                    "stack": "Java, Spring Boot, PostgreSQL",
                    "bullets": ["Bullet 1.", "Bullet 2.", "Bullet 3.", "Bullet 4."],
                }
            ],
            "ats_report": {
                "match_score": 45,
                "matched_keywords": ["PostgreSQL"],
                "missing_skills": ["Java", "Spring Boot"],
                "warnings": [],
            },
            "changes": [
                {"section": "Experience", "what_changed": "Reframed bullets to highlight REST APIs and testing."}
            ],
        }

        with patch("services.ats_optimizer.call_ollama", return_value=json.dumps(rogue_llm_output)):
            res = client.post(
                "/api/analyze",
                json={
                    "jd_text": "Java Backend Developer requiring Java, Spring Boot, PostgreSQL, REST APIs",
                    "resume_text": SAMPLE_MASTER_RESUME,
                    "resume_filename": "master.pdf",
                },
            )

        self.assertEqual(res.status_code, 200)
        data = res.json()
        exp0 = data["resume"]["experience"][0]
        # Locked fields must match MASTER_RESUME, NOT rogue LLM values
        self.assertEqual(exp0["company"], "Automaton AI Infosystem")
        self.assertEqual(exp0["role"], "Software Engineer Intern")
        self.assertEqual(exp0["location"], "Pune")
        self.assertEqual(exp0["duration"], "Apr 2025 - Present")
        # Suggested project must NOT appear inside resume.projects, only in suggested_projects
        proj_names = [p["name"] for p in data["resume"]["projects"]]
        self.assertIn("TaskFlow AI", proj_names)
        self.assertNotIn("Spring Boot Microservice Idea", proj_names)
        self.assertEqual(data["suggested_projects"][0]["title"], "Spring Boot Microservice Idea")
        # Learning category must not appear unless USER_OVERRIDE confirmed it
        self.assertNotIn("Learning", data["resume"]["skills"])
        # Structured changes preserved
        self.assertEqual(data["changes"][0]["section"], "Experience")

    def test_project_bank_schema_parsing_and_master_resume_override(self):
        from services.resume_tailor import parse_master_resume_structure

        master_with_links = (
            "OM PANSARE\n"
            "om@example.com | +91 9284975854 | Pune\n\n"
            "SUMMARY\n"
            "Backend engineer.\n\n"
            "PROJECTS\n"
            "TaskFlow AI | React.js, FastAPI, PostgreSQL | https://github.com/OmPansare10/taskflow-ai\n"
            "• Engineered async backend task APIs using FastAPI and PostgreSQL.\n"
            "CloudPulse Monitor | Python, Docker\n"
            "Link: https://github.com/OmPansare10/cloudpulse\n"
            "• Built container health probes with structured logging.\n\n"
            "EDUCATION\n"
            "B.E. ENTC\n"
            "SKNCOE 2023 - 2026\n"
        )
        parsed = parse_master_resume_structure(master_with_links, "master.pdf")
        self.assertIn("project_bank", parsed)
        self.assertEqual(len(parsed["project_bank"]), 2)
        self.assertEqual(parsed["project_bank"][0]["title"], "TaskFlow AI")
        self.assertEqual(parsed["project_bank"][0]["stack"], "React.js, FastAPI, PostgreSQL")
        self.assertEqual(parsed["project_bank"][0]["link"], "https://github.com/OmPansare10/taskflow-ai")
        self.assertTrue(parsed["project_bank"][0]["description"])
        self.assertEqual(len(parsed["project_bank"][0]["bullets"]), 1)
        self.assertEqual(parsed["project_bank"][1]["link"], "https://github.com/OmPansare10/cloudpulse")

        # Verify /api/analyze accepts edited master_resume project_bank from UI
        edited_master = {
            **parsed,
            "project_bank": [
                {
                    "title": "Custom Edited Project",
                    "stack": "Python, FastAPI, Redis",
                    "description": "Custom edited project from Project Bank UI.",
                    "bullets": ["Implemented Redis worker queues for async jobs."],
                    "link": "https://github.com/OmPansare10/custom-edited",
                }
            ],
        }
        with patch("services.ats_optimizer.call_ollama", return_value="invalid json"):
            res = client.post(
                "/api/analyze",
                json={
                    "jd_text": "Backend Engineer requiring Python, FastAPI, Redis, Docker",
                    "resume_text": master_with_links,
                    "resume_filename": "master.pdf",
                    "master_resume": edited_master,
                },
            )
        self.assertEqual(res.status_code, 200)
        projs = res.json()["resume"]["projects"]
        self.assertEqual(projs[0]["name"], "Custom Edited Project")
        self.assertEqual(projs[0]["link"], "https://github.com/OmPansare10/custom-edited")

    def test_extract_pdf_text_falls_back_to_ocr_for_image_only_pdf(self):
        import io
        import tempfile
        import fitz
        from PIL import Image, ImageDraw
        from services.resume_parser import extract_pdf_text

        img = Image.new("RGB", (1200, 300), "white")
        draw = ImageDraw.Draw(img)
        draw.text((40, 40), "OM PANSARE", fill="black")
        draw.text((40, 90), "KEY PROJECTS", fill="black")
        draw.text((40, 140), "TaskFlow AI (Python, FastAPI, PostgreSQL)", fill="black")
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            doc = fitz.open()
            page = doc.new_page(width=595, height=842)
            page.insert_image(fitz.Rect(20, 20, 575, 220), stream=buf.getvalue())
            doc.save(tmp_path)
            doc.close()

            extracted = extract_pdf_text(tmp_path)
            self.assertIn("TaskFlow", extracted)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_skills_harvesting_ordering_truthfulness_and_pdf_rendering(self):
        rich_master = (
            "OM PANSARE\n"
            "om@example.com | +91 9284975854 | Pune\n\n"
            "SUMMARY\n"
            "Software Engineer skilled in OOP, Problem Solving, and backend APIs.\n\n"
            "SKILLS\n"
            "Languages: Java, Python, SQL\n"
            "Filler: Problem Solving, Teamwork\n\n"
            "EXPERIENCE\n"
            "Java Intern | Acme Labs | Pune | Jan 2025 - Present\n"
            "• Built NodeJS services and RESTful APIs with JUnit and TestNG tests.\n"
            "• Debugged MySQL and Redis queries using Agile and Git workflows.\n\n"
            "PROJECTS\n"
            "Analytics Engine | ReactJS, PostgreSQL, Docker, WebSockets\n"
            "• Deployed containerized services via GitHub Actions.\n\n"
            "EDUCATION\n"
            "B.E. ENTC | SKNCOE | Pune | 2023 - 2026\n"
            "Coursework: DBMS, Operating Systems, Data Structures and Algorithms\n\n"
            "CERTIFICATIONS\n"
            "AWS Certified Developer\n"
        )
        java_jd = (
            "Java Backend Engineer\n"
            "Must have: Java, Node.js, REST APIs, Spring Boot, Kubernetes, MySQL, CI/CD\n"
        )
        with patch("services.ats_optimizer.call_ollama", return_value="invalid json"):
            out = optimize_resume_for_ats(java_jd, rich_master, "master.pdf")

        skills_sections = out["resume"]["skills"]
        self.assertIsInstance(skills_sections, list)
        self.assertLessEqual(len(skills_sections), 12)
        cat_map = {s["category"]: s["items"] for s in skills_sections}

        # Every category must have >= 2 skills
        for sec in skills_sections:
            self.assertGreaterEqual(len(sec["items"]), 2, f"Category {sec['category']} had <2 items")

        # Harvested from experience/projects/education even though not in master SKILLS or JD
        flat_lower = {it.lower() for sec in skills_sections for it in sec["items"]}
        for expected in ("java", "python", "junit", "testng", "redis", "postgresql", "docker", "dbms", "operating systems"):
            self.assertIn(expected, flat_lower)

        # JD spelling preserved where candidate has it
        backend_items = cat_map.get("BACKEND", []) + cat_map.get("FRAMEWORKS & APIS", [])
        self.assertIn("Node.js", backend_items)
        self.assertIn("REST APIs", backend_items)

        # Generic filler not in JD must be removed
        self.assertNotIn("problem solving", flat_lower)
        self.assertNotIn("teamwork", flat_lower)

        # Missing JD skills (Spring Boot, Kubernetes) must NEVER enter resume.skills
        self.assertNotIn("spring boot", flat_lower)
        self.assertNotIn("kubernetes", flat_lower)
        missing_low = [m.lower() for m in out["ats_report"]["missing_skills"]]
        self.assertIn("spring boot", missing_low)
        self.assertIn("kubernetes", missing_low)

        # Renders cleanly into HTML & PDF as 'CATEGORY: item1, item2'
        html_body, _, _, _ = build_resume_html_and_css(out["resume"], single_page=False)
        self.assertIn("LANGUAGES:", html_body)
        pdf_bytes = render_pdf_bytes_from_resume_data(out["resume"], single_page=False)
        self.assertTrue(len(pdf_bytes) > 500)

        # Single-page export shrinks/merges small categories without dropping any skill
        from services.resume_generator import _collect_skill_rows
        multi_rows = _collect_skill_rows(out["resume"]["skills"], ats_mode=True, single_page=False)
        single_rows = _collect_skill_rows(out["resume"]["skills"], ats_mode=True, single_page=True)
        multi_tokens = {tok.strip().lower() for _, v in multi_rows for tok in v.split(",") if tok.strip()}
        single_tokens = {tok.strip().lower() for _, v in single_rows for tok in v.split(",") if tok.strip()}
        self.assertEqual(multi_tokens, single_tokens)


if __name__ == "__main__":
    unittest.main()

