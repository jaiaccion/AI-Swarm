"""Shared helpers for the interview MCP servers (run as stdio subprocesses; log to stderr only)."""
import re
from datetime import datetime

LINE = re.compile(r"\s*(?:\[(\d+:\d+)\]\s*)?(interviewer|candidate)\s*:\s*(.*)", re.I)


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", (text or "").lower()).split())


def grounded(quote: str, source: str) -> bool:
    return len(norm(quote)) > 3 and norm(quote) in norm(source)


def stamp(ts: datetime, t0: datetime) -> str:
    secs = max(0, int((ts - t0).total_seconds()))
    return f"{secs // 60:02d}:{secs % 60:02d}"


def pairs(text: str) -> list[list[str]]:
    """[[question, answer, time], ...] from lines like '[00:12] Interviewer: ...' (ported from reference)."""
    result: list[list[str]] = []
    last = None
    for line in text.splitlines():
        m = LINE.match(line)
        st, who, said = (m[1] or "", m[2].lower(), m[3]) if m else ("", last, line.strip())
        if not who or not said:
            continue
        if who == "interviewer":
            if last == "interviewer":
                result[-1][0] += " " + said
            else:
                result.append([said, "", st])
        elif result:
            result[-1][1] = (result[-1][1] + " " + said).strip()
        last = who
    return result


# ---------------------------------------------------------------- rubric / scoring (pure, unit-tested)
import hashlib
import io
import json
import math

LEVEL_KEYS = ("1", "2", "3", "4", "5")
DEFAULT_RUBRIC = [
    {"name": "Technical knowledge", "weight": 30, "description": "Depth and accuracy of core technical knowledge for the role.",
     "levels": {"1": "Major gaps or incorrect statements", "2": "Superficial, several gaps", "3": "Solid fundamentals, some gaps",
                "4": "Strong and accurate, minor gaps", "5": "Expert, accurate with nuance and trade-offs"}},
    {"name": "Problem solving", "weight": 25, "description": "Structured approach to unfamiliar problems.",
     "levels": {"1": "No clear approach", "2": "Needs heavy guidance", "3": "Reasonable approach with some prompting",
                "4": "Structured and independent", "5": "Systematic, considers edge cases and alternatives"}},
    {"name": "Communication", "weight": 20, "description": "Clarity, structure and precision of answers.",
     "levels": {"1": "Unclear or evasive", "2": "Hard to follow", "3": "Understandable, some rambling",
                "4": "Clear and well structured", "5": "Concise, precise, adapts to the audience"}},
    {"name": "Relevant experience", "weight": 15, "description": "Hands-on experience matching the job description.",
     "levels": {"1": "No relevant experience", "2": "Little, mostly theoretical", "3": "Some relevant projects",
                "4": "Substantial relevant experience", "5": "Deep, directly applicable, with measurable impact"}},
    {"name": "Collaboration and ownership", "weight": 10, "description": "Teamwork, accountability and learning attitude.",
     "levels": {"1": "Blames others / no ownership", "2": "Limited ownership", "3": "Works well in a team",
                "4": "Takes ownership, helps others", "5": "Leads, mentors and drives outcomes"}},
]


def default_rubric() -> list[dict]:
    return json.loads(json.dumps(DEFAULT_RUBRIC))


def clean_rubric(raw) -> list[dict]:
    """Validate/normalise a rubric: names required, weights >= 0 normalised to sum 100, level text for 1..5."""
    if not isinstance(raw, list):
        raise ValueError("rubric must be a list of competencies")
    out, seen = [], set()
    for c in raw:
        if not isinstance(c, dict):
            raise ValueError("each competency must be an object")
        name = str(c.get("name") or "").strip()
        if not name:
            raise ValueError("every competency needs a name")
        if norm(name) in seen:
            raise ValueError(f"duplicate competency '{name}'")
        seen.add(norm(name))
        try:
            w = float(c.get("weight", 0))
        except (TypeError, ValueError):
            raise ValueError(f"weight of '{name}' must be a number")
        if not math.isfinite(w) or w < 0:
            raise ValueError(f"weight of '{name}' must be >= 0")
        lv = c.get("levels") if isinstance(c.get("levels"), dict) else {}
        out.append({"name": name[:120], "weight": w, "description": str(c.get("description") or "")[:500],
                    "levels": {k: str(lv.get(k) or lv.get(int(k)) or "")[:300] for k in LEVEL_KEYS}})
    if not out:
        raise ValueError("rubric needs at least one competency")
    total = sum(c["weight"] for c in out)
    if total <= 0:
        for c in out:
            c["weight"] = round(100 / len(out), 2)
    else:
        for c in out:
            c["weight"] = round(c["weight"] * 100 / total, 2)
    return out


