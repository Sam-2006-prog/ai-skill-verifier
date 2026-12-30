"""Step 2: understand the resume (AI if key present, otherwise alias matching)."""
import io
import re

import docx
import pdfplumber
from fastapi import HTTPException

from common import SKILLS, has
from llm import llm_json


def extract_text(filename, raw):
    name = filename.lower()
    if name.endswith(".pdf"):
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    if name.endswith(".docx"):
        d = docx.Document(io.BytesIO(raw))
        return "\n".join(p.text for p in d.paragraphs)
    raise HTTPException(400, "Please upload a PDF (or DOCX) resume.")


def _section_lines(text, wanted):
    lines, on = [], False
    for line in text.splitlines():
        key = re.sub(r"[^a-z ]", "", line.lower()).strip()
        if key in wanted:
            on = True
            continue
        if line.strip() and line.strip().isupper() and len(line.strip()) < 30:
            on = False
        if on and line.strip():
            lines.append(line.strip())
    return lines[:10]


def parse_resume(text):
    prompt = f"""Read this student resume and return JSON only:
{{"skills": [...], "projects": [{{"name": "...", "skills": [...]}}], "certifications": ["..."]}}
"skills" must use ONLY names from this list (normalize synonyms, e.g. JS/ES6 -> JavaScript) and must include
IMPLIED skills (e.g. "built a REST API with Flask and PostgreSQL" implies Python, Flask/FastAPI, SQL, REST APIs):
{list(SKILLS)}
RESUME:
{text[:12000]}"""
    data = llm_json(prompt)
    if isinstance(data, dict) and isinstance(data.get("skills"), list):
        projects = [p["name"] if isinstance(p, dict) and "name" in p else str(p) for p in data.get("projects", [])]
        return {"claimed": sorted({s for s in data["skills"] if s in SKILLS}),
                "projects": projects[:8], "certs": [str(c) for c in data.get("certifications", [])][:8], "mode": "AI"}
    claimed = [s for s, c in SKILLS.items() if any(has(a, text) for a in [s.lower()] + c.get("aliases", []))]
    return {"claimed": sorted(claimed),
            "projects": _section_lines(text, ["projects", "academic projects", "personal projects"]),
            "certs": _section_lines(text, ["certifications", "certificates", "courses"]), "mode": "Rule-based"}
