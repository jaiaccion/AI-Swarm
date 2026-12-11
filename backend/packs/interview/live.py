"""Live copilot helpers: turn building, live context for the `live_followup` agent, suggestion post-processing.

Pure functions (unit-tested) plus `build_live_context`, which reads the DB. Also used by the candidates MCP server.
"""
import difflib
import hashlib
import json
import re
import unicodedata
from datetime import timedelta

from packs.interview.mcp_servers._common import default_rubric, norm, stamp

RECENT_TURNS = 6          # turns passed verbatim; older turns are folded into a rolling summary
FOLD_BATCH = 16           # max older turns folded into the summary per summarizer call
DIFFICULTIES = ("easy", "medium", "hard")
LEVELS = ("junior", "mid", "senior")
HALLUCINATIONS = {
    "thank you", "thanks", "thank you very much", "thanks for watching", "thank you for watching", "you", "bye",
    "bye bye", "goodbye", "please subscribe", "subtitles by the amara org community", "okay", "ok", "so", "uh", "um",
    "hmm", "mm hmm", "the end", "i m sorry", "thank you so much",
    "e ai", "e ai tchau", "tchau", "obrigado", "obrigada", "muito obrigado", "ate a proxima", "ate logo", "valeu",
    "gracias", "adios", "merci", "au revoir", "danke", "tschuss", "ciao", "arigato", "spasibo",
    "see you", "see you next time", "see you later", "thanks for listening", "subtitles by", "subtitles",
    "legendas pela comunidade amara org", "subtitulos por la comunidad de amara org", "you you", "yeah", "oh", "ah",
    "bye for now", "have a nice day", "i ll see you next time",
}
HALLUCINATION_PREFIXES = ("subtitles by", "subtitled by", "captions by", "legendas", "subtitulos", "transcribed by",
                          "thanks for watching", "thank you for watching", "please subscribe", "amara org")


