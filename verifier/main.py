"""Skillmark skill gap analyzer server.   Run:  uvicorn main:app --reload"""
import json
import re
import sqlite3
from datetime import datetime

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

load_dotenv()

from common import BASE, ROLES, SKILLS, has  # noqa: E402
from github_ev import GitHubError, llm_adjust, scan, score_repos  # noqa: E402
from llm import llm_enabled, llm_json, llm_text  # noqa: E402
from resume import extract_text, parse_resume  # noqa: E402
from scoring import build_learning_plan, fit_map, pick_projects, role_items, role_score, status_of, unlock  # noqa: E402

app = FastAPI(title="Skillmark — AI-Assisted Skill Gap Analyzer")
MAX_RESUME_BYTES = 5 * 1024 * 1024


def db():
    con = sqlite3.connect(BASE / "verifier.db")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, "
                "role TEXT, date TEXT, score REAL, data TEXT)")
    return con


@app.get("/")
def home():
    return FileResponse(BASE / "static" / "index.html")


@app.get("/api/roles")
def roles():
    return list(ROLES)


@app.post("/api/analyze")
async def analyze(username: str = Form(...), github: str = Form(...), role: str = Form(...), file: UploadFile = File(...)):
    username, github = username.strip().lower(), github.strip().lstrip("@")
    if not username or not github:
        raise HTTPException(400, "Enter a username and your GitHub username.")
    if len(username) > 80:
        raise HTTPException(400, "Your name must be 80 characters or fewer.")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", github):
        raise HTTPException(400, "Enter a valid GitHub username.")
    if role not in ROLES:
        raise HTTPException(400, "Unknown role.")

    # Step 2: resume understanding
    filename = file.filename or ""
    if not filename.lower().endswith((".pdf", ".docx")):
        raise HTTPException(400, "Please upload a PDF (or DOCX) resume.")
    raw = await file.read(MAX_RESUME_BYTES + 1)
    if len(raw) > MAX_RESUME_BYTES:
        raise HTTPException(413, "Resume is too large. Please upload a file up to 5 MB.")
    text = extract_text(filename, raw)
    if len(text.strip()) < 50:
        raise HTTPException(400, "Could not read text from this resume (is it a scanned image?).")
    parsed = parse_resume(text)

    # Step 4: code evidence from GitHub
    try:
        repos = scan(github)
    except GitHubError as e:
        raise HTTPException(400, str(e))
    ev = score_repos(repos, SKILLS)
    ai_judged = llm_adjust(ev, parsed["claimed"])

    # Step 5: statuses and deterministic scoring
    all_status = {s: (status_of(s, parsed["claimed"], ev[s]["confidence"]), ev[s]["confidence"]) for s in SKILLS}
    score = role_score(role, all_status)

    rows = []
    for s, demand, must in role_items(role):
        st, conf = all_status[s]
        rows.append({"skill": s, "demand": demand, "must": must, "status": st, "confidence": conf,
                     "claimed": s in parsed["claimed"], "evidence": ev[s]["evidence"]})
    rows.sort(key=lambda r: (not r["must"], -r["demand"]))

    stack = [s for s, (st, _) in all_status.items() if st == "Demonstrated"]
    projects = pick_projects(role, all_status, stack)
    report = {
        "role": role, "score": score, "rows": rows, "fit_map": fit_map(all_status), "unlock": unlock(all_status),
        "projects": projects, "learning_plan": build_learning_plan(role, all_status, projects), "resume": parsed,
        "repos": [{"name": r["name"], "url": r["url"]} for r in repos],
        "ai": {"resume": parsed["mode"] == "AI", "code_judge": ai_judged},
        "assessment_note": "Scores and skill signals are estimates based on resume text and public repository metadata; they are not credentials or proof of proficiency.",
        "other_demonstrated": [s for s in stack if s not in {r["skill"] for r in rows}],
    }

    # Step 9: progress loop - compare with the previous report for the same role
    con = db()
    prev = con.execute("SELECT data, score FROM reports WHERE username=? AND role=? ORDER BY id DESC LIMIT 1",
                       (username, role)).fetchone()
    report["gained"], report["previous_score"] = [], None
    if prev:
        old = {r["skill"]: r["status"] for r in json.loads(prev["data"])["rows"]}
        report["gained"] = [r["skill"] for r in rows if r["status"] == "Demonstrated" and old.get(r["skill"]) != "Demonstrated"]
        report["previous_score"] = prev["score"]
    con.execute("INSERT INTO reports(username, role, date, score, data) VALUES(?,?,?,?,?)",
                (username, role, datetime.now().strftime("%Y-%m-%d %H:%M"), score, json.dumps(report)))
    con.commit()
    con.close()
    return report


@app.get("/api/history")
def history(username: str, role: str = ""):
    con = db()
    q, args = "SELECT date, role, score FROM reports WHERE username=?", [username.strip().lower()]
    if role:
        q, args = q + " AND role=?", args + [role]
    rows = con.execute(q + " ORDER BY id", args).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Step 8: mock interview (for "Claimed only" skills) ----------
@app.get("/api/interview/question")
def question(skill: str):
    if skill not in SKILLS:
        raise HTTPException(404, "Unknown skill.")
    return {"skill": skill, "question": SKILLS[skill]["q"]["q"]}


class Grade(BaseModel):
    skill: str
    answer: str = Field(max_length=3000)


@app.post("/api/interview/grade")
def grade(g: Grade):
    if g.skill not in SKILLS:
        raise HTTPException(404, "Unknown skill.")
    q = SKILLS[g.skill]["q"]
    data = llm_json(f'Grade this student answer to an interview question about {g.skill}.\nQuestion: {q["q"]}\n'
                    f'Answer: {g.answer[:3000]}\nReturn JSON only: {{"score": 0-100, "feedback": "2 short sentences"}}')
    if isinstance(data, dict) and "score" in data:
        try:
            score, feedback = int(float(data["score"])), str(data.get("feedback", ""))
        except (TypeError, ValueError):
            data = None
    if not (isinstance(data, dict) and "score" in data):
        kw = q["kw"]
        hit = [k for k in kw if has(k, g.answer) or k in g.answer.lower()]
        score = min(100, round(100 * len(hit) / max(1, round(len(kw) * 0.5))))
        feedback = f"Covered {len(hit)} of {len(kw)} key ideas." + ("" if len(hit) == len(kw) else " Try mentioning: " + ", ".join(k for k in kw if k not in hit)[:120] + ".")
    verdict = "Good answer coverage" if score >= 60 else "More detail recommended"
    return {"skill": g.skill, "score": score, "verdict": verdict, "feedback": feedback}


# ---------- Coaching chat over the student's own report ----------
class Chat(BaseModel):
    message: str
    context: dict


@app.post("/api/chat")
def chat(c: Chat):
    if not llm_enabled():
        return {"reply": "Chat needs an AI key. Add GEMINI_API_KEY to your .env file and restart the server."}
    ctx = {k: c.context.get(k) for k in ("role", "score", "rows", "fit_map", "unlock", "projects")}
    reply = llm_text("You are a friendly career coach. Answer ONLY using this student's skill report; if the report does not "
                     "contain the answer, say so. Be concise.\nREPORT: " + json.dumps(ctx)[:8000] + "\nQUESTION: " + c.message[:1000])
    return {"reply": reply or "Sorry, the AI service did not respond. Try again."}