def _clamp_score(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    return round(max(1.0, min(5.0, f)), 1)


def weighted_overall(scored: list[dict]) -> float | None:
    """scored: [{weight, score}] -> weighted mean of the assessed competencies (weights renormalised). Computed in code."""
    tw = sum(float(c.get("weight") or 0) for c in scored if c.get("score") is not None)
    if tw <= 0:
        return None
    return round(sum(float(c.get("weight") or 0) * float(c["score"]) for c in scored if c.get("score") is not None) / tw, 2)


def recommendation_for(score: float | None) -> str | None:
    if score is None:
        return None
    return "strong_hire" if score >= 4.2 else "hire" if score >= 3.4 else "no_hire" if score >= 2.4 else "strong_no_hire"


def locate_quote(quote: str, segs: list[dict]) -> str | None:
    """Timestamp ('mm:ss') of the candidate segment containing the quote (None if the quote is not in candidate speech)."""
    q = norm(quote)
    if len(q) <= 3:
        return None
    for s in segs:
        if q in norm(s.get("text", "")):
            return s.get("time")
    joined, spans, pos = "", [], 0  # quote spanning adjacent segments
    for s in segs:
        t = norm(s.get("text", ""))
        spans.append((pos, pos + len(t) + 1, s.get("time")))
        joined += t + " "
        pos += len(t) + 1
    at = joined.find(q)
    if at < 0:
        return None
    return next((tm for a, b, tm in spans if a <= at < b), None)


DIFF_WEIGHT = {"easy": 1.0, "medium": 2.0, "hard": 3.0}  # a good answer to a hard question counts more
ROLE_LEVELS = ("junior", "mid", "senior")


def role_level_of(job: dict | None) -> str | None:
    """Level the ROLE asks for (not the candidate's), from the job title first, then years in the JD."""
    job = job or {}
    title = (job.get("title") or "").lower()
    if re.search(r"\b(senior|sr\.?|lead|principal|staff|architect|head)\b", title):
        return "senior"
    if re.search(r"\b(junior|jr\.?|intern|graduate|trainee|entry|associate)\b", title):
        return "junior"
    m = re.search(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years|yrs)", (job.get("description") or "").lower())
    if m:
        y = int(m.group(1))
        return "senior" if y >= 5 else "junior" if y <= 2 else "mid"
    return "mid" if title else None


def level_from_score(overall: float | None) -> str | None:
    return None if overall is None else "junior" if overall < 2.6 else "mid" if overall < 3.8 else "senior"


def question_breakdown(output: dict, turns: list[dict]) -> list[dict]:
    """Per-question rows: question text/time/difficulty come from code (live log), quality/note from the evaluator."""
    llm = {}
    for q in output.get("questions") or []:
        try:
            llm[int(q["i"])] = q
        except (TypeError, ValueError, KeyError):
            continue
    rows = []
    for t in turns or []:
        q = llm.get(t.get("i"))
        quality = _clamp_score(q.get("quality")) if q else None
        if quality is None:
            continue
        d = str(t.get("difficulty") or q.get("difficulty") or "").lower()
        rows.append({"i": t["i"], "question": str(t.get("question") or "")[:300], "time": t.get("time"),
                     "difficulty": d if d in DIFF_WEIGHT else "medium",
                     "difficulty_source": "live" if t.get("difficulty") else "model",
                     "competency": str(t.get("competency") or q.get("competency") or "")[:120],
                     "quality": quality, "note": str(q.get("note") or "")[:300]})
    return rows


def score_against_rubric(output: dict, rubric: list[dict], candidate_segs: list[dict],
                         turns: list[dict] | None = None, role_level: str | None = None) -> dict:
    """Map the evaluator output onto the rubric: 1-5 score per rubric competency, evidence verified against the
    candidate's own speech (with timestamps), overall computed here (never trusted from the LLM)."""
    llm = [c for c in (output.get("competencies") or []) if isinstance(c, dict)]
    rows = question_breakdown(output, turns or [])
    comps, not_assessed = [], [str(x) for x in (output.get("not_assessed") or [])]
    for r in rubric:
        key = norm(r["name"])
        m = next((c for c in llm if norm(str(c.get("name", ""))) == key), None) or \
            next((c for c in llm if key and (key in norm(str(c.get("name", ""))) or norm(str(c.get("name", ""))) in key)
                 and norm(str(c.get("name", "")))), None)
        score = _clamp_score(m.get("score")) if m else None
        if m is None or score is None:
            if r["name"] not in not_assessed:
                not_assessed.append(r["name"])
            continue
        ev = [e if isinstance(e, str) else json.dumps(e) for e in (m.get("evidence") or [])]
        refs = []
        for e in ev:
            tm = locate_quote(e, candidate_segs)
            if tm is not None:
                refs.append({"quote": e, "time": tm})
        try:
            conf = max(0.0, min(1.0, float(m.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.3
        item = {"name": r["name"], "weight": r["weight"], "score": score, "confidence": round(conf, 2),
                "evidence": [x["quote"] for x in refs], "evidence_refs": refs, "reasoning": str(m.get("reasoning") or "")}
        if ev and not refs:
            item["confidence"] = round(conf * 0.5, 2)
            item["note"] = "No evidence quote could be verified in the candidate's answers"
        elif not ev:
            item["note"] = "No evidence quoted"
        qs = [q for q in rows if q["competency"] and (norm(q["competency"]) == key or key in norm(q["competency"])
                                                    or norm(q["competency"]) in key)]
        if qs:  # blend the model's holistic score with the difficulty-weighted mean of its question qualities
            wq = sum(DIFF_WEIGHT[q["difficulty"]] * q["quality"] for q in qs) / sum(DIFF_WEIGHT[q["difficulty"]] for q in qs)
            item.update(llm_score=score, question_weighted_score=round(wq, 2), questions=len(qs),
                        score=round((score + wq) / 2, 1))
        comps.append(item)
    overall = weighted_overall(comps)
    total_w = sum(r["weight"] for r in rubric) or 1
    output.update(competencies=comps, overall_score=overall, scale="1-5",
                  coverage=round(sum(c["weight"] for c in comps) / total_w, 2), not_assessed=not_assessed,
                  score_based_recommendation=recommendation_for(overall))
    if output.get("recommendation") not in ("strong_hire", "hire", "no_hire", "strong_no_hire"):
        output["recommendation"] = recommendation_for(overall)
    output["question_breakdown"] = rows
    output.pop("questions", None)
    prof = {}
    for d in DIFF_WEIGHT:
        qd = [q["quality"] for q in rows if q["difficulty"] == d]
        if qd:
            prof[d] = {"count": len(qd), "avg_quality": round(sum(qd) / len(qd), 2)}
    output["difficulty_profile"] = prof
    lvl = str(output.get("level_demonstrated") or "").lower()
    output["level_demonstrated"] = lvl if lvl in ROLE_LEVELS else level_from_score(overall)
    rl = (role_level or "").lower()
    output["role_level"] = rl if rl in ROLE_LEVELS else None
    if output["role_level"] and output["level_demonstrated"]:
        d = ROLE_LEVELS.index(output["level_demonstrated"]) - ROLE_LEVELS.index(output["role_level"])
        output["level_vs_role"] = "below" if d < 0 else "above" if d > 0 else "meets"
    return output


# ---------------------------------------------------------------- ATS (weights and total computed in code)
ATS_WEIGHTS = {"skills_match": 35, "experience_relevance": 25, "seniority_fit": 15,
               "education_certifications": 10, "keyword_match": 15}
ATS_LABELS = {"skills_match": "Skills match", "experience_relevance": "Experience relevance",
              "seniority_fit": "Seniority / years fit", "education_certifications": "Education / certifications",
              "keyword_match": "Keyword match"}


def compute_ats(output: dict, resume_text: str) -> dict:
    """LLM ATS output -> verified result: keywords grounded in the resume, keyword score and total computed here."""
    resume = norm(resume_text)
    def kws(v):
        out = []
        for x in v or []:
            x = str(x).strip()
            if x and x.lower() not in {y.lower() for y in out}:
                out.append(x[:60])
        return out
    matched, missing = [], kws(output.get("missing_keywords"))
    for k in kws(output.get("matched_keywords")):
        (matched if norm(k) and (" " + norm(k) + " ") in (" " + resume + " ") else missing).append(k)
    missing = [k for k in dict.fromkeys(missing) if k.lower() not in {m.lower() for m in matched}]
    raw = output.get("breakdown") if isinstance(output.get("breakdown"), (dict, list)) else {}
    if isinstance(raw, list):
        raw = {str(x.get("key") or ""): x for x in raw if isinstance(x, dict)}
    rows, total = [], 0.0
    for key, w in ATS_WEIGHTS.items():
        b = raw.get(key) if isinstance(raw.get(key), dict) else {"score": raw.get(key)}
        try:
            sc = max(0.0, min(100.0, float(b.get("score"))))
        except (TypeError, ValueError):
            sc = 0.0
        if key == "keyword_match" and (matched or missing):
            sc = 100.0 * len(matched) / (len(matched) + len(missing))
        rows.append({"key": key, "label": ATS_LABELS[key], "score": round(sc), "weight": w, "note": str(b.get("note") or "")[:300]})
        total += sc * w / 100
    lvl = str(output.get("detected_level") or "").lower()
    lvl = lvl if lvl in ROLE_LEVELS else None
    diff = str(output.get("suggested_start_difficulty") or "").lower()
    if diff not in DIFF_WEIGHT:
        diff = {"junior": "easy", "mid": "medium", "senior": "hard"}.get(lvl or "mid", "medium")
    def lst(v, n=8):
        return [str(x)[:240] for x in (v or []) if str(x).strip()][:n]
    return {"ats_score": round(total), "breakdown": rows, "matched_keywords": matched[:40], "missing_keywords": missing[:40],
            "strengths": lst(output.get("strengths")), "gaps": lst(output.get("gaps")), "detected_level": lvl,
            "suggested_start_difficulty": diff, "summary": str(output.get("summary") or "")[:800],
            "years_experience": output.get("years_experience") if isinstance(output.get("years_experience"), (int, float)) else None}


def compare_scores(ai_comps: list[dict], human: dict | None, rubric: list[dict]) -> dict | None:
    """Side-by-side AI vs human per rubric competency; disagreement = |diff| >= 2; agreement % = 100*(1-mean|diff|/4)."""
    if not human or not isinstance(human.get("scores"), dict):
        return None
    ai = {norm(c["name"]): c for c in ai_comps or []}
    rows, wsum = [], []
    for r in rubric:
        h = _clamp_score(human["scores"].get(r["name"]))
        a = ai.get(norm(r["name"]))
        a_score = a.get("score") if a else None
        diff = round(a_score - h, 1) if (a_score is not None and h is not None) else None
        rows.append({"name": r["name"], "weight": r["weight"], "ai": a_score, "human": h, "diff": diff,
                     "disagree": diff is not None and abs(diff) >= 2})
        if h is not None:
            wsum.append({"weight": r["weight"], "score": h})
    both = [x for x in rows if x["diff"] is not None]
    mad = round(sum(abs(x["diff"]) for x in both) / len(both), 2) if both else None
    return {"rows": rows, "compared": len(both), "avg_abs_diff": mad,
            "agreement_pct": round(100 * (1 - mad / 4), 1) if mad is not None else None,
            "disagreements": [x["name"] for x in rows if x["disagree"]], "human_overall": weighted_overall(wsum),
            "recommendation": human.get("recommendation")}


def rubric_fingerprint(title: str, description: str, skills: list, rubric) -> str:
    raw = json.dumps([title.strip(), " ".join((description or "").split()), sorted(skills or []), rubric or None],
                     sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


# ---------------------------------------------------------------- recording chunking
def plan_chunks(duration: float, chunk_sec: int = 600, min_tail: float = 20.0) -> list[tuple[float, float]]:
    """[(start, length)] covering the whole recording in <= chunk_sec pieces; a tiny tail is merged into the last chunk."""
    if duration <= 0:
        return []
    out, start = [], 0.0
    while start < duration:
        out.append([start, min(chunk_sec, duration - start)])
        start += chunk_sec
    if len(out) > 1 and out[-1][1] < min_tail:
        tail = out.pop()
        out[-1][1] += tail[1]
    return [(float(a), float(b)) for a, b in out]


# ---------------------------------------------------------------- documents / skills
def extract_document_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    elif name.endswith(".docx"):
        from docx import Document
        d = Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        text = "\n".join(parts)
    elif name.endswith(".doc"):
        raise ValueError("Legacy .doc is not supported; save the file as .docx or PDF")
    elif name.endswith((".txt", ".md", ".markdown", "")):
        text = data.decode("utf-8", errors="ignore")
    else:
        raise ValueError("Unsupported file type; use .pdf, .docx, .txt or .md")
    text = text.replace("\x00", "").strip()
    if not text:
        raise ValueError("No text could be extracted from the file (scanned PDF?). Paste the text instead.")
    return text


_SKILL_VOCAB = [
    "Python", "Java", "JavaScript", "TypeScript", "C#", "C++", "Golang", "Rust", "Kotlin", "Swift", "Scala", "PHP", "Ruby", "SQL",
    "NoSQL", "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Kafka", "RabbitMQ", "Spark", "Hadoop", "Airflow",
    "React", "Angular", "Vue", "Node.js", "Next.js", "Django", "Flask", "FastAPI", "Spring", "Spring Boot", ".NET",
    "REST", "GraphQL", "gRPC", "Microservices", "Docker", "Kubernetes", "Terraform", "Ansible", "Jenkins", "CI/CD", "Git",
    "AWS", "Azure", "GCP", "Linux", "Machine Learning", "Deep Learning", "NLP", "LLM", "PyTorch", "TensorFlow", "Pandas",
    "NumPy", "scikit-learn", "Data Structures", "Algorithms", "System Design", "Distributed Systems", "Testing", "TDD",
    "Agile", "Scrum", "DevOps", "Security", "OAuth", "HTML", "CSS", "Tailwind", "Redux", "Android", "iOS", "Selenium",
    "Power BI", "Tableau", "Excel", "Salesforce", "SAP", "Leadership", "Communication", "Mentoring", "Product Management",
]


def extract_skills(text: str, limit: int = 15) -> list[str]:
    """LLM-free skill extraction: explicit 'Skills: a, b' lines plus a vocabulary scan."""
    found: list[str] = []
    for m in re.finditer(r"(?im)^\s*(?:required\s+|key\s+|technical\s+)?skills?\s*[:\-]\s*(.+)$", text or ""):
        for part in re.split(r"[,;|/]", m[1]):
            p = part.strip(" .-*\u2022")
            if 1 < len(p) <= 40 and p.lower() not in {x.lower() for x in found}:
                found.append(p)
    low = text or ""
    for sk in _SKILL_VOCAB:
        if sk.lower() in {x.lower() for x in found}:
            continue
        pat = r"(?<![\w])" + re.escape(sk) + r"(?![\w])"
        if re.search(pat, low, re.I if len(sk) > 3 else 0):
            found.append(sk)
    return found[:limit]


def finalize_report_output(report: dict, ev: dict) -> dict:
    """Numbers in the report always come from the code-scored evaluation, never from the reporter LLM."""
    comps = [{k: c.get(k) for k in ("name", "weight", "score", "confidence", "evidence", "evidence_refs")}
             for c in ev.get("competencies") or []]
    report.update(competencies=comps, overall_score=ev.get("overall_score"), scale="1-5",
                  recommendation=ev.get("recommendation") or report.get("recommendation"),
                  not_assessed=ev.get("not_assessed") or [], question_breakdown=ev.get("question_breakdown") or [],
                  level_demonstrated=ev.get("level_demonstrated"), role_level=ev.get("role_level"),
                  level_vs_role=ev.get("level_vs_role"))
    return report
