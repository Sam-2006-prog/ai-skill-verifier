# Skillmark — Evidence-Based Skill Gap Analyzer

Skillmark compares resume claims with signals from your public GitHub repositories, estimates role fit, and creates a
prioritized, time-estimated project plan. Findings are heuristic indicators, not authoritative skill verification.

## Run it (Antigravity / VS Code)
1. Unzip, then open the `verifier` folder (File > Open Folder).
2. Open a terminal in that folder:
   - Windows:  python -m venv venv  then  venv\Scripts\activate
   - Mac/Linux: python3 -m venv venv  then  source venv/bin/activate
3. pip install -r requirements.txt
4. uvicorn main:app --reload
5. Open http://127.0.0.1:8000

Enter a name, your GitHub username, and a target role, then upload a text-based PDF or DOCX resume. The report
compares resume skills with evidence from public repositories and recommends projects, milestones, and learning
resources for skill gaps. Project-week estimates assume six focused hours per week; adjust them to your schedule.
Resume uploads can be up to 5 MB. Scanned/image-only PDFs are not supported.

## Data and interpretation
- The uploaded resume file is parsed in memory and is not written to disk. Generated reports and progress history
  are stored in the local `verifier.db` SQLite database, associated with the name you enter.
- The browser remembers the entered name and GitHub username in local storage.
- If `GEMINI_API_KEY` is configured, extracted resume text and report/evidence context are sent to Gemini for the
  optional AI features. Without a key, resume parsing, repository review, and interview feedback use rule-based
  methods; AI chat is unavailable.
- Scores are estimates based on a hand-maintained role catalog and repository signals. They are not credentials,
  proof of proficiency, or a substitute for a human assessment. Only public GitHub repositories are checked.
- Use **Print / Save PDF** in a report to save a portable copy.

## Optional keys (copy .env.example to .env)
- GEMINI_API_KEY: AI resume parsing, AI code judging, project tailoring, interview grading, chat.
  Without it everything still works in rule-based mode (chat is disabled).
- GITHUB_TOKEN: raises GitHub limit from 60 to 5000 requests/hour (each analysis uses about 10 requests).

## How the steps map to the code
- resume.py: step 2 (resume understanding)      - github_ev.py: step 4 (code evidence)
- scoring.py: steps 3, 5, 6, 7 (roles, score, fit map, projects)   - main.py: step 8 (interview), step 9 (progress), chat
- data/skills_roles.json: skills, evidence signals and role profiles. Edit to add roles/skills.
- data/projects.json: project catalog.

## Honest limits
- Only public repos are read. Skills with no code trace (design, communication) may need a human review or interview.
- Role demand weights are hand-written estimates, not live job-posting data.
- Skill normalization uses aliases (plus the AI when a key is set), not embeddings.
- Interview results are shown but not added to the saved score.
