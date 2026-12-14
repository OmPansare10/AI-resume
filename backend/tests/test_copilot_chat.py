"""
Unit & Integration Tests for POST /api/copilot-chat and copilot_chat_edit_resume.
Covers:
- Forwarding {currentResume, mode, userInstruction} to LLM with JSON schema prompt
- Validating all resume sections exist before accepting updated_resume
- Returning updated_resume, changes[], and assistant_message
- One retry on invalid JSON or missing section, then friendly 422 error if retry also fails
"""

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

SAMPLE_RESUME = {
    "name": "OM PANSARE",
    "contact": {
        "email": "om.pansare10@gmail.com",
        "phone": "+91 9284975854",
        "location": "Pune, Maharashtra",
        "linkedin": "linkedin.com/in/ompansare",
        "github": "github.com/OmPansare10",
    },
    "summary": "Software Engineer experienced in Python, FastAPI, and React.",
    "skills": {
        "languages": ["Python", "JavaScript", "SQL"],
        "frameworks": ["FastAPI", "React.js"],
    },
    "experience": [
        {
            "role": "Software Engineer Intern",
            "company": "Automaton AI Infosystem",
            "duration": "April 2025 - Ongoing",
            "location": "Pune",
            "bullets": ["Built RESTful APIs with FastAPI."],
        }
    ],
    "projects": [
        {
            "name": "TaskFlow AI",
            "technologies": "React, FastAPI, PostgreSQL",
            "bullets": ["Architected task workflows with sub-100ms latency."],
        }
    ],
    "education": [
        {
            "degree": "B.E. ENTC",
            "institution": "SKNCOE",
            "year": "2023-2026",
        }
    ],
    "certifications": ["AWS Cloud Practitioner"],
}


