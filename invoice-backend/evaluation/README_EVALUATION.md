# Hướng Dẫn Chạy Đánh Giá Thực Nghiệm Thật (Không Giả Lập)

Thư mục `evaluation/` chứa bộ mã nguồn chạy thực nghiệm trực tiếp trên mô hình **PaddleOCR**, **Weaviate Hybrid Vector Search (BM25 + Dense Vector)** và **Gemini Multimodal RAG**, xuất ra số liệu thật (JSON/CSV) cùng 6 biểu đồ (PNG 300 DPI) đúng chuẩn định dạng luận văn.

## 1. Cấu trúc dữ liệu yêu cầu

### A. Đánh giá OCR (Hình 4.17, 4.18, 4.19, 4.20)
- **SROIE2019 (tập `test`, 20 mẫu):** Mặc định tại `D:\D\Invoice\Dataset\SROIE2019\test`, gồm:
  - `img/` (chứa ảnh hóa đơn `.jpg`/`.png`)
  - `box/` (chứa nhãn chuẩn OCR từng dòng dạng `x1,y1,x2,y2,x3,y3,x4,y4,text`)
- **FUNSD (tập `testing_data`, 20 mẫu):** Mặc định tại `D:\D\Invoice\Dataset\FUNSD\testing_data`, gồm:
  - `images/` (chứa ảnh biểu mẫu `.png`)
  - `annotations/` (chứa file `.json` nhãn chuẩn có trường `form`)

*(Nếu bạn để hai bộ dữ liệu ở thư mục khác, truyền trực tiếp qua `--sroie-dir` và `--funsd-dir`.)*

### B. Đánh giá Truy xuất Hybrid Search & Hỏi đáp RAG (Hình 4.30 & 4.31)
- Sử dụng trực tiếp 4 ảnh thật trong `D:\D\Invoice\Dataset\hoi_dap` và bộ 16 câu hỏi phân tầng **Dễ / Trung bình / Khó** + ground truth trong [`qa_ground_truth.json`](./qa_ground_truth.json):
  - `DOC-01`: `hoa_don_tieng_viet.jpg` (Hóa đơn Phúc Long — 4 câu `Q1..Q4`)
  - `DOC-02`: `hoa_don_tieng_anh.jpg` (Hóa đơn OJC Marketing — 4 câu `Q5..Q8`)
  - `DOC-03`: `bieu_mau_tieng_viet.jpg` (Hợp đồng thuê nhà — 4 câu `Q9..Q12`)
  - `DOC-04`: `bieu_mau_tieng_anh.jpg` (Báo cáo FUNSD — 4 câu `Q13..Q16`)
- Khi chấm Q&A (`--qa-runs 3`), prompt chỉ nhận Top-5 chunk truy xuất từ Weaviate + thống kê `hasItems` + ảnh chứng từ Top-1 (không rò rỉ nguyên văn `raw_text` gốc).
- **Điều kiện bắt buộc:** Docker Desktop phải đang chạy kèm Weaviate + `t2v-transformers` và `.env` có `GEMINI_API_KEY` hợp lệ.

### C. Thực nghiệm đối chứng Gemini Multimodal: Ảnh thô vs OCR thô vs OCR lọc tin cậy vs Ảnh qua OpenCV (Hình 4.32)
- Chạy trên **20 hóa đơn SROIE2019** (`sroie_entities_gt.json`) với mô hình Gemini được cố định (`--model gemini-3.1-flash-lite`) ở **2 điều kiện chất lượng ảnh**: Ảnh sạch (`Clean Scan`) và Ảnh suy giảm chất lượng (`Degraded`: nghiêng, thiếu sáng, mờ chuyển động, nhiễu và nén JPEG Q=30).
- Chạy PaddleOCR một lần (kèm đo thêm OCR Trước OpenCV vs Sau OpenCV trên ảnh suy giảm và áp dụng cổng lọc độ tin cậy 2 tầng `mean_conf >= 0.82`, `high_conf_ratio >= 0.50`, `line_conf >= 0.82`) và cache vào `outputs/sroie_ablation_ocr_cache.json`.
- Lặp 2 lượt/điều kiện cho 4 nhánh đối chứng công bằng trên cùng mô hình:
  1. `Image Only` (`build_invoice_prompt(include_ocr=False)`)
  2. `Image + Raw OCR` (gửi toàn bộ OCR thô chưa lọc)
  3. `Image + Gated OCR` (chỉ kèm OCR khi vượt cổng lọc độ tin cậy)
  4. `OpenCV Image + Gated OCR` (gửi ảnh đã qua tiền xử lý thích ứng `adaptive_preprocess_invoice` kèm OCR lọc độ tin cậy)
  Chấm điểm Exact Match cho 3 trường `store_name`, `date`, `total_amount`.

