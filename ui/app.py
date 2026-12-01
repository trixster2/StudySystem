"""StudySystem 调试台（只读）。

定位：开发/调试用的只读控制台，不承载学习逻辑。
交互层 = MCP；Agent 通过 study-distill / study-rag / study-graph 完成业务操作。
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
from core.services import graph_service as gs
from core.services import rag_service as rs

init_db()
config.ensure_dirs()

st.set_page_config(page_title="StudySystem 调试台", page_icon="🔧", layout="wide")


def _course_selector():
    courses = ds.list_courses()
    if not courses:
        st.warning("暂无课程")
        return None
    names = {c["name"]: c["id"] for c in courses}
    sel = st.selectbox("当前课程", list(names.keys()), key="course_sel")
    return names[sel]


def main():
    st.sidebar.title("StudySystem 调试台")
    page = st.sidebar.radio("页面", ["总览", "文档", "检索", "知识图谱", "题目"])
    course_id = _course_selector()
    if course_id is None:
        return

    if page == "总览":
        st.title("StudySystem")
        ov = ds.overview(course_id)
        cols = st.columns(4)
        cols[0].metric("文档数", ov["documents"])
        cols[1].metric("知识点数", ov["concepts"])
        cols[2].metric("题目数", ov["questions"])
        cols[3].metric("课程数", ov["courses"])
        st.caption("交互层 = MCP（study-distill / study-rag / study-graph）。"
                   "本页面仅只读调试。")

    elif page == "文档":
        st.header("文档")
        docs = ds.list_documents(course_id)
        for d in docs:
            with st.expander(f"[{d['doc_type']}] {d['title']} · {d['file_type']} · "
                             f"{d['status']} · {d['page_count']}页"):
                st.json({k: v for k, v in d.items() if k != "parse_error"})
                if d["parse_error"]:
                    st.error(d["parse_error"])
                if st.button("解析", key=f"p_{d['id']}"):
                    st.json(ds.parse_document(d["id"]))
                if st.button("索引", key=f"i_{d['id']}"):
                    st.json(rs.index_document(d["id"]))

    elif page == "检索":
        st.header("检索调试")
        q = st.text_input("查询", value="欧姆定律")
        dtype = st.selectbox("doc_type", ["", "courseware", "exam", "homework",
                                          "textbook", "lecture", "note", "formula",
                                          "other"], format_func=lambda x: x or "全部")
        if st.button("search_chunks"):
            st.json(rs.search_chunks(q, course_id=course_id, doc_type=dtype, top_k=5))

    elif page == "知识图谱":
        st.header("知识图谱")
        g = gs.get_concept_graph(course_id, include_questions=True)
        st.write(f"节点 {len(g['nodes'])} / 边 {len(g['edges'])}")

        # Graphviz 可视化：层级边实线、前置边蓝色、题目边灰色
        lines = ["digraph G {", "  rankdir=LR;", "  node [shape=box, fontsize=10];"]
        for n in g["nodes"]:
            if n["type"] == "question":
                lines.append(f'  "{n["id"]}" [label="{n["label"]}", shape=ellipse, color=gray];')
            else:
                lines.append(f'  "{n["id"]}" [label="{n["label"]}"];')
        for e in g["edges"]:
            color = {"prerequisite_required": "blue",
                     "prerequisite_recommended": "lightblue",
                     "tested_by": "green", "illustrates": "green",
                     "similar_to": "orange"}.get(e["relation_type"], "black")
            style = "dashed" if "prerequisite" in e["relation_type"] else "solid"
            lines.append(f'  "{e["source"]}" -> "{e["target"]}" '
                         f'[label="{e["relation_type"]}", color={color}, style={style}];')
        lines.append("}")
        st.graphviz_chart("\n".join(lines))

        st.subheader("前置链（做题补前置）")
        qs_ = gs.list_questions(course_id=course_id)["questions"]
        if qs_:
            qsel = st.selectbox("选择题目", qs_,
                                format_func=lambda q: f"[{q['qtype']}] {q['stem'][:50]}",
                                key="chain_q")
            if st.button("查看前置链"):
                chain = gs.get_prerequisite_chain("question", qsel["id"])
                st.write(f"目标: {[t['name'] for t in chain['targets']]} · "
                         f"前置 {chain['count']} 个（拓扑序）")
                for i, c in enumerate(chain["prerequisites"], 1):
                    st.markdown(f"**{i}. {c['name']}** (depth={c['depth']})")
                    if c["definition"]:
                        st.caption(c["definition"][:200])
        else:
            st.caption("该课程暂无题目")

        with st.expander("原始边列表"):
            for e in g["edges"]:
                sn = next((n["label"] for n in g["nodes"] if n["id"] == e["source"]), e["source"])
                tn = next((n["label"] for n in g["nodes"] if n["id"] == e["target"]), e["target"])
                st.write(f"`{sn}` —[{e['relation_type']}]→ `{tn}`")
        st.subheader("知识点列表")
        data = gs.list_concepts(course_id=course_id)["concepts"]
        st.dataframe([{"id": c["id"], "name": c["name"], "depth": c["depth"],
                       "status": c["status"], "parent": c["parent_id"]}
                      for c in data], width="stretch")

    elif page == "题目":
        st.header("题目")
        qs_ = gs.list_questions(course_id=course_id)["questions"]
        st.write(f"共 {len(qs_)} 题")
        for q in qs_[:50]:
            with st.expander(f"[{q['qtype']}] {q['stem'][:60]}"):
                st.write(f"答案: {q['answer']}  年份: {q['year']}")
                st.write(f"source_document: {q['source_document_id']}")
        if st.button("构建相似边"):
            st.json(gs.build_similarity_edges(course_id))


if __name__ == "__main__":
    main()