def is_noise(text: str, prev_text: str | None = None) -> bool:
    """True for empty/very short chunks, typical Whisper silence hallucinations, repeated loops and exact repeats."""
    t = norm("".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)))
    if len(t) < 3 or len(re.sub(r"[^a-z]", "", t)) < 2:
        return True
    if t in HALLUCINATIONS or t.startswith(HALLUCINATION_PREFIXES):
        return True
    words = t.split()
    letters = [c for c in text if c.isalpha()]
    if letters and len(words) < 3 and sum(not c.isascii() for c in letters) / len(letters) > 0.5:
        return True  # short non-English (non-Latin script) fragment: Whisper hallucinating on silence
    if len(words) >= 4 and len(set(words)) <= max(1, len(words) // 6):  # "the the the the ..." style loops
        return True
    if prev_text and norm(prev_text) == t and len(words) <= 6:
        return True
    return False


_SENT = re.compile(r"(?<=[.?!])\s+")
_ANSWER_START = re.compile(r"^(so\s+|well\s+|yes\s*,?\s*|yeah\s*,?\s*|sure\s*,?\s*)?(i\s|i'm|i've|i'd|i'll|my\s|we\s|we've|in my|at my|currently|"
                           r"for me|basically|actually|honestly|to be|the way)", re.I)


def split_sentences(text: str) -> list[str]:
    """Split a transcribed chunk into sentences (on . ? !), dropping empties."""
    return [x.strip() for x in _SENT.split(" ".join((text or "").split())) if x.strip()]


def split_by_role(text: str) -> list[str]:
    """Split a chunk into pieces where the role likely changes: a question sentence followed by answer-like text
    (or answer-like text followed by a question). Consecutive sentences of the same kind stay together."""
    sents = split_sentences(text)
    if len(sents) < 2:
        return sents
    def kind(x: str) -> str:
        return "q" if x.endswith("?") or (is_question(x) and not _ANSWER_START.match(x)) else "a"
    pieces: list[tuple[str, str]] = []
    for x in sents:
        k = kind(x)
        if pieces and pieces[-1][0] == k:
            pieces[-1] = (k, pieces[-1][1] + " " + x)
        else:
            pieces.append((k, x))
    return [p[1] for p in pieces]


def should_merge(same_stream: bool, gap_sec: float, prev_text: str, max_gap: float) -> bool:
    """Pause-based turns: merge a chunk into the previous segment only if same stream, continuous (no silent chunk
    between) and the previous text is not a finished question."""
    return bool(same_stream and gap_sec <= max_gap and not (prev_text or "").rstrip().endswith("?"))


def is_echo(text: str, others: list[tuple[float, str]], at: float, window: float = 8.0, threshold: float = 0.6) -> bool:
    """Is a mic chunk (time `at`) a leaked copy of call-stream text `others` [(time, text)] within +-window seconds?"""
    return any(abs(t - at) <= window and similar(text, o, threshold) for t, o in others)


def build_turns(segs: list[dict]) -> list[dict]:
    """[{speaker, text, time}] segments (time-ordered) -> turns: consecutive same-speaker fragments merged."""
    turns: list[dict] = []
    for s in segs:
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        if turns and turns[-1]["speaker"] == s["speaker"]:
            turns[-1]["text"] += " " + txt
        else:
            turns.append({"i": len(turns), "speaker": s["speaker"], "text": txt, "time": s.get("time", "")})
    return turns


def last_qa(turns: list[dict]) -> dict | None:
    """The latest completed exchange: the interviewer turn followed by (at least one) candidate turn."""
    for k in range(len(turns) - 1, 0, -1):
        if turns[k]["speaker"] == "candidate" and turns[k - 1]["speaker"] == "interviewer":
            return {"question_turn": turns[k - 1]["i"], "question": turns[k - 1]["text"], "answer": turns[k]["text"],
                    "time": turns[k - 1]["time"]}
    return None


def _words(t: str) -> list[str]:
    return [w for w in norm(t).split() if len(w) > 2]


def similar(a: str, b: str, threshold: float = 0.6) -> bool:
    """Do `a` and `b` ask (mostly) the same thing? Bidirectional token containment (either text contained in the other,
    the shorter one needing >= 3 content words) or a difflib ratio >= threshold."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    wa, wb = _words(a), _words(b)

    def contained(x: list[str], y: list[str]) -> bool:
        sy = set(y)
        return len(x) >= 3 and sum(w in sy for w in x) / len(x) >= threshold

    if contained(wa, wb) or contained(wb, wa):
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= threshold


QUESTION_START = re.compile(
    r"^(so\s+|and\s+|okay\s+|ok\s+|now\s+)?(what|why|how|when|where|which|who|whose|can|could|would|will|do|does|did|is|are|was|were|"
    r"have|has|had|should|tell me|walk me through|explain|describe|talk me through|give me|share|elaborate)\b", re.I)


def is_question(text: str) -> bool:
    """Does an interviewer turn contain a question or an interview prompt ('tell me about ...')?"""
    t = " ".join((text or "").split())
    if len(t) < 8:
        return False
    if "?" in t:
        return True
    sentences = re.split(r"(?<=[.!])\s+", t)
    return any(QUESTION_START.match(x.strip()) for x in sentences)


def latest_interviewer_question(turns: list[dict]) -> dict | None:
    """The most recent interviewer turn that is a question, plus the candidate's answer (all candidate turns after it,
    possibly empty). Interviewer small talk after the question ("okay, thanks") does not hide it."""
    for k in range(len(turns) - 1, -1, -1):
        if turns[k]["speaker"] == "interviewer" and is_question(turns[k]["text"]):
            ans = [t for t in turns[k + 1:] if t["speaker"] == "candidate"]
            return {"question_turn": turns[k]["i"], "question": turns[k]["text"], "time": turns[k].get("time", ""),
                    "answer": " ".join(t["text"] for t in ans), "answered": bool(ans)}
    return None


def item_id(question: str) -> str:
    return hashlib.md5(norm(question).encode("utf-8")).hexdigest()[:8]


def match_item(question: str, sets: list[dict]) -> tuple[dict, dict] | None:
    """(set, item) of the most recent suggestion that `question` (what the interviewer actually said) corresponds to."""
    for st in reversed(sets or []):
        for it in st.get("items", []):
            if similar(it.get("question", ""), question):
                return st, it
    return None


def match_suggestion(question: str, sets: list[dict]) -> dict | None:
    m = match_item(question, sets)
    return m[1] if m else None


def _mark_sets(sets: list[dict], question: str) -> tuple[list[dict], list[dict]]:
    changes = []
    for st in sets:
        for k, it in enumerate(st["items"]):
            if it.get("status") != "asked" and similar(it.get("question", ""), question):
                it["status"] = "asked"
                changes.append({"set_id": st.get("id"), "index": k, "id": it.get("id"), "status": "asked"})
    return sets, changes


def mark_asked(copilot: dict | None, question: str) -> tuple[dict, list[dict]]:
    """The interviewer just asked `question`: mark the matching suggestion(s) as asked. Returns (state, changes)."""
    cp = dict(copilot or {})
    cp["sets"], changes = _mark_sets([dict(st, items=[dict(it) for it in st.get("items", [])]) for st in cp.get("sets") or []], question)
    return cp, changes


def _trim(t: str, n: int) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def compact_ats(ats: dict | None) -> dict | None:
    if not ats or ats.get("ats_score") is None:
        return None
    return {"score": ats.get("ats_score"), "detected_level": ats.get("detected_level"),
            "suggested_start_difficulty": ats.get("suggested_start_difficulty"),
            "strengths": (ats.get("strengths") or [])[:4], "gaps": (ats.get("gaps") or [])[:4],
            "missing_keywords": (ats.get("missing_keywords") or [])[:8], "summary": _trim(ats.get("summary", ""), 300)}


def assemble_context(job: dict, cand_name: str, ats: dict | None, copilot: dict | None, segs: list[dict]) -> dict:
    """Pure context builder for the live_followup agent. Token-aware: recent turns verbatim, older folded."""
    cp = copilot or {}
    turns = build_turns(segs)
    n = len(turns)
    recent_from = max(0, n - RECENT_TURNS)
    upto = min(int(cp.get("summary_upto") or 0), recent_from)
    # older turns the background summarizer has not folded in yet (it runs after each suggestion set): passed trimmed
    pending = [{"i": t["i"], "speaker": t["speaker"], "text": _trim(t["text"], 220)} for t in turns[upto:recent_from][-12:]]
    rubric = job.get("rubric") or default_rubric()
    ats_c = compact_ats(ats)
    level = (ats_c or {}).get("detected_level") or cp.get("level") or "unknown"
    prev_set = (cp.get("sets") or [])[-1:] or [{}]
    qa = last_qa(turns)
    cur = latest_interviewer_question(turns)
    hit = match_item(cur["question"], cp.get("sets") or []) if cur else None
    current = ({"question": _trim(cur["question"], 500), "answer": _trim(cur["answer"], 1400), "answered": cur["answered"],
                "question_turn": cur["question_turn"], "matched_suggestion_id": (hit[1].get("id") or item_id(hit[1].get("question", ""))) if hit else None,
                "own_question": hit is None} if cur else None)
    last_set = (cp.get("sets") or [None])[-1] or {}
    unasked = [{"id": x.get("id") or item_id(x.get("question", "")), "question": x.get("question"), "competency": x.get("competency")}
               for x in last_set.get("items", []) if x.get("status") not in ("asked", "stale")
               and not (cur and similar(x.get("question", ""), cur["question"]))]
    return {
        "job": {"title": job.get("title"), "description": _trim(job.get("description", ""), 1400), "skills": (job.get("skills") or [])[:15]},
        "candidate_name": cand_name,
        "rubric": [{"name": r["name"], "weight": r.get("weight"), "description": _trim(r.get("description", ""), 110)} for r in rubric],
        "ats": ats_c,
        "candidate_level": level,
        "summary_so_far": cp.get("summary") or "",
        "older_turns_not_yet_summarized": pending,
        "recent_turns": [{"i": t["i"], "speaker": t["speaker"], "text": _trim(t["text"], 650)} for t in turns[recent_from:]],
        "questions_asked": [{k: a.get(k) for k in ("question", "difficulty", "competency", "quality", "note")}
                            for a in (cp.get("asked") or [])[-12:]],
        "previous_suggestions": [x.get("question") for x in prev_set[-1].get("items", [])],
        "turn_count": n,
        "last_exchange": {"question_turn": qa["question_turn"], "question": _trim(qa["question"], 400)} if qa else None,
        "current": current,
        "unasked": unasked,
        "meta": {"turn_count": n, "fold_to": recent_from, "question_turn": cur["question_turn"] if cur else None,
                 "question_text": cur["question"] if cur else None, "question_time": cur["time"] if cur else None,
                 "answered": bool(cur and cur["answered"]), "own_question": bool(current and current["own_question"]),
                 "matched_suggestion_id": current["matched_suggestion_id"] if current else None},
    }


def fold_turns_view(turns: list[dict]) -> list[dict]:
    return [{"i": t["i"], "speaker": t["speaker"], "text": _trim(t["text"], 350)} for t in turns]


async def fold_incremental(copilot: dict | None, turns: list[dict], summarize, recent: int = RECENT_TURNS,
                           batch: int = FOLD_BATCH) -> dict | None:
    """Fold the next batch of OLD turns (those before the last `recent`) into the running summary.

    Incremental: only turns after copilot['summary_upto'] are sent, together with the previous summary.
    `summarize(prev_summary, turns) -> str` is the (cheap) LLM step. Returns {"summary", "summary_upto"} or None when
    there is nothing to fold or the summarizer returned nothing (state unchanged)."""
    cp = copilot or {}
    upto = int(cp.get("summary_upto") or 0)
    recent_from = max(0, len(turns) - recent)
    if upto >= recent_from:
        return None
    chunk = turns[upto:min(recent_from, upto + batch)]
    new = await summarize(cp.get("summary") or "", fold_turns_view(chunk))
    new = (new or "").strip()
    if not new:
        return None
    return {"summary": new[:1500], "summary_upto": chunk[-1]["i"] + 1}


def compact_turns_for_eval(turns: list[dict], budget: int, reserve: int = 0, min_cap: int = 160) -> list[dict]:
    """All Q&A turns for the evaluator, long answers trimmed (head + tail kept) so the JSON fits `budget` chars
    (minus `reserve` for the summary). The full turns stay server-side for evidence verification."""
    room = max(1000, budget - reserve)

    def build(cap: int, qcap: int) -> list[dict]:
        out = []
        for t in turns:
            a = " ".join((t.get("answer") or "").split())
            if len(a) > cap:
                head = int(cap * 0.65)
                a = a[:head].rstrip() + " [...] " + a[-(cap - head):].lstrip()
            d = {"i": t["i"], "time": t.get("time"), "question": _trim(t.get("question", ""), qcap), "answer": a}
            for k in ("difficulty", "competency"):
                if t.get(k):
                    d[k] = t[k]
            out.append(d)
        return out

    cap, qcap = 1500, 500
    out = build(cap, qcap)
    while len(json.dumps(out)) > room and (cap > min_cap or qcap > 120):
        cap, qcap = max(min_cap, int(cap * 0.75)), max(120, int(qcap * 0.8))
        out = build(cap, qcap)
    return out


def clean_suggestions(out: dict, asked: list[str]) -> list[dict]:
    """2-3 well-formed suggestions: dedupe against already-asked questions, normalise difficulty."""
    seen = {norm(q) for q in asked if q}
    asked = [q for q in asked if q]
    items = []
    for x in (out.get("suggestions") or out.get("questions") or []):
        if isinstance(x, str):
            x = {"question": x}
        if not isinstance(x, dict):
            continue
        q = str(x.get("question") or x.get("text") or "").strip()
        if not q or norm(q) in seen or any(similar(q, a, 0.75) for a in asked):
            continue
        seen.add(norm(q))
        d = str(x.get("difficulty") or "medium").lower().strip()
        sample = x.get("sample_answer") or x.get("expected_answer") or ""
        if isinstance(sample, list):
            sample = "\n".join(f"- {str(b).strip()}" for b in sample if str(b).strip())
        items.append({"id": item_id(q), "status": "new", "question": q[:500], "why": str(x.get("why") or x.get("reason") or "")[:300],
                      "difficulty": d if d in DIFFICULTIES else "medium", "competency": str(x.get("competency") or "")[:120],
                      "sample_answer": str(sample).strip()[:1200]})
    return items[:3]


def live_followup_post(output: dict, ctx: dict) -> dict:
    """Post-processor for the live_followup agent: clean suggestions, validate the answer assessment, pass meta through."""
    live = (ctx.get("tool") or {}).get("live") or {}
    asked = [a.get("question", "") for a in live.get("questions_asked", [])]
    asked.append((live.get("meta") or {}).get("question_text") or "")
    out = {"suggestions": clean_suggestions(output, asked)}
    la = output.get("last_answer") if isinstance(output.get("last_answer"), dict) else {}
    try:
        q = max(1.0, min(5.0, float(la.get("quality"))))
    except (TypeError, ValueError):
        q = None
    d = str(la.get("difficulty") or "").lower()
    out["last_answer"] = {"difficulty": d if d in DIFFICULTIES else None, "competency": str(la.get("competency") or "")[:120],
                          "quality": q, "note": str(la.get("note") or "")[:300]}
    lvl = str(output.get("candidate_level") or "").lower()
    out["candidate_level"] = lvl if lvl in LEVELS else None
    meta = live.get("meta") or {}
    if not meta.get("answered"):  # the candidate has not answered the latest question yet: nothing to assess
        out["last_answer"].update(quality=None, difficulty=None, note="")
    out["meta"] = meta
    return out


def apply_result(copilot: dict | None, out: dict, reason: str, now_iso: str, set_id: str) -> tuple[dict, dict]:
    """Fold an agent result into the copilot state. Returns (new_state, new_set).

    The interviewer's actual latest question is logged (own questions too, even before any answer/assessment);
    suggestions that were asked are marked 'asked', all other earlier unasked suggestions become 'stale'."""
    cp = dict(copilot or {})
    meta = out.get("meta") or {}
    asked = [dict(a) for a in cp.get("asked") or []]
    qt, la = meta.get("question_text"), out.get("last_answer") or {}
    sets = [dict(st, items=[dict(it) for it in st.get("items", [])]) for st in cp.get("sets") or []]
    if qt:
        key = norm(qt)[:90]
        hit = match_suggestion(qt, sets)
        entry = next((a for a in asked if a.get("key") == key), None)
        if entry is None:
            entry = {"key": key, "question": _trim(qt, 400), "time": meta.get("question_time")}
            asked.append(entry)
        entry["from_suggestion"] = bool(hit) or entry.get("from_suggestion", False)
        entry["own_question"] = not entry["from_suggestion"]
        if hit or la.get("difficulty"):
            entry["difficulty"] = (hit or {}).get("difficulty") or la.get("difficulty") or entry.get("difficulty") or "medium"
            entry["competency"] = (hit or {}).get("competency") or la.get("competency") or entry.get("competency") or ""
        entry.setdefault("difficulty", "medium")
        entry.setdefault("competency", "")
        if la.get("quality") is not None:  # own questions without an answer yet are logged but not assessed
            entry.update(quality=la.get("quality"), note=la.get("note"))
        entry.setdefault("quality", None)
        entry.setdefault("note", None)
        sets, _ = _mark_sets(sets, qt)
    for st in sets:  # everything still unasked is superseded by the new set
        for it in st["items"]:
            if it.get("status") not in ("asked", "stale"):
                it["status"] = "stale"
    cp["asked"] = asked[-60:]
    new_set = {"id": set_id, "ts": now_iso, "reason": reason, "level": out.get("candidate_level"),
               "items": [dict(x, status="new") for x in out.get("suggestions") or []]}
    cp["sets"] = [*sets, new_set][-25:]
    if out.get("candidate_level"):
        cp["level"] = out["candidate_level"]
    cp["updated_at"] = now_iso
    return cp, new_set


def classify_asked_for_turns(turns: list[dict], asked: list[dict]) -> list[dict]:
    """Attach difficulty/competency from the copilot's asked log to code-extracted Q/A turns (matched by question text)."""
    out = []
    for t in turns:
        m = next((a for a in asked if a.get("key") and (norm(t.get("question", ""))[:90] == a["key"]
                                                        or similar(a.get("question", ""), t.get("question", ""), 0.8))), None)
        out.append({**t, **({"difficulty": m.get("difficulty"), "competency": m.get("competency")} if m else {})})
    return out


async def load_live_state(iid: str):
    """(interview, job, candidate, segs) for an interview; None when missing."""
    from sqlalchemy import select
    from app.db.base import SessionLocal
    from packs.interview.models import Candidate, Interview, Job, TranscriptSegment
    async with SessionLocal() as s:
        i = await s.get(Interview, iid)
        if not i:
            return None
        job, cand = await s.get(Job, i.job_id), await s.get(Candidate, i.candidate_id)
        rows = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.interview_id == iid)
                                .order_by(TranscriptSegment.ts, TranscriptSegment.idx))).scalars().all()
    t0 = (rows[0].ts - timedelta(seconds=rows[0].start_sec or 0)) if rows else None
    segs = [{"speaker": x.speaker, "text": x.text, "time": stamp(x.ts, t0)} for x in rows]
    return i, job, cand, segs


async def build_live_context(iid: str) -> dict:
    st = await load_live_state(iid)
    if not st:
        return {"error": "interview not found"}
    i, job, cand, segs = st
    jd = {"title": job.title, "description": job.description, "skills": job.skills or [], "rubric": job.rubric}
    return assemble_context(jd, cand.name, i.ats, i.copilot, segs)
