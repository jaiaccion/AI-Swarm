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
    assert [t["i"] for t in ctx["older_turns_not_yet_summarized"]] == list(range(4, 14))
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
           }
    new, st = live.apply_result(cp, out, "pause", "2026-01-01T00:00:00", "id1")
    a = new["asked"][0]
    assert a["difficulty"] == "hard" and a["from_suggestion"] and a["quality"] == 4
    assert len(new["sets"]) == 2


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


def _turns(n):
    return [{"i": k, "speaker": "interviewer" if k % 2 == 0 else "candidate", "text": f"turn {k} " + "x" * 600, "time": "00:00"}
            for k in range(n)]


def test_fold_incremental_only_sends_new_old_turns_with_previous_summary():
    import asyncio
    calls = []

    async def summarize(prev, turns):
        calls.append((prev, [t["i"] for t in turns], max(len(t["text"]) for t in turns)))
        return f"{prev}+{turns[-1]['i']}".lstrip("+")

    turns = _turns(30)  # last 6 stay verbatim -> turns 0..23 are foldable
    cp = {}
    r1 = asyncio.run(live.fold_incremental(cp, turns, summarize))
    assert r1["summary_upto"] == live.FOLD_BATCH and calls[0] == ("", list(range(live.FOLD_BATCH)), 350)
    cp.update(r1)
    r2 = asyncio.run(live.fold_incremental(cp, turns, summarize))
    assert calls[1][0] == r1["summary"] and calls[1][1] == list(range(live.FOLD_BATCH, 24))  # only the new ones
    assert r2["summary_upto"] == 24
    cp.update(r2)
    assert asyncio.run(live.fold_incremental(cp, turns, summarize)) is None  # nothing left to fold
    assert asyncio.run(live.fold_incremental({}, _turns(5), summarize)) is None  # fewer than RECENT_TURNS
    empty = asyncio.run(live.fold_incremental({}, turns, lambda p, t: _async(""))) 
    assert empty is None  # failed/empty summary leaves state unchanged


async def _async(v):
    return v


def test_compact_turns_for_eval_respects_budget_and_keeps_all_turns():
    import json
    qa = [{"i": k, "question": "Q" * 300, "answer": "A" * 4000, "time": "01:00", "difficulty": "hard"} for k in range(30)]
    out = live.compact_turns_for_eval(qa, budget=16000)
    assert len(out) == 30 and len(json.dumps(out)) <= 16000
    assert all(t["difficulty"] == "hard" and "[...]" in t["answer"] for t in out)
    short = live.compact_turns_for_eval([{"i": 0, "question": "q", "answer": "short answer", "time": "0"}], 16000)
    assert short[0]["answer"] == "short answer"


def test_own_question_context_and_stale_marking():
    segs = [{"speaker": "interviewer", "text": "How does Kafka guarantee ordering?", "time": "00:01"},
            {"speaker": "candidate", "text": "Within a partition, by offset.", "time": "00:05"},
            {"speaker": "interviewer", "text": "Tell me about a time you debugged a production outage.", "time": "00:30"},
            {"speaker": "candidate", "text": "Once our consumer lagged badly because of a rebalance storm.", "time": "00:40"}]
    cp = {"sets": [{"id": "s1", "items": [{"id": "a", "question": "How does Kafka guarantee ordering in a topic?", "status": "new"},
                                          {"id": "b", "question": "Explain consumer groups", "status": "new"}]}]}
    ctx = live.assemble_context({"title": "Dev", "description": "x", "skills": []}, "A", None, cp, segs)
    assert ctx["current"]["own_question"] and "outage" in ctx["current"]["question"] and ctx["current"]["answered"]
    assert {x["id"] for x in ctx["unasked"]} == {"a", "b"} or {x["id"] for x in ctx["unasked"]} == {"b"}
    out = {"suggestions": [{"question": "What did you change afterwards?", "id": "n"}],
           "last_answer": {"difficulty": "medium", "quality": 4, "note": "ok", "competency": "x"}, "meta": ctx["meta"]}
    new, st = live.apply_result(cp, out, "pause", "2026-01-01T00:00:00", "s2")
    assert new["sets"][0]["items"][1]["status"] == "stale"
    assert new["asked"][-1]["own_question"] is True and new["asked"][-1]["quality"] == 4


def test_mark_asked_and_is_question():
    assert live.is_question("Walk me through your last project") and not live.is_question("Okay, thanks.")
    cp = {"sets": [{"id": "s1", "items": [{"id": "a", "question": "How does Kafka guarantee ordering?"}]}]}
    new, ch = live.mark_asked(cp, "so how does kafka guarantee ordering in a topic")
    assert ch and new["sets"][0]["items"][0]["status"] == "asked"


def test_hallucinations_and_non_english_noise():
    from packs.interview import live
    for t in ["E aí Tchau", "Obrigado.", "Thank you for watching!", "you", "Bye", "Subtitles by the Amara.org community", "ありがとう", "Привет"]:
        assert live.is_noise(t), t
    assert not live.is_noise("I have five years of experience with Python")


def test_split_by_role_and_sentences():
    from packs.interview import live
    assert live.split_sentences("Okay great. Can you tell me about yourself? I am a developer.") == ["Okay great.", "Can you tell me about yourself?", "I am a developer."]
    parts = live.split_by_role("Can you tell me about yourself? I am a developer with 5 years of experience.")
    assert parts == ["Can you tell me about yourself?", "I am a developer with 5 years of experience."]
    assert len(live.split_by_role("I worked on APIs. I also wrote tests.")) == 1


def test_should_merge_rule():
    from packs.interview import live
    assert live.should_merge(True, 4.0, "I worked on", 5.5)
    assert not live.should_merge(True, 8.0, "I worked on", 5.5)
    assert not live.should_merge(False, 4.0, "I worked on", 5.5)
    assert not live.should_merge(True, 4.0, "What is your name?", 5.5)


def test_is_echo():
    from packs.interview import live
    call = [(100.0, "I have five years of experience with python and django")]
    assert live.is_echo("have five years of experience with python and django", call, 104.0)
    assert not live.is_echo("have five years of experience with python and django", call, 120.0)
    assert not live.is_echo("what is your biggest weakness", call, 101.0)
