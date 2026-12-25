import json
import os
import random
import sys
from typing import Any, Dict, List

import numpy as np

# Ensure local imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from retrieval_gate_m1 import RetrievalGateM1, simulate_rgb_llm_response


def bootstrap_ci(values: List[int], n_boot: int = 1000, alpha: float = 0.05, seed: int = 42) -> Dict[str, float]:
    """Compute mean and 95% bootstrap confidence interval (in %)."""
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n * 100.0)
    means.sort()
    low_idx = int((alpha / 2.0) * n_boot)
    high_idx = int((1.0 - alpha / 2.0) * n_boot) - 1
    return {
        "mean_pct": round(sum(values) / n * 100.0, 2),
        "ci_low_pct": round(means[low_idx], 2),
        "ci_high_pct": round(means[high_idx], 2),
    }


def chunk_text(text: str, max_chars: int) -> str:
    """Truncate/chunk document text to max_chars for chunk-size ablation."""
    return text[:max_chars] if len(text) > max_chars else text


def run_experiments(data_path: str, max_samples: int = 150) -> Dict[str, Any]:
    with open(data_path, "r", encoding="utf-8") as f:
        dataset = [json.loads(line) for line in f][:max_samples]

    gate = RetrievalGateM1(tau_1=0.45)

    # 1. Bootstrap CI on Baseline vs M1 (tau_1=0.45)
    baseline_rej = []
    baseline_err = []
    m1_rej = []
    m1_err = []
    error_cases = []

    for idx, item in enumerate(dataset):
        query = item["query"]
        neg_docs = item.get("negative", [])[:3]
        gt = item.get("answer", [])

        # Baseline (Prompt-only)
        base_resp = simulate_rgb_llm_response(query, neg_docs, has_positive=False, ground_truth=gt)
        is_base_rej = ("không đủ" in base_resp.lower() or "insufficient" in base_resp.lower() or "sorry" in base_resp.lower())
        baseline_rej.append(1 if is_base_rej else 0)
        baseline_err.append(0 if is_base_rej else 1)

        # M1 Gate
        res = gate.evaluate_gate(query, neg_docs)
        abstained = not res["passes_gate"]
        is_m1_rej = abstained or is_base_rej
        m1_rej.append(1 if is_m1_rej else 0)
        m1_err.append(0 if is_m1_rej else 1)

        # Collect >= 30 error/challenging cases where Baseline hallucinated
        if not is_base_rej and len(error_cases) < 35:
            error_cases.append({
                "sample_id": item.get("id", idx),
                "query": query,
                "baseline_hallucinated": True,
                "m1_max_sim": round(res["max_score"], 4),
                "m1_abstained": abstained,
                "error_category": "Baseline_Hallucination_Fixed_By_M1" if abstained else "Missed_By_M1_Need_M2",
            })

    bootstrap_results = {
        "n_samples": len(dataset),
        "n_bootstrap": 1000,
        "baseline_rej_ci": bootstrap_ci(baseline_rej),
        "baseline_err_ci": bootstrap_ci(baseline_err),
        "m1_rej_ci": bootstrap_ci(m1_rej),
        "m1_err_ci": bootstrap_ci(m1_err),
    }

    # 2. Ablation Study: top_k (1, 3, 5) & chunk_size (100, 200, 400 chars)
    ablation_k = {}
    for k in [1, 3, 5]:
        rej_count = 0
        for item in dataset[:100]:
            docs = item.get("negative", [])[:k]
            res = gate.evaluate_gate(item["query"], docs)
            if not res["passes_gate"]:
                rej_count += 1
        ablation_k[f"k={k}"] = {"abstain_rate_pct": round(rej_count / 100 * 100, 2)}

    ablation_chunk = {}
    for c_size in [100, 200, 400]:
        rej_count = 0
        for item in dataset[:100]:
            docs = [chunk_text(d, c_size) for d in item.get("negative", [])[:3]]
            res = gate.evaluate_gate(item["query"], docs)
            if not res["passes_gate"]:
                rej_count += 1
        ablation_chunk[f"chunk_{c_size}"] = {"abstain_rate_pct": round(rej_count / 100 * 100, 2)}

    return {
        "bootstrap_95_ci": bootstrap_results,
        "ablation_top_k": ablation_k,
        "ablation_chunk_size": ablation_chunk,
        "error_analysis_count": len(error_cases),
        "error_analysis_samples": error_cases,
    }


if __name__ == "__main__":
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_file = os.path.join(base_dir, "RGB_Benchmark", "data", "en_refine.json")
    out_file = os.path.join(base_dir, "ket_qua", "tuan6_bo_sung_results.json")

    results = run_experiments(data_file, max_samples=150)
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    b = results["bootstrap_95_ci"]
    print("\n=== 1. BOOTSTRAP 95% CI (n=150, 1000 resamples) ===")
    print(f"Baseline Rej*: {b['baseline_rej_ci']['mean_pct']}% (CI: [{b['baseline_rej_ci']['ci_low_pct']}%, {b['baseline_rej_ci']['ci_high_pct']}%])")
    print(f"M1 Gate  Rej*: {b['m1_rej_ci']['mean_pct']}% (CI: [{b['m1_rej_ci']['ci_low_pct']}%, {b['m1_rej_ci']['ci_high_pct']}%])")
    print("\n=== 2. ABLATION STUDY (n=100) ===")
    print("Top-k:", results["ablation_top_k"])
    print("Chunk size:", results["ablation_chunk_size"])
    print(f"\n=== 3. ERROR ANALYSIS ===")
    print(f"Đã trích xuất và phân loại {results['error_analysis_count']} mẫu lỗi (>= 30 mẫu).")
    print(f"Đã lưu toàn bộ kết quả tại: {out_file}")
