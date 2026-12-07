from adaptive_pipeline import adaptive_preprocess_invoice
import os
# Các cờ môi trường để tắt PIR và oneDNN tránh xung đột lõi
os.environ["FLAGS_enable_pir_api"] = "0"
os.environ["FLAGS_enable_pir_in_executor"] = "0"
os.environ["FLAGS_use_mkldnn"] = "0"
os.environ["FLAGS_enable_new_ir_in_executor"] = "0"
os.environ["FLAGS_use_onednn"] = "0"
os.environ["PADDLE_USE_PIR"] = "0"
os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"

from paddleocr import PaddleOCR
import numpy as np
import cv2
from PIL import Image, ImageOps
import io

# Tạo biến toàn cục rỗng, chỉ load model khi thực sự cần
ocr_model = None

def _group_boxes_to_lines(ocr_boxes: list) -> str:
    """Ráp các hộp chữ OCR thành từng dòng ngang theo tọa độ dọc thích ứng (top -> bottom, left -> right)."""
    if not ocr_boxes:
        return ""

    sorted_boxes = sorted(ocr_boxes, key=lambda b: b["center_y"])
    grouped_lines = []
    for box in sorted_boxes:
        if not grouped_lines:
            grouped_lines.append([box])
            continue
        last_line = grouped_lines[-1]
        avg_y = sum(b["center_y"] for b in last_line) / len(last_line)
        avg_h = sum(b.get("height", 20.0) for b in last_line) / len(last_line)
        y_tol = max(12.0, 0.5 * avg_h)
        if abs(box["center_y"] - avg_y) <= y_tol:
            last_line.append(box)
        else:
            grouped_lines.append([box])

    line_strings = []
    for line_group in grouped_lines:
        line_group.sort(key=lambda b: b["min_x"])
        line_strings.append("  ".join(b["text"] for b in line_group))
    return "\n".join(line_strings).strip()


def extract_text_with_confidence(
    image_bytes: bytes,
    min_line_conf: float = 0.82,
    min_doc_mean_conf: float = 0.82,
    min_high_conf_ratio: float = 0.50,
) -> dict:
    """
    Nhận ảnh bytes, chạy tiền xử lý thích ứng + PaddleOCR và áp dụng cổng lọc độ tin cậy 2 tầng:
    - Trả về cả raw_text (phục vụ đánh chỉ mục fallback) lẫn gated_text (lọc chữ mờ/nhiễu trước khi đưa cho Gemini).
    - Nếu toàn trang bị nhiễu (mean_confidence hoặc high_conf_ratio dưới ngưỡng), gate_passed=False để Gemini đọc trực tiếp từ ảnh gốc.
    """
    global ocr_model

    if ocr_model is None:
        print("[*] Đang khởi tạo mô hình PaddleOCR (chỉ chạy 1 lần)...")
        ocr_model = PaddleOCR(use_angle_cls=True, lang='vi', enable_mkldnn=False)

    # 1. Đọc ảnh bằng PIL để tự động sửa lỗi lật ngang (EXIF) của điện thoại
    image = Image.open(io.BytesIO(image_bytes))
    image = ImageOps.exif_transpose(image)

    # 2. Chuyển sang RGB rồi sang numpy array BGR cho OpenCV
    if image.mode != 'RGB':
        image = image.convert('RGB')
    img_np = np.array(image)
    img_cv = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)

    # Tiền xử lý thích ứng thông minh (Adaptive Preprocessing)
    preprocess_meta = {}
    preprocessed_image_bytes = None
    try:
        img_cv, preprocess_meta = adaptive_preprocess_invoice(img_cv)
        actions = preprocess_meta.get("actions_taken", [])
        print(f"[DEBUG] Adaptive Preprocessing applied: {actions}")
        if any(not str(a).startswith("Skip") for a in actions):
            ok_enc, enc_buf = cv2.imencode(".jpg", img_cv, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if ok_enc:
                preprocessed_image_bytes = enc_buf.tobytes()
    except Exception as e:
        print(f"[WARN] Lỗi khi tiền xử lý thích ứng, tiếp tục dùng ảnh gốc: {e}")

    # 3. Đưa vào PaddleOCR để đọc chữ kèm điểm tự tin từng box
    result = ocr_model.ocr(img_cv, cls=True)
    print(f"[DEBUG] OCR result type: {type(result)}")
    if result:
        print(f"[DEBUG] result length: {len(result)}, result[0] type: {type(result[0]) if result[0] else 'None'}")

    ocr_boxes = []
    if result and result[0]:
        for line in result[0]:
            try:
                bbox = line[0]
                text = str(line[1][0]).strip()
                conf = float(line[1][1]) if len(line[1]) > 1 else 0.0
                if not text:
                    continue
                ys = [pt[1] for pt in bbox]
                xs = [pt[0] for pt in bbox]
                ocr_boxes.append({
                    "center_y": sum(ys) / 4.0,
                    "min_x": min(xs),
                    "height": max(1.0, max(ys) - min(ys)),
                    "text": text,
                    "conf": conf,
                })
            except Exception:
                continue

    total_boxes = len(ocr_boxes)
    mean_confidence = (sum(b["conf"] for b in ocr_boxes) / total_boxes) if total_boxes > 0 else 0.0
    high_conf_ratio = (
        sum(1 for b in ocr_boxes if b["conf"] >= 0.85) / total_boxes
        if total_boxes > 0
        else 0.0
    )

    raw_text = _group_boxes_to_lines(ocr_boxes)
    gate_passed = bool(
        total_boxes >= 3
        and mean_confidence >= min_doc_mean_conf
        and high_conf_ratio >= min_high_conf_ratio
    )
    gated_boxes = [b for b in ocr_boxes if b["conf"] >= min_line_conf] if gate_passed else []
    gated_text = _group_boxes_to_lines(gated_boxes) if gated_boxes else ""
    if not gated_text:
        gate_passed = False

    print(
        f"[DEBUG] Extracted {len(raw_text)} raw chars | mean_conf={mean_confidence:.3f}, "
        f"high_ratio={high_conf_ratio:.2f}, gate_passed={gate_passed}, gated_chars={len(gated_text)}"
    )
    return {
        "raw_text": raw_text,
        "gated_text": gated_text,
        "gate_passed": gate_passed,
        "mean_confidence": round(mean_confidence, 4),
        "high_conf_ratio": round(high_conf_ratio, 4),
        "total_boxes": total_boxes,
        "actions_taken": preprocess_meta.get("actions_taken", []),
        "preprocessed_image_bytes": preprocessed_image_bytes,
    }


def extract_text_from_image(image_bytes: bytes) -> str:
    """
    Hàm nhận dữ liệu ảnh từ API (dạng bytes) và trả về toàn văn raw_text.
    Sử dụng PaddleOCR 2.x API qua extract_text_with_confidence để tương thích ngược.
    """
    return extract_text_with_confidence(image_bytes)["raw_text"]