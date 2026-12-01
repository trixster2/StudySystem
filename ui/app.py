"""StudySystem Streamlit 界面。

与 MCP Server 共享同一套 core/services 业务逻辑与数据库。
启动: streamlit run ui/app.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from core import config
from core.database import init_db
from core.services import document_service as ds
from core.services import knowledge_service as ks
from core.services import learning_service as ls
from core.services import rag_service as rs

init_db()
config.ensure_dirs()

st.set_page_config(page_title="StudySystem 学习系统", page_icon="📚", layout="wide")

PAGES = ["首页", "资料管理", "知识体系", "真题分析", "学习中心"]


def _course_selector():
    courses = ds.list_courses()
    if not courses:
        st.warning("暂无课程，请先在 distill MCP 或下方创建。")
        with st.form("new_course"):
            name = st.text_input("课程名称")
            desc = st.text_input("描述")
            if st.form_submit_button("创建课程") and name:
                ds.create_course(name, desc)
                st.rerun()
        return None
    names = {c["name"]: c["id"] for c in courses}
    sel = st.selectbox("当前课程", list(names.keys()), key="course_sel")
    return names[sel]


def page_home(course_id):
    st.title("StudySystem · AI 期末考试蒸馏与学习系统")
    ov = ds.overview(course_id)
    cols = st.columns(4)
    cols[0].metric("文档数", ov["documents"])
    cols[1].metric("知识点数", ov["concepts"])
    cols[2].metric("题目数", ov["questions"])
    cols[3].metric("课程数", ov["courses"])
    st.subheader("最近处理任务")
    if ov["recent_jobs"]:
        st.dataframe(ov["recent_jobs"], width="stretch")
    else:
        st.info("暂无任务记录")


def page_docs(course_id):
    st.header("资料管理")
    up = st.file_uploader("上传资料 (PDF/PPTX/DOCX/TXT/MD)",
                          type=["pdf", "pptx", "docx", "txt", "md"])
    if up and st.button("导入并解析"):
        tmp = Path(config.DATA_HOME) / "indexes" / "_upload_tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        dest = tmp / up.name
        dest.write_bytes(up.getvalue())
        try:
            doc = ds.import_document(str(dest), course_id, title=up.name)
            res = ds.parse_document(doc["id"])
            st.success(f"导入并解析完成: {res}")
        except Exception as e:
            st.error(f"处理失败: {e}")
        st.rerun()

    docs = ds.list_documents(course_id)
    st.subheader(f"文档列表 ({len(docs)})")
    for d in docs:
        with st.expander(f"{d['title']} · {d['file_type']} · {d['status']} · {d['page_count']}页"):
            st.json({k: v for k, v in d.items() if k != "parse_error"})
            if d["parse_error"]:
                st.error(d["parse_error"])
            if st.button(f"查看结构 {d['id'][:12]}", key=f"st_{d['id']}"):
                st.json(ds.get_document_structure(d["id"]))
            c1, c2 = st.columns(2)
            if c1.button("提取知识点草稿", key=f"ec_{d['id']}"):
                st.json(ds.extract_concepts(d["id"]))
            if c2.button("提取题目草稿", key=f"eq_{d['id']}"):
                st.json(ds.extract_questions(d["id"]))

    st.subheader("知识点草稿")
    drafts = ks.list_concepts(course_id=course_id, status="draft")["concepts"]
    if drafts:
        st.dataframe([{"id": c["id"], "name": c["name"], "source": c["source_type"]}
                      for c in drafts], width="stretch")
        cid = st.selectbox("选择草稿审核", [c["id"] for c in drafts],
                           format_func=lambda x: next(c["name"] for c in drafts if c["id"] == x))
        if st.button("批准该草稿"):
            ks.approve_concept(cid)
            st.rerun()
    st.subheader("题目草稿")
    qs = ks.list_questions(course_id=course_id, status="draft")["questions"]
    if qs:
        st.dataframe([{"id": q["id"], "stem": q["stem"][:60]} for q in qs],
                     width="stretch")


def page_knowledge(course_id):
    st.header("知识体系")
    tab1, tab2, tab3 = st.tabs(["知识点列表", "关系图", "学习路径"])
    with tab1:
        status = st.selectbox("状态", ["", "draft", "approved"],
                              format_func=lambda x: {"": "全部", "draft": "草稿", "approved": "已批准"}[x])
        data = ks.list_concepts(course_id=course_id, status=status)["concepts"]
        st.dataframe([{"id": c["id"], "name": c["name"], "难度": c["difficulty"],
                       "状态": c["status"], "来源": c["source_type"]} for c in data],
                     width="stretch")
        if data:
            sel = st.selectbox("查看详情", [c["id"] for c in data],
                               format_func=lambda x: next(c["name"] for c in data if c["id"] == x))
            c = ks.get_concept(sel)
            st.json(c)
            pre = ks.get_prerequisites(sel)["prerequisites"]
            st.write("**前置知识**")
            for p in pre:
                st.write(f"- [{p['relation_type']}] {p['concept'].get('name')}")
            qs_ = ks.get_concept_questions(sel)["questions"]
            st.write(f"**关联题目 ({len(qs_)})**")
            for q in qs_[:10]:
                st.write(f"- {q['stem'][:80]}")
            if c["status"] == "draft" and st.button("批准此知识点"):
                ks.approve_concept(sel)
                st.rerun()
    with tab2:
        g = ks.get_concept_graph(course_id)
        st.json({"nodes": len(g["nodes"]), "edges": len(g["edges"])})
        # 简单文本图（避免引入额外可视化依赖）
        for e in g["edges"]:
            sn = next((n["label"] for n in g["nodes"] if n["id"] == e["source"]), e["source"])
            tn = next((n["label"] for n in g["nodes"] if n["id"] == e["target"]), e["target"])
            st.write(f"`{sn}` —[{e['relation_type']}]→ `{tn}`")
    with tab3:
        target = st.selectbox("目标知识点",
                              [c["id"] for c in ks.list_concepts(course_id=course_id)["concepts"]],
                              format_func=lambda x: next(
                                  (c["name"] for c in ks.list_concepts(course_id=course_id)["concepts"]
                                   if c["id"] == x), x))
        if st.button("生成学习路径"):
            path = ks.get_learning_path(course_id, target)["path"]
            for i, p in enumerate(path, 1):
                st.write(f"{i}. {p['name']} ({p['status']})")


def page_questions(course_id):
    st.header("真题分析")
    freq = ks.calculate_exam_frequency(course_id)["exam_frequency"]
    st.subheader("历年考频（基于当前题库统计）")
    if freq:
        st.dataframe([{"知识点": f["concept_name"], "总次数": f["total_count"],
                       "按年份": json.dumps(f["by_year"], ensure_ascii=False)}
                      for f in freq], width="stretch")
    else:
        st.info("暂无题目-知识点关联数据")

    qs_ = ks.list_questions(course_id=course_id)["questions"]
    st.subheader(f"题目列表 ({len(qs_)})")
    for q in qs_:
        with st.expander(f"[{q['status']}] {q['stem'][:70]}"):
            st.write(f"类型: {q['qtype']}  年份: {q['year'] or '-'}")
            if q["options"]:
                for i, o in enumerate(q["options"]):
                    st.write(f"  {chr(65+i)}. {o}")
            st.write(f"**答案**: {q['answer'] or '(未填写)'}")
            if q["explanation"]:
                st.write(f"**解析**: {q['explanation']}")
            if st.button("查找相似题", key=f"sim_{q['id']}"):
                st.json(rs.search_similar_questions(question_id=q["id"], top_k=5))


def page_learning(course_id):
    st.header("学习中心")
    user_id = st.text_input("用户ID", value=config.DEFAULT_USER)
    concepts = ks.list_concepts(course_id=course_id, status="approved")["concepts"]
    if not concepts:
        concepts = ks.list_concepts(course_id=course_id)["concepts"]
    if not concepts:
        st.warning("本课程暂无知识点")
        return
    target = st.selectbox("目标知识点", [c["id"] for c in concepts],
                          format_func=lambda x: next(c["name"] for c in concepts if c["id"] == x))

    if st.button("获取下一步学习建议"):
        st.json(ls.get_next_learning_step(target, user_id))

    tab1, tab2, tab3, tab4 = st.tabs(["讲解", "练习", "进度", "复习计划"])
    with tab1:
        if st.button("生成讲解"):
            r = ls.generate_lesson(target, user_id)
            st.markdown(r["lesson"])
    with tab2:
        if st.button("生成练习"):
            p = ls.generate_practice(target, count=3, user_id=user_id)
            if not p["questions"]:
                st.info("暂无可用练习题，请先关联题目。")
            for q in p["questions"]:
                st.write(f"**{q['id'][:12]}** {q['stem']}")
                for i, o in enumerate(q["options"]):
                    st.write(f"  {chr(65+i)}. {o}")
                ans = st.text_input("你的答案", key=f"ans_{q['id']}")
                if st.button("提交", key=f"sub_{q['id']}") and ans:
                    st.json(ls.submit_answer(q["id"], ans, user_id, target))
                    st.rerun()
    with tab3:
        st.json(ls.get_learning_progress(user_id, course_id))
    with tab4:
        st.json(ls.generate_revision_plan(user_id, course_id))
        st.subheader("期末总结")
        st.json(ls.generate_exam_summary(course_id, user_id))


def main():
    st.sidebar.title("StudySystem")
    page = st.sidebar.radio("导航", PAGES)
    course_id = _course_selector()
    if course_id is None:
        return
    if page == "首页":
        page_home(course_id)
    elif page == "资料管理":
        page_docs(course_id)
    elif page == "知识体系":
        page_knowledge(course_id)
    elif page == "真题分析":
        page_questions(course_id)
    elif page == "学习中心":
        page_learning(course_id)


if __name__ == "__main__":
    main()
