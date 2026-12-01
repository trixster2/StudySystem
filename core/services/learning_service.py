"""学习层服务：诊断、讲解、练习、判分、掌握度、路径与复习计划。

掌握度 = 基于答题正确率的贝叶斯平滑分数 + 学习行为权重，
不是用户自我评价。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import select, func

from .. import config
from ..database import get_session
from ..ids import new_id
from ..models import Concept, LearningEvent, Mastery, Question, Relation
from . import knowledge_service, rag_service, document_service


def _mastery_dict(m: Mastery | None, concept_id: str) -> dict:
    if not m:
        return {"concept_id": concept_id, "score": 0.0, "level": "unlearned",
                "correct_count": 0, "wrong_count": 0}
    return {
        "concept_id": m.concept_id, "score": round(m.score, 4),
        "level": m.level, "correct_count": m.correct_count,
        "wrong_count": m.wrong_count,
        "last_event_at": m.last_event_at.isoformat() if m.last_event_at else None,
    }


def _record_event(user_id: str, event_type: str, concept_id: str = "",
                  question_id: str = "", payload: dict | None = None,
                  score: float | None = None, correct: bool | None = None) -> str:
    s = get_session()
    e = LearningEvent(
        id=new_id("event"), user_id=user_id, event_type=event_type,
        concept_id=concept_id, question_id=question_id,
        payload_json=json.dumps(payload or {}, ensure_ascii=False),
        score=score, correct=correct,
    )
    s.add(e)
    s.commit()
    return e.id


def _get_mastery(s, user_id: str, concept_id: str) -> Mastery | None:
    return s.scalars(select(Mastery).where(
        Mastery.user_id == user_id, Mastery.concept_id == concept_id)).first()


def update_mastery(user_id: str, concept_id: str) -> dict:
    """根据该用户在该知识点上的全部答题事件重算掌握度。"""
    s = get_session()
    events = s.scalars(select(LearningEvent).where(
        LearningEvent.user_id == user_id,
        LearningEvent.concept_id == concept_id,
        LearningEvent.event_type == "answer_submit",
        LearningEvent.correct.isnot(None),
    )).all()
    correct = sum(1 for e in events if e.correct)
    wrong = sum(1 for e in events if not e.correct)
    # 贝叶斯平滑正确率
    score = (correct + 1) / (correct + wrong + 2) if (correct + wrong) else 0.0
    # 学习行为加成：看过讲解/练习记录略微提升置信度（封顶）
    activity = s.scalar(select(func.count(LearningEvent.id)).where(
        LearningEvent.user_id == user_id, LearningEvent.concept_id == concept_id,
        LearningEvent.event_type.in_(["lesson_view", "practice"]))) or 0
    score = min(1.0, score + min(activity, 10) * 0.01)
    level = ("mastered" if score >= 0.85 else
             "proficient" if score >= config.MASTERY_THRESHOLD else
             "learning" if score >= 0.3 else "unlearned")
    m = _get_mastery(s, user_id, concept_id)
    if not m:
        m = Mastery(id=new_id("mastery"), user_id=user_id, concept_id=concept_id)
        s.add(m)
    m.score, m.level = score, level
    m.correct_count, m.wrong_count = correct, wrong
    last = max((e.created_at for e in events), default=None)
    m.last_event_at = last
    s.commit()
    return _mastery_dict(m, concept_id)


# ---------------- 诊断与讲解 ----------------

def diagnose_concept(concept_id: str, user_id: str = "") -> dict:
    """诊断：知识点信息 + 前置依赖 + 当前掌握度 + 推荐题目。"""
    concept = knowledge_service.get_concept(concept_id)
    if not concept:
        raise ValueError(f"知识点不存在: {concept_id}")
    user_id = user_id or config.DEFAULT_USER
    prereqs = knowledge_service.get_prerequisites(concept_id)["prerequisites"]
    mastery = _mastery_dict(_get_mastery(get_session(), user_id, concept_id), concept_id)
    questions = knowledge_service.get_concept_questions(concept_id, top_k=5)["questions"]
    return {
        "concept": concept,
        "mastery": mastery,
        "prerequisites": prereqs,
        "practice_questions": questions,
        "suggestion": _diagnosis_suggestion(mastery, prereqs),
    }


def _diagnosis_suggestion(mastery: dict, prereqs: list) -> str:
    if mastery["level"] == "unlearned":
        return "建议先学习本知识点讲解，再完成前置薄弱项练习。"
    if prereqs:
        return "可先诊断前置知识，针对薄弱前置进行巩固。"
    return "掌握度良好，可进入综合练习。"


def generate_lesson(concept_id: str, user_id: str = "") -> dict:
    """生成讲解：模板化讲解 + RAG 原始资料证据。

    第一版为规则化模板 + 真实资料引用；接入 LLM 后可在此扩展润色。
    """
    concept = knowledge_service.get_concept(concept_id)
    if not concept:
        raise ValueError(f"知识点不存在: {concept_id}")
    user_id = user_id or config.DEFAULT_USER
    # RAG 取证据
    search = rag_service.search_keyword(
        concept["name"] + " " + (concept["definition"] or "")[:60],
        course_id=concept["course_id"], top_k=3)
    evidence_chunks = search.get("results", [])
    prereqs = knowledge_service.get_prerequisites(concept_id)["prerequisites"]

    sections = []
    sections.append(f"# {concept['name']}\n")
    sections.append(f"**定义**：{concept['definition'] or '（待补充定义，请参考下方原始资料）'}\n")
    if concept["explanation"]:
        sections.append(f"**说明**：{concept['explanation']}\n")
    if prereqs:
        names = "、".join(p["concept"].get("name", "?") for p in prereqs)
        sections.append(f"**前置知识**：{names}\n")
    if evidence_chunks:
        sections.append("## 原始资料依据\n")
        for ch in evidence_chunks:
            sections.append(
                f"- 《{ch['filename']}》第{ch['page_number']}页：{ch['content'][:200]}…\n")
    else:
        sections.append("（未检索到直接相关的原始资料片段，请上传课程资料后重试）\n")
    sections.append("\n> 说明：本讲解由规则模板 + 检索证据生成，供学习参考；"
                    "接入大模型后可生成更完整的讲解。")

    lesson = "".join(sections)
    _record_event(user_id, "lesson_view", concept_id=concept_id,
                  payload={"source": "generated"})
    update_mastery(user_id, concept_id)
    return {
        "concept_id": concept_id, "lesson": lesson,
        "evidence_count": len(evidence_chunks),
        "generator": "rule_template+rag",
    }


# ---------------- 练习与判分 ----------------

def generate_practice(concept_id: str, count: int = 5,
                      user_id: str = "") -> dict:
    """生成练习：优先取关联题目中未答对的，其次未做过的。"""
    user_id = user_id or config.DEFAULT_USER
    linked = knowledge_service.get_concept_questions(concept_id, top_k=50)["questions"]
    s = get_session()
    # 用户已答对的题目
    done_correct = {e.question_id for e in s.scalars(select(LearningEvent).where(
        LearningEvent.user_id == user_id, LearningEvent.correct == True,
        LearningEvent.question_id != "")).all()}
    pool = [q for q in linked if q["status"] == "approved" or q["status"] == "draft"]
    fresh = [q for q in pool if q["id"] not in done_correct]
    wrong_first = [q for q in fresh]
    # 若不足，从课程全部已批准题目补充
    if len(wrong_first) < count:
        course_id = knowledge_service.get_concept(concept_id)["course_id"]
        all_q = knowledge_service.list_questions(course_id=course_id, status="approved", limit=100)
        extra = [q for q in all_q["questions"] if q["id"] not in done_correct
                 and all(q["id"] != x["id"] for x in wrong_first)]
        wrong_first.extend(extra)
    picked = wrong_first[:count]
    _record_event(user_id, "practice", concept_id=concept_id,
                  payload={"count": len(picked)})
    return {
        "concept_id": concept_id, "count": len(picked),
        "questions": [{
            "id": q["id"], "qtype": q["qtype"], "stem": q["stem"],
            "options": q["options"], "year": q["year"],
        } for q in picked],
        "note": "练习题不含答案；提交后通过 evaluate_answer 判分",
    }


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def evaluate_answer(question_id: str, answer: str) -> dict:
    """判分。choice: 选项字母/内容匹配；fill/calc: 归一化或数值容差；
    essay: 关键词重合度启发式（明确标注为启发式，非标准答案判定）。"""
    s = get_session()
    q = s.get(Question, question_id)
    if not q:
        raise ValueError(f"题目不存在: {question_id}")
    qd = knowledge_service._question_dict(q)
    user_norm = _normalize(answer)
    ref_norm = _normalize(q.answer)
    qtype = q.qtype

    if qtype == "choice":
        opts = json.loads(q.options_json or "[]")
        # 支持 "A"/"a"/选项文本
        letter = answer.strip().upper()[:1]
        correct = False
        if letter in "ABCDEFGH" and letter.isalpha():
            idx = ord(letter) - ord("A")
            if idx < len(opts):
                correct = _normalize(opts[idx]) == ref_norm or ref_norm.startswith(letter.lower()) or letter.lower() in ref_norm.lower()
        if not correct:
            correct = user_norm == ref_norm or (ref_norm and ref_norm in user_norm)
        method = "option_match"
    elif qtype in ("fill", "calc"):
        # 数值容差
        try:
            ua, ra = float(re.sub(r"[^\d.\-]", "", answer)), float(re.sub(r"[^\d.\-]", "", q.answer))
            correct = abs(ua - ra) < 1e-6
            method = "numeric_tolerance" if re.search(r"[\d.]", answer) else "normalized_match"
            if not re.search(r"[\d.]", answer):
                correct = user_norm == ref_norm
        except (ValueError, TypeError):
            correct = user_norm == ref_norm or (ref_norm and ref_norm in user_norm)
            method = "normalized_match"
    else:  # essay
        ref_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", q.answer))
        ans_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", answer))
        sim = len(ref_tokens & ans_tokens) / max(len(ref_tokens), 1)
        correct = sim >= 0.5
        method = "keyword_overlap_heuristic"

    return {
        "question_id": question_id, "correct": bool(correct),
        "method": method,
        "reference_answer": q.answer,
        "user_answer": answer,
        "note": "启发式判分" if method.endswith("heuristic") else "规则判分",
    }


def submit_answer(question_id: str, answer: str, user_id: str = "",
                  concept_id: str = "") -> dict:
    """提交答案：判分 + 写学习事件 + 更新掌握度。"""
    user_id = user_id or config.DEFAULT_USER
    ev = evaluate_answer(question_id, answer)
    if not concept_id:
        # 尝试从 tested_by 关系反查第一个关联知识点
        s = get_session()
        from ..models import Relation
        rel = s.scalars(select(Relation).where(
            Relation.target_type == "question", Relation.target_id == question_id,
            Relation.relation_type == "tested_by",
            Relation.source_type == "concept")).first()
        concept_id = rel.source_id if rel else ""
    _record_event(
        user_id, "answer_submit", concept_id=concept_id,
        question_id=question_id, payload={"answer": answer[:500]},
        correct=ev["correct"],
        score=1.0 if ev["correct"] else 0.0,
    )
    mastery = update_mastery(user_id, concept_id) if concept_id else None
    return {**ev, "mastery": mastery, "concept_id": concept_id}


# ---------------- 学习进度与路径 ----------------

def get_learning_progress(user_id: str = "", course_id: str = "") -> dict:
    user_id = user_id or config.DEFAULT_USER
    s = get_session()
    q = select(Mastery).where(Mastery.user_id == user_id)
    masteries = s.scalars(q).all()
    concept_ids = [m.concept_id for m in masteries]
    names = {}
    if concept_ids:
        for c in s.scalars(select(Concept).where(Concept.id.in_(concept_ids))).all():
            names[c.id] = c.name
    items = [{**_mastery_dict(m, m.concept_id), "concept_name": names.get(m.concept_id, m.concept_id)}
             for m in masteries]
    if course_id:
        course_set = {c.id for c in s.scalars(
            select(Concept).where(Concept.course_id == course_id)).all()}
        items = [i for i in items if i["concept_id"] in course_set]
    return {"user_id": user_id, "count": len(items), "mastery": items}


def get_learning_history(user_id: str = "", limit: int = 50) -> dict:
    user_id = user_id or config.DEFAULT_USER
    s = get_session()
    events = s.scalars(
        select(LearningEvent).where(LearningEvent.user_id == user_id)
        .order_by(LearningEvent.created_at.desc()).limit(limit)).all()
    return {
        "user_id": user_id, "count": len(events),
        "events": [{
            "id": e.id, "event_type": e.event_type,
            "concept_id": e.concept_id, "question_id": e.question_id,
            "score": e.score, "correct": e.correct,
            "created_at": e.created_at.isoformat(),
        } for e in events],
    }


def get_next_learning_step(target_concept_id: str, user_id: str = "") -> dict:
    """核心功能：
    1. 查目标知识点的前置依赖
    2. 查用户掌握度
    3. 找出未掌握的必要前置
    4. 推荐下一步学习内容
    5. 通过 RAG 获取原始资料
    6. 返回有资料依据的学习任务
    """
    user_id = user_id or config.DEFAULT_USER
    target = knowledge_service.get_concept(target_concept_id)
    if not target:
        raise ValueError(f"知识点不存在: {target_concept_id}")
    s = get_session()

    # BFS 收集全部前置祖先（必要+推荐）
    all_prereqs: dict[str, str] = {}  # concept_id -> relation_type
    queue = [target_concept_id]
    visited = {target_concept_id}
    while queue:
        node = queue.pop(0)
        for r in s.scalars(select(Relation).where(
            Relation.source_type == "concept",
            Relation.source_id == node,
            Relation.target_type == "concept",
            Relation.relation_type.in_(
                ["prerequisite_required", "prerequisite_recommended"]),
        )).all():
            if r.target_id not in visited:
                visited.add(r.target_id)
                all_prereqs[r.target_id] = r.relation_type
                queue.append(r.target_id)

    # 掌握度评估
    unmastered_required, unmastered_recommended, mastered = [], [], []
    for cid, rtype in all_prereqs.items():
        m = _get_mastery(s, user_id, cid)
        score = m.score if m else 0.0
        c = s.get(Concept, cid)
        item = {"concept_id": cid, "name": c.name if c else cid,
                "relation_type": rtype, "mastery_score": round(score, 4)}
        if rtype == "prerequisite_required" and score < config.MASTERY_THRESHOLD:
            unmastered_required.append(item)
        elif score < config.MASTERY_THRESHOLD:
            unmastered_recommended.append(item)
        else:
            mastered.append(item)

    # 下一步：优先补最底层的未掌握必要前置（拓扑序第一个）
    next_step = None
    if unmastered_required:
        # 用学习路径排序，取第一个未掌握的
        path = knowledge_service.get_learning_path(target["course_id"], target_concept_id)
        path_ids = [p["id"] for p in path["path"]]
        un_ids = {x["concept_id"] for x in unmastered_required}
        for pid in path_ids:
            if pid in un_ids:
                next_concept = knowledge_service.get_concept(pid)
                if next_concept:
                    next_step = _build_task(next_concept, user_id, is_prereq=True)
                break
    if next_step is None:
        # 检查目标自身掌握度
        tm = _get_mastery(s, user_id, target_concept_id)
        if not tm or tm.score < config.MASTERY_THRESHOLD:
            next_step = _build_task(target, user_id, is_prereq=False)

    return {
        "target_concept": {"id": target["id"], "name": target["name"]},
        "user_id": user_id,
        "prerequisite_stats": {
            "total": len(all_prereqs),
            "mastered": len(mastered),
            "unmastered_required": len(unmastered_required),
            "unmastered_recommended": len(unmastered_recommended),
        },
        "unmastered_required": unmastered_required,
        "unmastered_recommended": unmastered_recommended,
        "next_step": next_step,
    }


def _build_task(concept: dict, user_id: str, is_prereq: bool) -> dict:
    """为一个知识点构建有 RAG 依据的学习任务。"""
    search = rag_service.search_hybrid(
        concept["name"] + " " + (concept.get("definition") or "")[:50],
        course_id=concept["course_id"], top_k=3)
    evidence = [{
        "filename": c["filename"], "page_number": c["page_number"],
        "snippet": c["content"][:300], "chunk_id": c["chunk_id"],
    } for c in search.get("results", [])]
    questions = knowledge_service.get_concept_questions(concept["id"], top_k=3)["questions"]
    return {
        "concept_id": concept["id"], "concept_name": concept["name"],
        "is_prerequisite": is_prereq,
        "task_type": "study_then_practice",
        "lesson_hint": f"先阅读《{concept['name']}》的定义与例题，再完成关联练习",
        "evidence": evidence,
        "evidence_note": "以上片段来自课程原始资料，可作为学习依据",
        "practice_question_ids": [q["id"] for q in questions],
    }


def generate_revision_plan(user_id: str = "", course_id: str = "") -> dict:
    """复习计划：按掌握度升序 + 考试优先级排序。"""
    user_id = user_id or config.DEFAULT_USER
    progress = get_learning_progress(user_id, course_id)
    weak = sorted(progress["mastery"], key=lambda m: m["score"])[:10]
    if course_id:
        priority = knowledge_service.calculate_exam_priority(course_id)["priorities"]
        pmap = {p["concept_id"]: p["priority_score"] for p in priority}
        weak.sort(key=lambda m: (m["score"], -pmap.get(m["concept_id"], 0)))
    plan = [{
        "concept_id": m["concept_id"], "concept_name": m.get("concept_name"),
        "mastery_score": m["score"], "level": m["level"],
        "suggested_action": ("重新学习+练习" if m["score"] < 0.3 else
                              "强化练习" if m["score"] < config.MASTERY_THRESHOLD else
                              "维持巩固"),
    } for m in weak]
    _record_event(user_id, "revision_plan", payload={"course_id": course_id})
    return {"user_id": user_id, "plan": plan}


def get_high_priority_concepts(course_id: str, top_k: int = 10) -> dict:
    return knowledge_service.calculate_exam_priority(course_id)


def generate_exam_summary(course_id: str, user_id: str = "") -> dict:
    """期末总结：考点覆盖 + 个人掌握度 + 薄弱点 + 复习建议。"""
    user_id = user_id or config.DEFAULT_USER
    coverage = knowledge_service.analyze_exam_coverage(course_id)
    freq = knowledge_service.calculate_exam_frequency(course_id)["exam_frequency"]
    priority = knowledge_service.calculate_exam_priority(course_id)["priorities"]
    progress = get_learning_progress(user_id, course_id)
    score_map = {m["concept_id"]: m["score"] for m in progress["mastery"]}
    weak_high = [
        {"concept_id": p["concept_id"], "name": p["concept_name"],
         "priority": p["priority_score"], "mastery": score_map.get(p["concept_id"], 0)}
        for p in priority
        if score_map.get(p["concept_id"], 0) < config.MASTERY_THRESHOLD
    ][:10]
    return {
        "course_id": course_id, "user_id": user_id,
        "coverage": coverage,
        "top_exam_frequency": freq[:10],
        "top_priority": priority[:10],
        "weak_high_priority": weak_high,
        "overall_mastery": round(
            sum(score_map.values()) / len(score_map), 4) if score_map else 0,
        "disclaimer": "考频为历史题库统计，不代表未来考试概率",
    }
