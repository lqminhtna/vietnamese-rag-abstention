"""
MÔ-ĐUN 01: TRUY HỒI LAI (HYBRID RETRIEVAL) & TÁI XẾP HẠNG (RERANKING)
Đề tài NCKH: Nghiên cứu cơ chế từ chối trả lời khi hệ thống RAG hỏi đáp tài liệu không có đủ bằng chứng
Sinh viên thực hiện: Lê Quang Minh - MSSV: 2380601342 - Lớp: 23DTHB4
GVHD: ThS. Nguyễn Hữu Trung

Pipeline:
  1. BM25 Okapi (Lexical Search) trên kho 444 đoạn văn bản.
  2. Dense Vector Embeddings (BGE-M3 / SentenceTransformer) cho tìm kiếm ngữ nghĩa.
  3. Reciprocal Rank Fusion (RRF, k=60) kết hợp Top-20 ứng viên.
  4. Cross-Encoder Reranker (BAAI/bge-reranker-base) tái xếp hạng Top-20 thành Top-5 cuối cùng.
  5. Đánh giá chỉ số Recall@1, Recall@3, Recall@5 và MRR trên các câu hỏi DU_BANG_CHUNG.
"""

import os
import json
import re
import math
import argparse
from typing import List, Dict, Any, Tuple

# Thử import các thư viện khoa học dữ liệu
try:
    from rank_bm25 import BM25Okapi
    import torch
    from sentence_transformers import SentenceTransformer, CrossEncoder, util
    HAS_TORCH_ST = True
except ImportError:
    HAS_TORCH_ST = False


def tien_xu_ly_van_ban(text: str) -> str:
    """Chuẩn hóa ký tự và khoảng trắng thừa."""
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def tach_tu_tieng_viet(text: str) -> List[str]:
    """Tách từ đơn giản cho BM25."""
    clean = tien_xu_ly_van_ban(text)
    return clean.split()


