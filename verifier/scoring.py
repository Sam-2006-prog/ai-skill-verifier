"""Steps 3, 5, 6, 7: role profiles, deterministic scoring, role discovery, project picking."""
from math import ceil

from common import PROJECTS, ROLES, SKILLS
from llm import llm_json

THRESHOLD = 0.5  # confidence needed to call a skill "Demonstrated"
PLAN_HOURS_PER_WEEK = 6


def status_of(skill, claimed, conf):
    if conf >= THRESHOLD:
        return "Demonstrated"
    return "Claimed only" if skill in claimed else "Missing"


def value(status, conf):
    return {"Demonstrated": 0.7 + 0.3 * conf, "Claimed only": 0.25}.get(status, 0.0)


def role_items(role):
    r = ROLES[role]
    return [(s, d, True) for s, d in r["must"].items()] + [(s, d, False) for s, d in r["nice"].items()]


def weight(demand, must):
    return demand * (1.5 if must else 1.0)  # must-have skills count 1.5x


def role_score(role, all_status):
    items = role_items(role)
    num = sum(weight(d, m) * value(*all_status[s]) for s, d, m in items)
    return round(num / sum(weight(d, m) for _, d, m in items) * 100, 1)


def fit_map(all_status):
    return sorted([{"role": r, "score": role_score(r, all_status)} for r in ROLES], key=lambda x: -x["score"])


def unlock(all_status):
    """Which single skill would raise the most roles' scores if it became Demonstrated?"""
    gains = {}
    for role in ROLES:
        items = role_items(role)
        den = sum(weight(d, m) for _, d, m in items)
        for s, d, m in items:
            st, c = all_status[s]
            if st != "Demonstrated":
                g = gains.setdefault(s, {"gain": 0.0, "roles": []})
                g["gain"] += weight(d, m) * (1 - value(st, c)) / den * 100
                g["roles"].append(role)
    top = sorted(gains.items(), key=lambda x: -x[1]["gain"])[:3]
    return [{"skill": s, "roles": g["roles"], "gain": round(g["gain"], 1)} for s, g in top]


def pick_projects(role, all_status, stack):
    """Greedy set cover: choose up to 3 projects that close the most important gaps together."""
    left = {s: weight(d, m) for s, d, m in role_items(role) if all_status[s][0] != "Demonstrated"}
    chosen = []
    for _ in range(3):
        best = max(PROJECTS, key=lambda p: sum(left.get(s, 0) for s in p["covers"]))
        if sum(left.get(s, 0) for s in best["covers"]) <= 0:
            break
        closes = [s for s in best["covers"] if s in left]
        chosen.append({**best, "closes": closes, "tailored": False})
        for s in closes:
            left.pop(s)
    # Optional: tailor descriptions/milestones to the student's existing stack
    if chosen:
        data = llm_json("Tailor these project plans to a student who already demonstrates: " + ", ".join(stack or ["nothing yet"]) +
                        '. Keep each project\'s goal. Return JSON only: {"projects":[{"id":"...","description":"2 sentences",'
                        '"milestones":["4-6 short steps"]}]}\n' + str([{"id": p["id"], "title": p["title"], "closes": p["closes"]} for p in chosen]))
        if isinstance(data, dict):
            for t in data.get("projects", []):
                for p in chosen:
                    if isinstance(t, dict) and t.get("id") == p["id"] and t.get("description") and isinstance(t.get("milestones"), list):
                        p["description"], p["milestones"], p["tailored"] = t["description"], [str(x) for x in t["milestones"]][:7], True
    return chosen


def build_learning_plan(role, all_status, projects):
    """Turn role gaps and recommended projects into a prioritized, time-estimated plan."""
    focus = [
        {"skill": skill, "must": must, "demand": demand, "status": all_status[skill][0]}
        for skill, demand, must in role_items(role)
        if all_status[skill][0] != "Demonstrated"
    ]
    focus.sort(key=lambda item: (-(weight(item["demand"], item["must"])), not item["must"]))

    phases = []
    next_week = 1
    for project in projects:
        hours = max(1, int(project.get("hours", 1)))
        weeks = max(1, ceil(hours / PLAN_HOURS_PER_WEEK))
        phases.append({
            "id": project["id"],
            "title": project["title"],
            "starts_week": next_week,
            "ends_week": next_week + weeks - 1,
            "hours": hours,
            "closes": project["closes"],
            "description": project["description"],
            "milestones": project["milestones"],
            "resources": project["resources"],
            "bullet": project["bullet"],
            "tailored": project["tailored"],
        })
        next_week += weeks

    total_hours = sum(phase["hours"] for phase in phases)
    return {
        "weekly_hours": PLAN_HOURS_PER_WEEK,
        "total_hours": total_hours,
        "estimated_weeks": next_week - 1,
        "focus_skills": focus[:5],
        "phases": phases,
    }