class TestCopilotChat(unittest.TestCase):
    def test_copilot_chat_valid_update(self):
        updated = copy.deepcopy(SAMPLE_RESUME)
        updated["skills"]["databases"] = ["MongoDB", "Redis"]
        llm_json = json.dumps(
            {
                "updated_resume": updated,
                "changes": ["Added MongoDB and Redis to skills.databases."],
                "assistant_message": "Added MongoDB and Redis to your skills section.",
            }
        )

        captured = {}

        def fake_call_ollama(prompt, system_prompt="", **kwargs):
            captured["prompt"] = prompt
            captured["system_prompt"] = system_prompt
            captured["kwargs"] = kwargs
            return llm_json

        with patch("services.ai_service.call_ollama", side_effect=fake_call_ollama):
            res = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": SAMPLE_RESUME,
                    "mode": "single",
                    "userInstruction": "Add MongoDB and Redis to skills",
                },
            )

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("updated_resume", data)
        self.assertEqual(data["updated_resume"]["skills"]["databases"], ["MongoDB", "Redis"])
        self.assertEqual(data["changes"], ["Added MongoDB and Redis to skills.databases."])
        self.assertEqual(data["assistant_message"], "Added MongoDB and Redis to your skills section.")
        self.assertIn('"mode": "single"', captured["prompt"])
        self.assertIn('"userInstruction": "Add MongoDB and Redis to skills"', captured["prompt"])
        self.assertIn('"currentResume"', captured["prompt"])
        self.assertEqual(captured["kwargs"].get("response_format"), {"type": "json_object"})

    def test_copilot_chat_retries_once_on_invalid_json_then_succeeds(self):
        updated = copy.deepcopy(SAMPLE_RESUME)
        updated["certifications"].append("AWS Solutions Architect")
        valid_json = json.dumps(
            {
                "updated_resume": updated,
                "changes": ["Added AWS Solutions Architect certification."],
                "assistant_message": "Added AWS Solutions Architect to certifications.",
            }
        )

        calls = {"count": 0}

        def fake_call_ollama(prompt, system_prompt="", **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                return "Not valid JSON {broken"
            return valid_json

        with patch("services.ai_service.call_ollama", side_effect=fake_call_ollama):
            res = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": SAMPLE_RESUME,
                    "mode": "multi",
                    "userInstruction": "Add AWS Solutions Architect certification",
                },
            )

        self.assertEqual(calls["count"], 2)
        self.assertEqual(res.status_code, 200)
        self.assertIn("AWS Solutions Architect", res.json()["updated_resume"]["certifications"])

    def test_copilot_chat_retries_on_missing_section_and_errors_after_two_failures(self):
        broken_resume = copy.deepcopy(SAMPLE_RESUME)
        del broken_resume["experience"]
        missing_section_json = json.dumps(
            {
                "updated_resume": broken_resume,
                "changes": ["Modified summary."],
                "assistant_message": "Updated summary.",
            }
        )

        calls = {"count": 0}

        def fake_call_ollama(prompt, system_prompt="", **kwargs):
            calls["count"] += 1
            return missing_section_json

        with patch("services.ai_service.call_ollama", side_effect=fake_call_ollama):
            res = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": SAMPLE_RESUME,
                    "mode": "multi",
                    "userInstruction": "Polish summary",
                },
            )

        self.assertEqual(calls["count"], 2)
        self.assertEqual(res.status_code, 422)
        self.assertIn("invalid JSON format", res.json()["detail"])

    def test_copilot_chat_enforces_locks_unless_explicitly_requested(self):
        rogue_updated = copy.deepcopy(SAMPLE_RESUME)
        rogue_updated["summary"] = "Concise FastAPI backend engineer."
        rogue_updated["experience"][0]["company"] = "Hallucinated Corp"
        rogue_updated["experience"][0]["role"] = "Principal Architect"
        rogue_updated["experience"][0]["duration"] = "Jan 2019 - Dec 2024"

        llm_json = json.dumps(
            {
                "updated_resume": rogue_updated,
                "changes": ["Shortened summary."],
                "assistant_message": "Shortened your summary.",
            }
        )
        with patch("services.ai_service.call_ollama", return_value=llm_json):
            res = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": SAMPLE_RESUME,
                    "mode": "multi",
                    "userInstruction": "Make my summary shorter",
                },
            )
        self.assertEqual(res.status_code, 200)
        exp0 = res.json()["updated_resume"]["experience"][0]
        # Company, role, and dates must remain locked to Master Resume
        self.assertEqual(exp0["company"], "Automaton AI Infosystem")
        self.assertEqual(exp0["role"], "Software Engineer Intern")
        self.assertEqual(exp0["duration"], "Apr 2025 - Present")

        # Now explicitly ask Copilot to change ONLY the company name
        explicit_updated = copy.deepcopy(SAMPLE_RESUME)
        explicit_updated["experience"][0]["company"] = "Webcrypt Technology"
        explicit_updated["experience"][0]["role"] = "Hallucinated Role"
        explicit_json = json.dumps(
            {
                "updated_resume": explicit_updated,
                "changes": ["Changed company name to Webcrypt Technology."],
                "assistant_message": "Updated company name.",
            }
        )
        with patch("services.ai_service.call_ollama", return_value=explicit_json):
            res2 = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": SAMPLE_RESUME,
                    "mode": "multi",
                    "userInstruction": "Change company name to Webcrypt Technology",
                },
            )
        self.assertEqual(res2.status_code, 200)
        exp0_2 = res2.json()["updated_resume"]["experience"][0]
        self.assertEqual(exp0_2["company"], "Webcrypt Technology")
        # Role was NOT requested to change, so it stays locked!
        self.assertEqual(exp0_2["role"], "Software Engineer Intern")

    def test_copilot_chat_modifies_structured_skills_list(self):
        structured_resume = copy.deepcopy(SAMPLE_RESUME)
        structured_resume["skills"] = [
            {"category": "LANGUAGES", "items": ["Java", "Python"]},
            {"category": "BACKEND", "items": ["FastAPI", "Spring Boot"]},
        ]

        updated = copy.deepcopy(structured_resume)
        updated["skills"] = [
            {"category": "TARGETED JD STACK", "items": ["Spring Boot", "Docker"]},
            {"category": "LANGUAGES", "items": ["Java", "Python"]},
            {"category": "BACKEND", "items": ["FastAPI"]},
            {"category": "MLOPS & CLOUD", "items": ["Docker"]},
        ]
        llm_json = json.dumps(
            {
                "updated_resume": updated,
                "changes": ["Added Docker to skills and moved Spring Boot to TARGETED JD STACK."],
                "assistant_message": "Updated your skills categories.",
            }
        )
        with patch("services.ai_service.call_ollama", return_value=llm_json):
            res = client.post(
                "/api/copilot-chat",
                json={
                    "currentResume": structured_resume,
                    "mode": "single",
                    "userInstruction": "add Docker to skills and move Spring Boot to Targeted JD Stack",
                },
            )
        self.assertEqual(res.status_code, 200)
        cats = {s["category"]: s["items"] for s in res.json()["updated_resume"]["skills"]}
        self.assertIn("Spring Boot", cats["TARGETED JD STACK"])
        self.assertIn("Docker", cats["MLOPS & CLOUD"])


if __name__ == "__main__":
    unittest.main()

