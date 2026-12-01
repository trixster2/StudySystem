"""MCP 工具的 Pydantic 输入/输出结构。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


# ---------- 通用 ----------
class OkResult(BaseModel):
    ok: bool = True
    data: Any = None
    message: str = ""


# ---------- 蒸馏层 ----------
class ImportDocumentIn(BaseModel):
    course_id: str
    file_path: str = Field(description="要导入的文件绝对路径（服务端可访问）")
    title: str = ""


class ParseDocumentIn(BaseModel):
    document_id: str


class ExtractDraftIn(BaseModel):
    document_id: str
    kind: Literal["concepts", "formulas", "examples", "questions", "answers"] = "concepts"


class ValidateItemsIn(BaseModel):
    items: list[dict[str, Any]]
    kind: Literal["concept", "question"] = "concept"


# ---------- RAG 层 ----------
class SearchIn(BaseModel):
    query: str
    course_id: str = ""
    top_k: int = 10
    document_id: str = ""


class ChunkRangeIn(BaseModel):
    document_id: str
    start_chunk_index: int
    end_chunk_index: int | None = None


class EvidenceTraceIn(BaseModel):
    subject_type: Literal["concept", "question"]
    subject_id: str


class SimilarQuestionsIn(BaseModel):
    question_id: str = ""
    stem: str = ""
    course_id: str = ""
    top_k: int = 10


# ---------- 知识层 ----------
class ConceptIn(BaseModel):
    course_id: str
    name: str
    aliases: list[str] = []
    definition: str = ""
    explanation: str = ""
    difficulty: int = Field(default=3, ge=1, le=5)
    status: Literal["draft", "approved"] = "draft"
    source_type: Literal["manual", "ai_extracted", "human_reviewed"] = "manual"


class ConceptUpdateIn(BaseModel):
    concept_id: str
    name: str | None = None
    aliases: list[str] | None = None
    definition: str | None = None
    explanation: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)


class RelationIn(BaseModel):
    course_id: str
    source_type: Literal["concept", "question"]
    source_id: str
    target_type: Literal["concept", "question"]
    target_id: str
    relation_type: Literal[
        "prerequisite_required",
        "prerequisite_recommended",
        "related",
        "tested_by",
        "similar_to",
        "derived_from",
    ]
    evidence: str = ""
    source: Literal["manual", "ai_extracted", "human_reviewed"] = "manual"


class QuestionIn(BaseModel):
    course_id: str
    qtype: Literal["choice", "fill", "calc", "essay"] = "choice"
    stem: str
    options: list[str] = []
    answer: str = ""
    explanation: str = ""
    year: str = ""
    source_document_id: str = ""
    status: Literal["draft", "approved"] = "draft"


class ConceptQuestionsIn(BaseModel):
    concept_id: str
    top_k: int = 20


# ---------- 学习层 ----------
class DiagnoseIn(BaseModel):
    concept_id: str
    user_id: str = ""


class PracticeIn(BaseModel):
    concept_id: str
    count: int = 5
    user_id: str = ""


class SubmitAnswerIn(BaseModel):
    question_id: str
    answer: str
    user_id: str = ""
    concept_id: str = ""


class LearningQueryIn(BaseModel):
    concept_id: str = ""
    user_id: str = ""
    top_k: int = 10
