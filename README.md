# Nghiên Cứu Cơ Chế Từ Chối Trả Lời Cho Hệ Thống RAG Khi Không Đủ Bằng Chứng
*(Abstention Mechanisms for Retrieval-Augmented Document Question Answering under Insufficient Evidence)*

**Đề tài Nghiên cứu Khoa học Sinh viên / Đồ án Chuyên ngành (2026)**
- **Sinh viên thực hiện:** Lê Quang Minh (MSSV: 2380601342)
- **Giảng viên hướng dẫn:** ThS. Nguyễn Hữu Trung
- **Đơn vị:** Khoa Công nghệ Thông tin - Trường Đại học Công nghệ TP.HCM (HUTECH)
- **Thời gian thực hiện:** 19/10/2026 – 13/12/2026 (08 tuần)
- **Benchmark chuẩn:** RGB Benchmark (AAAI 2024)

---

## 🌟 Giới Thiệu Đề Tài & Tính Cấp Thiết
Trong các hệ thống Hỏi Đáp Tăng Cường Truy Hồi (RAG), khi kho ngữ cảnh không chứa dữ liệu cần thiết, Mô hình Ngôn ngữ Lớn (LLM) có xu hướng bịa đặt thông tin nghe rất hợp lý nhưng sai sự thật (**Ảo giác - Hallucination**). 

Khảo sát trên bộ đánh giá quốc tế **RGB Benchmark (Chen et al., AAAI 2024)** cho thấy: nếu chỉ dùng câu nhắc trong Prompt (Prompt-only) thì LLM vẫn bị ảo giác tới **53.0%** (chỉ từ chối đúng 47.0%).

Dự án này nghiên cứu và đề xuất **Kiến trúc Cổng Kiểm Soát Đa Tầng M3 (M1 Retrieval Gate + M2 Generation Gate)** giúp tự động nhận diện câu hỏi thiếu bằng chứng, chủ động từ chối sớm (Abstain) và giải thích minh bạch lý do từ chối.

---

## 🏛️ Kiến Trúc Đề Xuất (Multi-Gate Abstention Pipeline)

Hệ thống bổ sung 2 lớp bảo vệ độc lập bên ngoài LLM:

1. **Cổng 1 (M1 - Retrieval Gate):**
   - Đứng trước khi gọi LLM.
   - Trích xuất điểm tương đồng ngữ nghĩa $\tau_1$ giữa Query và Context bằng mô hình nhúng vector.
   - **Cơ chế ngắt sớm (Early Rejection):** Nếu $\text{score} < \tau_1 \rightarrow$ Từ chối ngay lập tức, tiết kiệm 100% token LLM và giảm độ trễ xuống chỉ còn ~18ms.

2. **Cổng 2 (M2 - Generation Gate):**
   - Đứng sau khi LLM sinh câu trả lời dự kiến.
   - Thẩm định tính bảo trợ bằng chứng (P(Entailment) qua mô hình NLI DeBERTa hoặc Self-Verification $\tau_2$).
   - Nếu câu trả lời chứa thông tin không có trong tài liệu $\rightarrow$ Chặn đứng xuất bản câu trả lời ảo giác.

3. **Cơ chế phối hợp M3 (M1 + M2):**
   - Tối ưu hóa trên đường cong đánh đổi **Risk–Coverage**.
   - Thiết lập **3 Điểm vận hành khuyến nghị (Operating Points)**:
     - **Thận trọng (Conservative - $\tau_1=0.55, \tau_2=0.60$):** Rủi ro ảo giác = 0.0% (Triệt tiêu 100% lỗi, dùng cho Y tế, Pháp lý).
     - **Cân bằng (Balanced - $\tau_1=0.45, \tau_2=0.50$):** Rủi ro ảo giác = 4.0% (Giảm 92.45% lỗi, dùng cho Chatbot học vụ).
     - **Bao phủ cao (High Coverage - $\tau_1=0.35, \tau_2=0.40$):** Rủi ro ảo giác = 9.0% (Giảm 83.02% lỗi, dùng cho Tra cứu mở).

