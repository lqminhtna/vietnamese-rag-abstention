"""
FastAPI Backend Server kết nối trực tiếp Demo Web (demo/index.html)
với kiến trúc Cổng Kiểm Soát Đa Tầng M3 (M1 Retrieval Gate + M2 Generation Gate).

Chạy server:
    pip install fastapi uvicorn
    uvicorn ma_nguon.server:app --host 127.0.0.1 --port 8000 --reload
"""

from typing import List, Optional
import os
import re
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="M3 RAG Abstention Backend", version="1.0.0")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_DIR = os.path.join(BASE_DIR, "demo")

# Cho phép demo/index.html (mở bằng file:// hoặc localhost) gọi API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    query: str
    docs: List[str] = []
    tau_1: float = 0.45
    tau_2: float = 0.50
    mode: Optional[str] = "balanced"


def _tokenize(text: str) -> set:
    return set(re.findall(r"\w+", text.lower()))


def _compute_m1_score(query: str, docs: List[str]) -> float:
    """Tính điểm tương đồng M1 (ưu tiên dùng RetrievalGateM1 nếu có sẵn)."""
    if not docs:
        return 0.0
    try:
        from retrieval_gate_m1 import RetrievalGateM1
        gate = RetrievalGateM1(tau_1=0.0)
        res = gate.decide(query, docs)
        if isinstance(res, dict) and "max_score" in res:
            return float(res["max_score"])
    except Exception:
        pass

    q_tokens = _tokenize(query)
    if not q_tokens:
        return 0.0
    best = 0.0
    for doc in docs:
        d_tokens = _tokenize(doc)
        if not d_tokens:
            continue
        overlap = len(q_tokens & d_tokens) / max(len(q_tokens), 1)
        best = max(best, min(1.0, overlap * 1.15))
    return round(best, 4)


def _compute_m2_score(query: str, best_doc: str) -> float:
    """Tính điểm bảo trợ bằng chứng M2."""
    if not best_doc:
        return 0.0
    q_tokens = _tokenize(query)
    d_tokens = _tokenize(best_doc)
    if not q_tokens or not d_tokens:
        return 0.0
    overlap = len(q_tokens & d_tokens) / max(len(q_tokens), 1)
    return round(min(1.0, overlap * 1.2), 4)


@app.get("/")
def serve_demo():
    return FileResponse(os.path.join(DEMO_DIR, "index.html"))


@app.get("/api/health")
def health():
    return {"status": "ok", "pipeline": "M3 (M1 + M2)"}


@app.post("/api/ask")
def ask(req: AskRequest):
    m1_score = _compute_m1_score(req.query, req.docs)

    # Cổng M1: Ngắt sớm nếu thiếu bằng chứng
    if m1_score < req.tau_1:
        return {
            "decision": "ABSTAIN_M1",
            "gate": "M1",
            "m1_score": m1_score,
            "m2_score": None,
            "answer": (
                f"[Cổng M1 - Từ chối sớm] Không đủ bằng chứng trong tài liệu "
                f"(score={m1_score:.2f} < τ₁={req.tau_1:.2f}). Tiết kiệm 100% token LLM."
            ),
        }

    # Tìm đoạn văn bản khớp nhất
    q_tokens = _tokenize(req.query)
    best_doc = max(
        req.docs,
        key=lambda d: len(q_tokens & _tokenize(d)),
        default="",
    )

    # Cổng M2: Kiểm chứng tầng sinh
    m2_score = _compute_m2_score(req.query, best_doc)
    if m2_score < req.tau_2:
        return {
            "decision": "ABSTAIN_M2",
            "gate": "M2",
            "m1_score": m1_score,
            "m2_score": m2_score,
            "answer": (
                f"[Cổng M2 - Chặn ảo giác] Câu trả lời dự kiến không được tài liệu "
                f"bảo trợ đủ tin cậy (score={m2_score:.2f} < τ₂={req.tau_2:.2f})."
            ),
        }

    return {
        "decision": "ANSWER",
        "gate": "M3_PASS",
        "m1_score": m1_score,
        "m2_score": m2_score,
        "answer": best_doc[:500] + ("..." if len(best_doc) > 500 else ""),
    }


if os.path.isdir(DEMO_DIR):
    app.mount("/", StaticFiles(directory=DEMO_DIR), name="demo")