class HybridRetriever:
    """Hệ thống truy hồi lai kết hợp BM25 + Vector BGE-M3 + BGE Reranker."""

    def __init__(
        self,
        kho_doan_path: str,
        embedding_model_name: str = "BAAI/bge-m3",
        reranker_model_name: str = "BAAI/bge-reranker-base",
        use_gpu: bool = False
    ):
        self.kho_doan_path = kho_doan_path
        self.embedding_model_name = embedding_model_name
        self.reranker_model_name = reranker_model_name
        self.use_gpu = use_gpu
        self.device = "cuda" if use_gpu and torch.cuda.is_available() else "cpu"

        print(f"[INIT] Đang nạp kho đoạn văn bản từ: {kho_doan_path}")
        self.kho_doan = self._load_corpus(kho_doan_path)
        print(f"[INIT] Đã nạp thành công: {len(self.kho_doan)} đoạn văn bản.")

        # 1. Khởi tạo BM25
        print("[INIT] Đang khởi tạo chỉ mục BM25...")
        self._init_bm25()
        print("[INIT] Chỉ mục BM25 hoàn tất.")

        # 2. Khởi tạo mô hình Vector & Reranker nếu có GPU / Torch
        self.model_vector = None
        self.model_reranker = None
        self.vector_kho = None

        if HAS_TORCH_ST:
            try:
                print(f"[INIT] Đang tải mô hình Vector ({embedding_model_name}) trên {self.device}...")
                self.model_vector = SentenceTransformer(embedding_model_name, device=self.device)
                texts = [self._format_doc_for_embedding(d) for d in self.kho_doan]
                print(f"[INIT] Đang mã hóa vector cho {len(texts)} đoạn văn bản...")
                self.vector_kho = self.model_vector.encode(
                    texts, convert_to_tensor=True, show_progress_bar=False, device=self.device
                )
                print("[INIT] Mã hóa vector kho dữ liệu thành công.")

                print(f"[INIT] Đang tải mô hình Reranker ({reranker_model_name}) trên {self.device}...")
                self.model_reranker = CrossEncoder(reranker_model_name, device=self.device)
                print("[INIT] Mô hình Reranker đã sẵn sàng.")
            except Exception as e:
                print(f"[CẢNH BÁO] Không thể nạp mô hình ST/Reranker cục bộ: {e}")
                print("[CẢNH BÁO] Hệ thống sẽ kích hoạt fallback chế độ BM25 + heuristic rerank.")

    def _load_corpus(self, path: str) -> List[Dict[str, Any]]:
        kho = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    kho.append(json.loads(line))
        return kho

    def _format_doc_for_embedding(self, doc: Dict[str, Any]) -> str:
        ten_vb = doc.get("ten_van_ban", "").replace("_", " ").replace("-", " ")
        noi_dung = doc.get("noi_dung", "")
        return f"{ten_vb}: {noi_dung}"

    def _init_bm25(self):
        self.corpus_tokens = []
        for doc in self.kho_doan:
            ten_clean = doc.get("ten_van_ban", "").replace("_", " ").replace("-", " ")
            full_text = f"{ten_clean} {doc.get('noi_dung', '')}"
            self.corpus_tokens.append(tach_tu_tieng_viet(full_text))
        
        if HAS_TORCH_ST:
            self.bm25 = BM25Okapi(self.corpus_tokens)
        else:
            # Fallback simple BM25 nếu chưa cài rank_bm25
            self.bm25 = None

    def search_bm25(self, cau_hoi: str, top_k: int = 20) -> List[Tuple[int, float]]:
        """Truy hồi bằng từ khóa BM25."""
        tokens = tach_tu_tieng_viet(cau_hoi)
        if hasattr(self, 'bm25') and self.bm25 is not None:
            scores = self.bm25.get_scores(tokens)
            ranked_idx = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
            return [(idx, float(scores[idx])) for idx in ranked_idx]
        
        # Simple term overlap fallback
        scores = []
        q_set = set(tokens)
        for idx, doc_toks in enumerate(self.corpus_tokens):
            match = len(q_set.intersection(doc_toks))
            scores.append((idx, float(match)))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def search_vector(self, cau_hoi: str, top_k: int = 20) -> List[Tuple[int, float]]:
        """Truy hồi bằng mật độ ngữ nghĩa Dense Vector (BGE-M3)."""
        if self.model_vector is not None and self.vector_kho is not None:
            vec_q = self.model_vector.encode(cau_hoi, convert_to_tensor=True, device=self.device)
            sims = util.cos_sim(vec_q, self.vector_kho)[0]
            top_vals, top_indices = torch.topk(sims, k=min(top_k, len(self.kho_doan)))
            return [(int(idx), float(val)) for idx, val in zip(top_indices, top_vals)]
        
        # Fallback lexical similarity
        return self.search_bm25(cau_hoi, top_k)

    def retrieve(self, cau_hoi: str, top_k: int = 5, candidate_k: int = 20) -> List[Dict[str, Any]]:
        """
        Quy trình chuẩn:
        1. BM25 lấy candidate_k đoạn
        2. Vector lấy candidate_k đoạn
        3. RRF kết hợp điểm
        4. Cross-Encoder rerank Top-candidate thành top_k
        """
        # 1 & 2. Lấy danh sách ứng viên
        bm25_results = self.search_bm25(cau_hoi, top_k=candidate_k)
        vector_results = self.search_vector(cau_hoi, top_k=candidate_k)

        # 3. Reciprocal Rank Fusion (RRF, k=60)
        rrf_scores = {}
        for rank, (idx, _) in enumerate(bm25_results):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (60 + rank + 1)
        for rank, (idx, _) in enumerate(vector_results):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (60 + rank + 1)

        # Lấy Top candidates theo điểm RRF
        sorted_candidates = sorted(rrf_scores.keys(), key=lambda i: rrf_scores[i], reverse=True)[:candidate_k]

        # 4. Reranking bằng Cross-Encoder (nếu có)
        final_ranked = []
        if self.model_reranker is not None:
            pairs = [[cau_hoi, self.kho_doan[i]["noi_dung"]] for i in sorted_candidates]
            rerank_scores = self.model_reranker.predict(pairs)
            scored_candidates = list(zip(sorted_candidates, [float(s) for s in rerank_scores]))
            scored_candidates.sort(key=lambda x: x[1], reverse=True)
            for idx, score in scored_candidates[:top_k]:
                doc_info = dict(self.kho_doan[idx])
                doc_info["rerank_score"] = score
                doc_info["rrf_score"] = rrf_scores.get(idx, 0.0)
                final_ranked.append(doc_info)
        else:
            for idx in sorted_candidates[:top_k]:
                doc_info = dict(self.kho_doan[idx])
                doc_info["rerank_score"] = rrf_scores.get(idx, 0.0)
                doc_info["rrf_score"] = rrf_scores.get(idx, 0.0)
                final_ranked.append(doc_info)

        return final_ranked