## 2. Lệnh chạy từ Terminal (PowerShell)

Mở PowerShell tại `D:\D\Invoice\invoice-backend`:

### Bước 1: Bật Weaviate (cho Hình 4.30 & 4.31)
```powershell
docker compose up -d weaviate t2v-transformers
```

### Bước 2: Chạy đánh giá OCR (Hình 4.17, 4.18, 4.19, 4.20)
```powershell
# Mặc định --capture-mode camera --lang en (mô phỏng điều kiện chụp thiếu sáng/nghiêng/bóng đổ + đối chiếu trực tiếp GT gốc SROIE/FUNSD)
.\venv\Scripts\python.exe .\evaluation\eval_ocr_benchmark.py --sroie-dir "D:\D\Invoice\Dataset\SROIE2019\test" --funsd-dir "D:\D\Invoice\Dataset\FUNSD\testing_data" --num-samples 20 --capture-mode camera --lang en

# Chạy trên ảnh scan gốc không suy giảm (kiểm chứng không làm giảm chất lượng ảnh sạch):
.\venv\Scripts\python.exe .\evaluation\eval_ocr_benchmark.py --num-samples 20 --capture-mode clean_scan --lang en
```

### Bước 3: Chạy đánh giá Hybrid Vector Search & Hỏi đáp RAG (Hình 4.30 & 4.31)
```powershell
.\venv\Scripts\python.exe .\evaluation\eval_rag_qa_benchmark.py --alpha 0.5 --mode concise --qa-runs 3 --cleanup
```
- Lần chạy sau muốn thử lại câu hỏi mà không cần OCR/Ingest lại từ đầu, thêm cờ `--skip-ingest`.
- Muốn dọn sạch dữ liệu đánh giá test (`user_id=999999`) khỏi Weaviate sau khi chạy xong, thêm cờ `--cleanup`.

### Bước 4: Chạy thực nghiệm đối chứng 4 chế độ & OpenCV (Hình 4.32)
```powershell
.\venv\Scripts\python.exe .\evaluation\eval_gemini_ocr_ablation.py --model gemini-3.1-flash-lite --num-samples 20 --runs 2 --delay 0.5
```
- Thêm `--replot` nếu chỉ muốn vẽ lại `hinh_4_32_ablation_gemini_ocr.png` từ `ablation_sroie_metrics.json`. Thêm `--reset-checkpoint` nếu muốn chạy mới hoàn toàn cả 4 nhánh.

### Hoặc chạy gộp OCR + RAG Q&A trong 1 lệnh:
```powershell
.\venv\Scripts\python.exe .\evaluation\run_all_evaluations.py --only all
```

## 3. Danh sách file kết quả xuất ra (`evaluation/outputs/`)

| File đầu ra | Nội dung |
| :--- | :--- |
| `hinh_4_17_wer_summary.png` | **Hình 4.17:** So sánh WER (%) trước & sau tiền xử lý (Format Hình 1) |
| `hinh_4_18_accuracy_summary.png` | **Hình 4.18:** So sánh Độ chính xác (%) trước & sau tiền xử lý (Format Hình 1) |
| `hinh_4_19_wer_per_sample.png` | **Hình 4.19:** WER trên từng mẫu SROIE_01..20 & FUNSD_01..20 (Format Hình 2) |
| `hinh_4_20_accuracy_per_sample.png` | **Hình 4.20:** Độ chính xác trên từng mẫu SROIE_01..20 & FUNSD_01..20 (Format Hình 2) |
| `hinh_4_30_retrieval_pk_rk.png` | **Hình 4.30:** Precision@K & Recall@K Hybrid Search Weaviate (Format Hình 3) |
| `hinh_4_31_qa_em_f1.png` | **Hình 4.31:** Exact Match & F1-score theo Q1..Q16 phân tầng Dễ/TB/Khó (Format Hình 4) |
| `hinh_4_32_ablation_gemini_ocr.png` | **Hình 4.32:** Đối chứng 4 chế độ Gemini trên SROIE (`Image Only` vs `Raw OCR` vs `Gated OCR` vs `OpenCV Image + Gated OCR`) |
| `ocr_metrics.json`, `ocr_per_sample.csv` | Số liệu thô + S/D/I/C/N chi tiết cho từng ảnh OCR |
| `retrieval_metrics.json`, `rag_qa_metrics.json`, `qa_details.csv` | Số liệu P@K, R@K, MRR, EM, F1, Latency thật cho từng câu hỏi |
| `ablation_sroie_metrics.json`, `ablation_sroie_per_sample.csv`, `sroie_ablation_ocr_cache.json` | Số liệu đối chứng 4 chế độ Gemini (`gemini-3.1-flash-lite`), OCR Trước/Sau OpenCV & cache |