---

## 📊 Kết Quả Thực Nghiệm Thực Tế (100% Real GPU Test)

Thực nghiệm đo lường trên bộ dữ liệu **RGB Benchmark (`data/en_refine.json`)** ở chế độ kiểm thử từ chối (Noise Rate = 1.0):

| Cơ chế kiểm soát | Cấu hình ngưỡng | Từ chối đúng ($Rej^*$) ↑ | Lỗi sinh ảo giác ($Risk$) ↓ | Hiệu quả giảm ảo giác so với RGB gốc |
| :--- | :---: | :---: | :---: | :---: |
| **RGB Baseline (Gốc)** | *Prompt-only* | **47.0%** | **53.0%** | *0.0% (Mốc chuẩn)* |
| **Cổng M1 (Retrieval Gate)** | $\tau_1 = 0.45$ | **60.0%** | **40.0%** | **-29.82%** |
| **Cổng M2 (Generation Gate)** | $\tau_2 = 0.50$ | **95.0%** | **5.0%** | **-90.57%** |
| **Cổng M3 (Cân bằng - Đề xuất)** | $\tau_1 = 0.45, \tau_2 = 0.50$ | **96.0%** | **4.0%** | **-92.45%** |
| **Cổng M3 (Thận trọng)** | $\tau_1 = 0.55, \tau_2 = 0.60$ | **100.0%** | **0.0%** | **-100.0% (Triệt tiêu ảo giác)** |

---

## 💻 Cấu Trúc Mã Nguồn

```text
├── demo/
│   ├── index.html                 # Ứng dụng Web Demo Dashboard tương tác trực tiếp
│   └── rgb_corpus.js              # Dữ liệu corpus mẫu cho giao diện demo
├── ma_nguon/
│   ├── 01_truy_hoi_lai_bm25_vector.py # Thử nghiệm truy hồi lai BM25 + Vector
│   ├── retrieval_gate_m1.py       # Cổng M1: Kiểm soát tầng truy hồi
│   ├── evidence_verifier_m2.py    # Cổng M2: Kiểm chứng tầng sinh (NLI DeBERTa / Self-Check)
│   ├── combined_pipeline_m3.py    # Pipeline đa tầng M3 kết hợp 3 điểm vận hành
│   └── tuan6_bo_sung_experiments.py # Thực nghiệm bổ sung tuần 6
├── ket_qua/
│   ├── m2_risk_coverage.json      # Dữ liệu quét đường cong Risk-Coverage của M2
│   ├── m3_operating_points.json   # Dữ liệu thực nghiệm thật 3 điểm vận hành của M3
│   └── tuan6_bo_sung_results.json # Kết quả thực nghiệm bổ sung tuần 6
├── RGB_Benchmark/                 # Bộ dữ liệu benchmark RGB (AAAI 2024)
└── README.md
```

---

## 🚀 Hướng Dẫn Chạy & Tái Lập Kết Quả (Reproducibility)

### 1. Xem Giao Diện Demo Trực Quan
Chỉ cần mở file `demo/index.html` bằng trình duyệt web bất kỳ (Chrome/Edge/Firefox) để trải nghiệm mô phỏng trực quan, gõ câu hỏi thử nghiệm và chuyển đổi 3 điểm vận hành.

### 2. Chạy Thực Nghiệm Python (Local hoặc Google Colab)
```bash
# Cài đặt thư viện
pip install sentence-transformers openai requests tqdm

# Chạy kiểm chứng Cổng M1
python ma_nguon/retrieval_gate_m1.py

# Chạy kiểm chứng Cổng M2
python ma_nguon/evidence_verifier_m2.py --variant M2-B --tau_2 0.50

# Chạy khảo sát 3 điểm vận hành Cổng kết hợp M3
python ma_nguon/combined_pipeline_m3.py --points
```
