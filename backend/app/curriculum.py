"""The curriculum loop: the same idea as the lesson loop, one level up.

A program is a set of courses over semesters. Every document we are given (a syllabus,
a lecture deck, an assignment, an exam) is read into what it TEACHES, what it ASSUMES
students already know, and what it TESTS. Put on one timeline, that shows where the
curriculum itself is broken: a skill used before it is taught, tested but never taught,
taught but never tested, or taught twice. The Curriculum Analyst turns those into
proposals a course lead approves or drops.

Evidence here is the course documents only. Grades, project marks and surveys plug in
as more evidence per skill when a university provides them.

Build from a manifest (paths stay on this computer, never sent through the web API):
    python -m app.curriculum build path/to/manifest.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import db, llm

SKILL_RULES = (
    "Name skills the way a textbook index would: 2 to 5 lowercase words, general, no course-specific wording "
    "(\"pointers\", \"binary search tree insertion\", \"er to relational mapping\", \"numerical integration\"). "
    "Only university-level skills of this field: leave out school knowledge, study habits and tools."
)

SYLLABUS = {
    "type": "object",
    "properties": {
        "course_code": {"type": "string"},
        "course_title": {"type": "string"},
        "stated_prerequisites": {"type": "array", "items": {"type": "string"}},
        "topics": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}, "skills": {"type": "array", "items": {"type": "string"}}}}},
        "assumes": {"type": "array", "items": {"type": "string"}},
        "assessment": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "weight": {"type": "string"}}}},
    },
}
LECTURE = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "teaches": {"type": "array", "items": {"type": "string"}},
        "assumes": {"type": "array", "items": {"type": "object", "properties": {"skill": {"type": "string"}, "where": {"type": "string"}}}},
    },
}
ASSESSMENT = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "needs": {"type": "array", "items": {"type": "object", "properties": {"skill": {"type": "string"}, "questions": {"type": "integer"}}}},
    },
}

PROMPTS = {
    "syllabus": (
        "You read a university course syllabus and return its structure. topics: the taught topics in the order given (weekly or by unit), "
        "each with the 1 to 4 skills a student gains. assumes: skills the syllabus expects students to already have. "
        "stated_prerequisites: prerequisite courses exactly as the syllabus names them. assessment: graded components and their weight. " + SKILL_RULES,
        SYLLABUS,
    ),
    "lecture": (
        "You read one lecture's slides and return what it does to a student's skills. summary: one sentence. "
        "teaches: the 3 to 8 skills this lecture explains and builds. "
        "assumes: skills the slides USE without teaching them (a notation, a language feature, a method, an earlier data structure). "
        "Up to 6, most important first; for each, `where`: a few words on where it is used. Do not list a skill in both. " + SKILL_RULES,
        LECTURE,
    ),
    "assessment": (
        "You read an assignment, lab or exam sheet and return what a student must be able to do to solve it. summary: one sentence. "
        "needs: up to 10 skills with how many questions need each. " + SKILL_RULES,
        ASSESSMENT,
    ),
}


def _text(path: str, limit: int = 16000) -> tuple[str, int]:
    import pymupdf

    if path.lower().endswith(".pptx"):
        from pptx import Presentation

        slides = Presentation(path).slides
        text = "\n\n".join("\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame) for slide in slides)
        return text[:limit], len(slides)
    doc = pymupdf.open(path)
    if len(doc) > 400:
        raise ValueError("too many pages")
    parts, size = [], 0
    for page in doc:
        chunk = re.sub(r"\n{3,}", "\n\n", page.get_text("text")).strip()
        parts.append(chunk)
        size += len(chunk)
        if size > limit * 1.5:
            break
    return "\n\n".join(parts)[:limit], len(doc)


def _norm(skill: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#/ -]", "", str(skill).lower())).strip()[:60]


def _extract(doc: dict[str, Any]) -> dict[str, Any]:
    kind = "assessment" if doc["kind"] in ("assignment", "exam", "lab") else doc["kind"]
    text, pages = _text(doc["path"])
    if len(text.strip()) < 80:
        return {"pages": pages, "empty": True}
    system, schema = PROMPTS[kind]
    result = llm.ask_json(system, f"COURSE: {doc['course_name']}\nDOCUMENT: {doc['title']}\n\n{text}", schema, name=kind, max_tokens=5000)
    return {**result, "pages": pages}


# ---------- build ----------

def build(manifest: dict[str, Any]) -> int:
    """Read every document of a program, then analyse. Returns the program id."""
    program_id = db.insert("programs", name=manifest["name"], status="reading", manifest_json={"name": manifest["name"], "note": manifest.get("note", ""), "weeks": {c["code"]: c.get("weeks") for c in manifest["courses"]}}, created=db.now())
    docs = []
    for course in manifest["courses"]:
        for order, item in enumerate(course["docs"], start=1):
            docs.append({
                "program_id": program_id, "course_code": course["code"], "course_name": course["name"], "semester": course["semester"],
                "kind": item["kind"], "ord": item.get("order", order), "title": item["title"], "path": item["path"],
            })
    print(f"reading {len(docs)} documents…", flush=True)

    def work(doc: dict[str, Any]) -> dict[str, Any]:
        try:
            extract = _extract(doc)
        except Exception as error:  # one unreadable file must not stop the program
            extract = {"error": str(error)[:200]}
        print(f"  {doc['course_code']:9} {doc['kind']:10} {doc['title'][:60]}", "" if "error" not in extract else "ERROR " + extract["error"], flush=True)
        return {**doc, "extract": extract}

    with ThreadPoolExecutor(max_workers=6) as pool:
        done = list(pool.map(work, docs))
    for doc in done:
        db.insert(
            "program_docs", program_id=program_id, course_code=doc["course_code"], course_name=doc["course_name"], semester=doc["semester"],
            kind=doc["kind"], ord=doc["ord"], title=doc["title"], pages=doc["extract"].get("pages", 0), extract_json=doc["extract"],
        )
    analyse(program_id)
    return program_id


def _outline(program_id: int) -> dict[str, dict[str, Any]]:
    """Courses with their units (what each teaches and assumes) and sheets (what each needs), placed on one timeline.
    A position is semester + how far through the course: 3.5 is the middle of semester 3."""
    program = db.get("programs", program_id)
    weeks = (program.get("manifest") or {}).get("weeks") or {}
    docs = db.q("SELECT * FROM program_docs WHERE program_id = ? ORDER BY semester, course_code, ord, id", (program_id,))
    courses: dict[str, dict[str, Any]] = {}
    for doc in docs:
        course = courses.setdefault(doc["course_code"], {"code": doc["course_code"], "name": doc["course_name"], "semester": doc["semester"], "lectures": 0, "assessments": 0, "units": [], "sheets": []})
        course["lectures"] += doc["kind"] == "lecture"
        course["assessments"] += doc["kind"] in ("assignment", "exam", "lab")
    for code, course in courses.items():
        mine = [d for d in docs if d["course_code"] == code]
        span = weeks.get(code) or max([d["ord"] for d in mine if d["kind"] != "syllabus"] or [1])
        for doc in mine:
            extract = doc.get("extract") or {}
            ref = {"doc_id": doc["id"], "course": code, "course_name": doc["course_name"], "semester": doc["semester"], "kind": doc["kind"], "title": doc["title"]}
            if doc["kind"] == "syllabus":
                course["prerequisites"] = extract.get("stated_prerequisites") or []
                course["assessment"] = extract.get("assessment") or []
                if course["lectures"]:  # when we have the lectures themselves, they say more than the topic list
                    continue
                topics = extract.get("topics") or []
                for index, topic in enumerate(topics, start=1):
                    course["units"].append({**ref, "title": topic.get("title", ""), "skills": [_norm(x) for x in topic.get("skills", []) if _norm(x)], "assumes": [], "source": "syllabus", "at": round(doc["semester"] + (index - 0.5) / max(1, len(topics)), 3)})
                if course["units"]:
                    course["units"][0]["assumes"] = [{"skill": _norm(x), "where": "stated in the syllabus"} for x in extract.get("assumes") or [] if _norm(x)]
            elif doc["kind"] == "lecture":
                course["units"].append({
                    **ref, "skills": [_norm(x) for x in extract.get("teaches") or [] if _norm(x)], "source": "lecture", "summary": extract.get("summary", ""), "pages": doc["pages"], "week": doc["ord"],
                    "assumes": [{"skill": _norm(x.get("skill")), "where": str(x.get("where", ""))[:120]} for x in extract.get("assumes") or [] if _norm(x.get("skill"))],
                    "at": round(doc["semester"] + (doc["ord"] - 0.5) / span, 3),
                })
            else:
                # A sheet's place in the semester: its number among the course's sheets of that kind (PA 3 of 6 is mid-semester).
                # Exams sit where their name says. Sheet numbers are not week numbers, so this is deliberately rough.
                last = max(d["ord"] for d in mine if d["kind"] == doc["kind"])
                name = doc["title"].lower()
                share = 1.0 if "final" in name or "project" in name else 0.5 if "midterm" in name else 0.3 if "quiz" in name else doc["ord"] / max(1, last)
                course["sheets"].append({
                    **ref, "week": round(share * span), "at": round(doc["semester"] + min(1.0, share), 3),
                    "needs": [{"skill": _norm(x.get("skill")), "questions": x.get("questions") or 1} for x in extract.get("needs") or [] if _norm(x.get("skill"))],
                })
        for number, unit in enumerate(course["units"], start=1):
            unit["n"] = number
    return courses


def _ref(item: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {**{k: item[k] for k in ("doc_id", "course", "course_name", "semester", "kind", "title", "at")}, **extra}


COVERAGE = """You compare what one university course TEACHES with what it TESTS. You get its lectures (numbered, with the week and the skills each teaches)
and its sheets (assignments, labs, exams, with the week and the skills each needs). Match by meaning, not wording: "queue reversal with a stack" exercises "queue operations".
Return three lists, each with at most 15 entries, clearest first. Be strict: an entry must be clearly true from what you are given.
- untested: lectures most of whose taught skills no sheet exercises at all. Give the lecture number and the skills left unexercised.
- untaught: skills a sheet needs that no lecture of THIS course teaches, even loosely. Give the sheet number and the skill. Skip general programming or maths basics.
- early: a sheet needs a skill that this course first teaches in a lecture at least 3 weeks AFTER the sheet's (estimated) week. Give sheet number, the skill, and the lecture number. Exams count only if their week is before the lecture's."""

PRIOR = """You check whether students have met a skill before a course relies on it. You get the PROGRAM CATALOGUE: every course, its semester, and its numbered units with
the skills each teaches. Then ITEMS: skills that one course (named above the items) uses or tests without teaching them itself.
For each item decide, by meaning, where in the catalogue the skill is taught:
- verdict "earlier": taught in a course of an EARLIER semester. Give course and unit.
- verdict "parallel": taught only in ANOTHER course of the SAME semester. Give course and unit.
- verdict "own": taught in the item's own course after all. Give course and unit.
- verdict "school": school-level or general knowledge any student of this program has (basic algebra, reading code, variables and loops after a first programming course).
- verdict "nowhere": a real university-level skill that no unit in the catalogue teaches.
Semesters known only from a syllabus have short topic lists: if a topic plausibly includes the skill, count it as taught there.
Return a verdict for every item, by its number. unit is the unit number inside that course (0 when there is none)."""

TWICE = """You get a university program's catalogue: courses with semester and numbered units, each with the skills it teaches.
List the skills that TWO DIFFERENT courses each teach from scratch, where the second does not just reuse the first: real duplication, or a topic split across courses
with no sign they are coordinated. At most 8, clearest first. For each: the skill in 2 to 5 words, and both places as course code and unit number."""


def _catalogue(courses: dict[str, dict]) -> str:
    lines = []
    for course in sorted(courses.values(), key=lambda c: (c["semester"], c["code"])):
        lines.append(f"\n{course['code']} | {course['name']} | semester {course['semester']} | source: {'lectures' if course['lectures'] else 'syllabus'}")
        for unit in course["units"]:
            lines.append(f"  {unit['n']}. {unit['title'][:70]}: {', '.join(unit['skills'][:10])}")
    return "\n".join(lines)


def analyse(program_id: int) -> None:
    """Find where the curriculum breaks, matching skills by meaning, and let the Curriculum Analyst write proposals."""
    db.update("programs", program_id, status="analysing")
    courses = _outline(program_id)
    catalogue = _catalogue(courses)
    candidates: list[dict[str, Any]] = []
    loose: dict[str, list[dict[str, Any]]] = defaultdict(list)  # per course: skills used or tested that the course does not teach itself

    def coverage(course: dict[str, Any]) -> None:
        for unit in course["units"]:
            loose[course["code"]] += [{"skill": a["skill"], "from": _ref(unit, where=a["where"]), "how": "assumed"} for a in unit["assumes"]]
        if not course["lectures"] or not course["sheets"]:
            return
        text = f"COURSE: {course['name']}\n\nLECTURES\n" + "\n".join(f"{u['n']}. (week {u['week']}) {u['title'][:70]}: {', '.join(u['skills'])}" for u in course["units"])
        text += "\n\nSHEETS\n" + "\n".join(f"{i}. (week {s['week']}, {s['kind']}) {s['title'][:70]}: {', '.join(n['skill'] for n in s['needs'])}" for i, s in enumerate(course["sheets"], start=1))
        result = llm.ask_json(
            COVERAGE, text,
            {"type": "object", "properties": {
                "untested": {"type": "array", "items": {"type": "object", "properties": {"lecture": {"type": "integer"}, "skills": {"type": "array", "items": {"type": "string"}}}}},
                "untaught": {"type": "array", "items": {"type": "object", "properties": {"sheet": {"type": "integer"}, "skill": {"type": "string"}}}},
                "early": {"type": "array", "items": {"type": "object", "properties": {"sheet": {"type": "integer"}, "skill": {"type": "string"}, "lecture": {"type": "integer"}}}},
            }},
            name="coverage", max_tokens=16000,
        )
        units, sheets = {u["n"]: u for u in course["units"]}, dict(enumerate(course["sheets"], start=1))
        for item in result.get("untested", []):
            unit = units.get(item.get("lecture"))
            if unit and item.get("skills"):
                candidates.append({"kind": "taught_not_tested", "skill": ", ".join(_norm(x) for x in item["skills"][:6]), "used": _ref(unit), "taught": None, "weight": len(item["skills"])})
        for item in result.get("early", []):
            sheet, unit = sheets.get(item.get("sheet")), units.get(item.get("lecture"))
            if sheet and unit and unit["at"] > sheet["at"] + 0.2:
                candidates.append({"kind": "tested_before_taught", "skill": _norm(item.get("skill")), "used": _ref(sheet), "taught": _ref(unit), "weight": 3})
        for item in result.get("untaught", []):
            sheet = sheets.get(item.get("sheet"))
            if sheet and _norm(item.get("skill")):
                loose[course["code"]].append({"skill": _norm(item["skill"]), "from": _ref(sheet), "how": "tested"})

    print("comparing what each course teaches with what it tests…", flush=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(coverage, courses.values()))

    def prior(code: str) -> None:
        unique: dict[str, dict[str, Any]] = {}
        for item in loose.get(code) or []:
            unique.setdefault(item["skill"], item)
        items = list(unique.values())[:60]
        if not items:
            return
        course = courses[code]
        listing = "\n".join(f"{i}. {item['skill']} ({item['how']} in \"{item['from']['title'][:50]}\"" + (f": {item['from']['where']}" if item["from"].get("where") else "") + ")" for i, item in enumerate(items, start=1))
        result = llm.ask_json(
            PRIOR, f"PROGRAM CATALOGUE\n{catalogue}\n\nITEMS from {code} ({course['name']}, semester {course['semester']})\n{listing}",
            {"type": "object", "properties": {"verdicts": {"type": "array", "items": {"type": "object", "properties": {
                "item": {"type": "integer"}, "verdict": {"type": "string", "enum": ["earlier", "parallel", "own", "school", "nowhere"]}, "course": {"type": "string"}, "unit": {"type": "integer"}}}}}},
            name="prior_knowledge", max_tokens=16000,
        )
        for verdict in result.get("verdicts", []):
            index = verdict.get("item")
            if not isinstance(index, int) or not 1 <= index <= len(items):
                continue
            item, kind = items[index - 1], verdict.get("verdict")
            tested = item["how"] == "tested"
            source = courses.get(str(verdict.get("course", "")).strip())
            unit = next((u for u in (source["units"] if source else []) if u["n"] == verdict.get("unit")), None)
            if kind == "nowhere":
                candidates.append({"kind": "tested_never_taught" if tested else "assumed_never_taught", "skill": item["skill"], "used": item["from"], "taught": None, "weight": 4 if tested else 3})
            elif kind in ("parallel", "own") and unit and unit["at"] > item["from"]["at"] + (0.2 if tested or kind == "own" else 0.12):
                candidates.append({"kind": "tested_before_taught" if tested else "used_before_taught", "skill": item["skill"], "used": item["from"], "taught": _ref(unit), "weight": 6 if kind == "parallel" else 4, "across": kind == "parallel"})

    print("checking where assumed skills were taught before…", flush=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(prior, list(loose)))

    twice = llm.ask_json(
        TWICE, catalogue,
        {"type": "object", "properties": {"pairs": {"type": "array", "items": {"type": "object", "properties": {
            "skill": {"type": "string"}, "course_a": {"type": "string"}, "unit_a": {"type": "integer"}, "course_b": {"type": "string"}, "unit_b": {"type": "integer"}}}}}},
        name="taught_twice", max_tokens=9000,
    )
    for pair in twice.get("pairs", [])[:8]:
        places = []
        for code, number in ((pair.get("course_a"), pair.get("unit_a")), (pair.get("course_b"), pair.get("unit_b"))):
            unit = next((u for u in courses.get(str(code).strip(), {"units": []})["units"] if u["n"] == number), None)
            if unit:
                places.append(_ref(unit))
        if len(places) == 2 and places[0]["course"] != places[1]["course"]:
            candidates.append({"kind": "taught_twice", "skill": _norm(pair.get("skill")), "places": sorted(places, key=lambda p: p["at"]), "weight": 2})

    events = [u for c in courses.values() for u in c["units"]]
    stats = {
        "courses": len(courses), "documents": db.one("SELECT COUNT(*) AS n FROM program_docs WHERE program_id = ?", (program_id,))["n"],
        "pages": db.one("SELECT COALESCE(SUM(pages), 0) AS n FROM program_docs WHERE program_id = ?", (program_id,))["n"],
        "skills": len({s for u in events for s in u["skills"]}), "assumed": sum(len(u["assumes"]) for u in events),
        "tested": sum(len(s["needs"]) for c in courses.values() for s in c["sheets"]),
        "candidates": {kind: sum(1 for c in candidates if c["kind"] == kind) for kind in sorted({c["kind"] for c in candidates})},
    }
    print("candidates:", stats["candidates"], flush=True)
    for course in courses.values():
        course.pop("sheets", None)
    db.update("programs", program_id, stats_json=stats, map_json={"courses": sorted(courses.values(), key=lambda c: (c["semester"], c["code"]))})
    _propose(program_id, courses, candidates)
    db.update("programs", program_id, status="ready")


ACTIONS = ["reorder", "add_bridge", "move_topic", "add_assessment", "merge_or_coordinate", "add_prerequisite"]
KINDS = ["used_before_taught", "assumed_never_taught", "tested_before_taught", "tested_never_taught", "taught_twice", "taught_not_tested"]

ANALYST = f"""You are the Curriculum Analyst of a university program. You get the program's outline and a list of CANDIDATE problems found by
lining up, on one timeline, what every document teaches, assumes and tests. Candidates come from text matching, so many are noise.
Your job: keep the ones a head of department would act on, and write each as a finding with one concrete proposal.