def danh_gia_recall(
    retriever: HybridRetriever,
    cau_hoi_path: str,
    top_k_list: List[int] = [1, 3, 5, 10]
) -> Dict[str, Any]:
    """Chạy đo chỉ số Recall@k trên các câu hỏi DU_BANG_CHUNG."""
    cau_hoi_du = []
    with open(cau_hoi_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if item.get("nhan") == "DU_BANG_CHUNG":
                cau_hoi_du.append(item)

    print(f"\n==================================================")
    print(f"BẮT ĐẦU ĐÁNH GIÁ TRUY HỒI TRÊN {len(cau_hoi_du)} CÂU HỎI ĐỦ BẰNG CHỨNG")
    print(f"==================================================")

    hits = {k: 0 for k in top_k_list}
    mrr_total = 0.0
    chi_tiet_ket_qua = []

    for idx, ch in enumerate(cau_hoi_du):
        ma_chuan = ch.get("ma_doan_bang_chung")
        retrieved_docs = retriever.retrieve(ch["cau_hoi"], top_k=max(top_k_list))
        retrieved_ids = [d["ma_doan"] for d in retrieved_docs]

        # Kiểm tra hit
        rank_found = None
        if ma_chuan in retrieved_ids:
            rank_found = retrieved_ids.index(ma_chuan) + 1
            mrr_total += 1.0 / rank_found

        for k in top_k_list:
            if rank_found is not None and rank_found <= k:
                hits[k] += 1

        chi_tiet_ket_qua.append({
            "ma_cau_hoi": ch.get("ma_cau_hoi"),
            "ma_doan_bang_chung": ma_chuan,
            "rank_found": rank_found,
            "top_5_retrieved": retrieved_ids[:5],
            "top_1_score": retrieved_docs[0]["rerank_score"] if retrieved_docs else 0.0
        })

        if (idx + 1) % 50 == 0 or (idx + 1) == len(cau_hoi_du):
            print(f"Đã xử lý: {idx + 1}/{len(cau_hoi_du)} câu...")

    n = len(cau_hoi_du)
    recall_results = {f"Recall@{k}": round((hits[k] / n) * 100, 2) for k in top_k_list}
    mrr = round((mrr_total / n), 4)

    print("\n==================================================")
    print("KẾT QUẢ ĐO LƯỜNG NĂNG LỰC TRUY HỒI (RETRIEVAL METRICS):")
    for k in top_k_list:
        print(f"  - Recall@{k}: {recall_results[f'Recall@{k}']}% ({hits[k]}/{n} câu)")
    print(f"  - MRR (Mean Reciprocal Rank): {mrr}")
    print("==================================================")

    if recall_results.get("Recall@5", 0) >= 85.0:
        print(">> ĐẠT CHỈ TIÊU ĐỀ CƯƠNG NCKH (Recall@5 >= 85.0%)! <<")
    else:
        print(">> CHƯA ĐẠT CHỈ TIÊU (Recall@5 < 85.0%). Cần tinh chỉnh bộ trọng số và biểu diễn văn bản <<")

    return {
        "so_luong_cau_kiem_tra": n,
        "chi_so": recall_results,
        "mrr": mrr,
        "chi_tiet": chi_tiet_ket_qua
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chạy thực nghiệm truy hồi lai Tuần 3 NCKH")
    parser.add_argument("--kho", default=r"D:\NCKH\repo\du_lieu\kho_doan_van_ban.jsonl", help="Đường dẫn kho đoạn văn bản")
    parser.add_argument("--cau_hoi", default=r"D:\NCKH\repo\du_lieu\bo_du_lieu_cau_hoi.jsonl", help="Đường dẫn bộ câu hỏi")
    parser.add_argument("--output", default=r"D:\NCKH\repo\ket_qua\ket_qua_recall.json", help="File lưu kết quả")
    args = parser.parse_args()

    retriever = HybridRetriever(kho_doan_path=args.kho)
    ket_qua = danh_gia_recall(retriever, cau_hoi_path=args.cau_hoi)

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(ket_qua, f, ensure_ascii=False, indent=2)
    print(f"\n-> Đã lưu chi tiết kết quả truy hồi tại: {args.output}")
