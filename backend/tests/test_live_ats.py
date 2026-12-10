"""Pure-function tests for the live copilot, ATS scoring and difficulty-weighted evaluation (no DB / LLM)."""
from packs.interview import live
from packs.interview.mcp_servers._common import compute_ats, default_rubric, score_against_rubric


def test_noise_filter():
    assert live.is_noise("Thank you.")
    assert live.is_noise("  ")
    assert live.is_noise("the the the the the the the the")
    assert live.is_noise("I think so too", "I think so too")
    assert not live.is_noise("I used Kafka for event streaming in my last project")


def test_turns_merge_and_last_qa():
    segs = [{"speaker": "interviewer", "text": "Tell me about Kafka.", "time": "00:01"},
            {"speaker": "candidate", "text": "We used it", "time": "00:05"},
            {"speaker": "candidate", "text": "for event sourcing.", "time": "00:09"}]
    turns = live.build_turns(segs)
    assert [t["speaker"] for t in turns] == ["interviewer", "candidate"]
    assert turns[1]["text"] == "We used it for event sourcing."
    qa = live.last_qa(turns)
    assert qa["question_turn"] == 0 and "Kafka" in qa["question"]


def test_context_folds_old_turns_and_clean_suggestions():
    segs = []
    for k in range(10):
        segs += [{"speaker": "interviewer", "text": f"Question number {k}?", "time": "00:00"},
                 {"speaker": "candidate", "text": f"Answer number {k}", "time": "00:00"}]
    job = {"title": "Dev", "description": "x", "skills": ["Python"], "rubric": None}
    ctx = live.assemble_context(job, "A", {"ats_score": 70, "detected_level": "mid"}, {"summary": "s", "summary_upto": 4}, segs)
    assert len(ctx["recent_turns"]) == live.RECENT_TURNS
    assert [t["i"] for t in ctx["turns_to_fold_into_summary"]] == list(range(4, 14))
    assert ctx["candidate_level"] == "mid" and ctx["meta"]["question_turn"] == 18
    out = {"suggestions": [{"question": "Why Kafka?", "difficulty": "HARD", "sample_answer": ["a", "b"]},
                           {"question": "why kafka", "difficulty": "x"}, {"question": "Explain partitions", "difficulty": "x"}]}
    items = live.clean_suggestions(out, ["Question number 3?"])
    assert [i["difficulty"] for i in items] == ["hard", "medium"] and items[0]["sample_answer"].startswith("- a")


def test_apply_result_records_difficulty_from_used_suggestion():
    cp = {"sets": [{"items": [{"question": "How does Kafka guarantee ordering?", "difficulty": "hard", "competency": "Technical knowledge"}]}]}
    out = {"suggestions": [{"question": "q", "why": "", "difficulty": "easy", "competency": "", "sample_answer": ""}],
           "last_answer": {"difficulty": "easy", "quality": 4, "note": "ok", "competency": "x"},
           "meta": {"question_text": "So how does Kafka guarantee ordering in a topic?", "question_time": "01:00", "fold_to": 3},
           "rolling_summary": "sum"}
    new, st = live.apply_result(cp, out, "pause", "2026-01-01T00:00:00", "id1")
    a = new["asked"][0]
    assert a["difficulty"] == "hard" and a["from_suggestion"] and a["quality"] == 4
    assert new["summary"] == "sum" and new["summary_upto"] == 3 and len(new["sets"]) == 2


def test_compute_ats_total_in_code_and_keyword_grounding():
    out = {"breakdown": {"skills_match": {"score": 80}, "experience_relevance": {"score": 60}, "seniority_fit": {"score": 50},
                         "education_certifications": {"score": 100}, "keyword_match": {"score": 5}},
           "matched_keywords": ["Python", "Kafka"], "missing_keywords": ["Docker"], "detected_level": "Senior"}
    r = compute_ats(out, "Built services in Python and Docker-free pipelines")
    assert r["matched_keywords"] == ["Python"] and set(r["missing_keywords"]) == {"Docker", "Kafka"}
    kw = next(b for b in r["breakdown"] if b["key"] == "keyword_match")["score"]
    assert kw == 33
    assert r["ats_score"] == round(80 * .35 + 60 * .25 + 50 * .15 + 100 * .10 + (100 / 3) * .15)
    assert r["detected_level"] == "senior" and r["suggested_start_difficulty"] == "hard"


def test_difficulty_weighted_evaluation_and_levels():
    rubric = default_rubric()[:1]
    segs = [{"time": "00:10", "text": "Partitions give ordering per key"}]
    out = {"competencies": [{"name": "Technical knowledge", "score": 3, "evidence": ["Partitions give ordering per key"]}],
           "questions": [{"i": 0, "quality": 5}, {"i": 1, "quality": 1}]}
    turns = [{"i": 0, "question": "easy q", "time": "00:01", "difficulty": "easy", "competency": "Technical knowledge"},
             {"i": 1, "question": "hard q", "time": "00:05", "difficulty": "hard", "competency": "Technical knowledge"}]
    r = score_against_rubric(out, rubric, segs, turns, "senior")
    c = r["competencies"][0]
    assert c["question_weighted_score"] == 2.0 and c["score"] == 2.5   # (5*1 + 1*3) / 4 = 2 ; blended with 3
    assert r["overall_score"] == 2.5 and r["level_demonstrated"] == "junior" and r["level_vs_role"] == "below"
    assert len(r["question_breakdown"]) == 2 and r["difficulty_profile"]["hard"]["avg_quality"] == 1.0