How to judge:
- Real: a course uses or tests a skill that students have not met yet, or meet later, or meet only in a parallel course that reaches it later;
  a whole lecture's content that no assignment or exam ever checks; the same skill taught from scratch in two courses.
- Noise: wording differences for a skill that clearly was taught; basics any student of this program has from school or from an earlier course's obvious content;
  a skill "taught twice" where the second course builds on the first on purpose.
- Skills were matched by meaning by another agent, which can be wrong. Drop a candidate when the outline shows the skill is in fact covered.
- Semesters with source "syllabus" are known only from topic lists, so "never taught" there is weak. Be careful and say so when it matters.
- A sheet's week is estimated from its number among the course's sheets, so it is rough. Treat "tested before taught" inside one course as real only
  when the gap is large (a third of the semester or more) or several sheets show it.
- Prefer findings that cross courses or semesters: those are the ones no single lecturer can see.

Write at most 12 findings, most important first. For each:
- candidate: the number of the candidate it rests on. also: numbers of other candidates showing the same problem (may be empty).
- title: at most 9 words, the problem as a plain statement.
- finding: at most 2 sentences, naming courses and lecture or sheet titles.
- action: one of {", ".join(ACTIONS)}.
- proposal: at most 2 sentences, exactly what to change (which topic moves where, what one-hour bridge to add before which lecture, which sheet gets a question).
- priority: high, medium or low. confidence: high, medium or low (how sure the documents make you).
Plain words. No hedging filler."""


def _propose(program_id: int, courses: dict[str, dict], candidates: list[dict[str, Any]]) -> None:
    db.run("DELETE FROM program_findings WHERE program_id = ?", (program_id,))
    if not candidates:
        return
    order = {kind: i for i, kind in enumerate(KINDS)}
    picked: list[dict[str, Any]] = []
    for kind in KINDS:
        picked += sorted((c for c in candidates if c["kind"] == kind), key=lambda c: -c["weight"])[:30]
    picked.sort(key=lambda c: (order[c["kind"]], -c["weight"]))
    outline = []
    for course in sorted(courses.values(), key=lambda c: (c["semester"], c["code"])):
        source = "lectures" if course["lectures"] else "syllabus"
        units = "; ".join(f"{u['n']}. {u['title'][:60]}" for u in course["units"])
        outline.append(f"Semester {course['semester']} | {course['code']} {course['name']} (source: {source}) | {units}")
    lines = []
    for number, c in enumerate(picked, start=1):
        if c["kind"] == "taught_twice":
            lines.append(f"[{number}] taught_twice: \"{c['skill']}\" in " + " AND ".join(f"{p['course']} sem {p['semester']} ({p['title'][:50]})" for p in c["places"]))
        else:
            used, taught = c["used"], c.get("taught")
            where = f"{used['course']} sem {used['semester']}, {used['kind']} \"{used['title'][:60]}\"" + (f" ({used['where']})" if used.get("where") else "")
            later = f" | first taught: {taught['course']} sem {taught['semester']}, \"{taught['title'][:60]}\"" if taught else " | not taught in any document"
            lines.append(f"[{number}] {c['kind']}: \"{c['skill']}\" | {where}{later if c['kind'] != 'taught_not_tested' else ''}")
    result = llm.ask_json(
        ANALYST,
        "PROGRAM OUTLINE\n" + "\n".join(outline) + "\n\nCANDIDATES\n" + "\n".join(lines),
        {
            "type": "object",
            "properties": {
                "findings": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "candidate": {"type": "integer"}, "also": {"type": "array", "items": {"type": "integer"}}, "title": {"type": "string"}, "finding": {"type": "string"},
                            "action": {"type": "string", "enum": ACTIONS}, "proposal": {"type": "string"},
                            "priority": {"type": "string", "enum": ["high", "medium", "low"]}, "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                        },
                    },
                }
            },
        },
        name="curriculum_findings",
        effort="medium",
        max_tokens=12000,
    )
    for item in result.get("findings", [])[:12]:
        numbers = [n for n in [item.get("candidate"), *(item.get("also") or [])] if isinstance(n, int) and 1 <= n <= len(picked)]
        if not numbers:
            continue
        evidence = [picked[n - 1] for n in dict.fromkeys(numbers)][:4]
        db.insert(
            "program_findings", program_id=program_id, kind=evidence[0]["kind"], priority=item.get("priority", "medium"), confidence=item.get("confidence", "medium"),
            title=str(item.get("title", "")).strip().rstrip("."), finding=item.get("finding", ""), action=item.get("action", ""), proposal=item.get("proposal", ""),
            evidence_json=evidence, status="pending",
        )
    print(f"{len(result.get('findings', []))} findings written", flush=True)


def view(program_id: int) -> dict[str, Any] | None:
    program = db.get("programs", program_id)
    if not program:
        return None
    docs = db.q("SELECT id, course_code, course_name, semester, kind, ord, title, pages FROM program_docs WHERE program_id = ? ORDER BY semester, course_code, kind, ord", (program_id,))
    rank = {"high": 0, "medium": 1, "low": 2}
    findings = sorted(db.q("SELECT * FROM program_findings WHERE program_id = ?", (program_id,)), key=lambda f: (rank.get(f["priority"], 1), f["id"]))
    return {"program": {k: program[k] for k in ("id", "name", "status", "created")}, "note": (program.get("manifest") or {}).get("note", ""), "stats": program.get("stats") or {}, "map": program.get("map") or {"courses": []}, "docs": docs, "findings": findings}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "build":
        print("program", build(json.loads(Path(sys.argv[2]).read_text())))
    elif len(sys.argv) == 3 and sys.argv[1] == "analyse":
        analyse(int(sys.argv[2]))
    else:
        print(__doc__)
