"""Ablation Study: Gemini Multimodal Extraction (Image Only vs Image + PaddleOCR) on Clean & Degraded SROIE2019 -> Hình 4.32."""

import os

# Must be set BEFORE importing paddleocr / paddle on Windows to avoid PIR & oneDNN crashes
os.environ["FLAGS_enable_pir_api"] = "0"
os.environ["FLAGS_enable_pir_in_executor"] = "0"
os.environ["FLAGS_use_mkldnn"] = "0"
os.environ["FLAGS_enable_new_ir_in_executor"] = "0"
os.environ["FLAGS_use_onednn"] = "0"
os.environ["PADDLE_USE_PIR"] = "0"
os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"

import argparse
import csv
import datetime as dt_mod
import io
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from adaptive_pipeline import adaptive_preprocess_invoice
from evaluation.eval_ocr_benchmark import load_image_bgr_exif, parse_sroie_gt_file, run_paddleocr_on_bgr
from evaluation.metrics_utils import compute_token_f1, compute_wer_accuracy
from evaluation.plot_charts import plot_hinh_4_32_ablation_gemini_ocr
from invoice_normalizer import build_invoice_prompt


def build_opencv_restored_jpeg(image_bytes: bytes, jpeg_quality: int = 92) -> Tuple[bytes, bool, List[str]]:
    """Apply adaptive OpenCV preprocessing and return (jpeg_bytes, was_modified, actions_taken)."""
    image = Image.open(io.BytesIO(image_bytes))
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    img_cv = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    out_cv, meta = adaptive_preprocess_invoice(img_cv)
    actions = list(meta.get("actions_taken", []))
    changed = any(not str(a).startswith("Skip") for a in actions)
    if not changed:
        return image_bytes, False, actions

    ok, enc = cv2.imencode(".jpg", out_cv, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        raise RuntimeError("Không thể mã hóa ảnh JPEG sau tiền xử lý OpenCV.")
    return enc.tobytes(), True, actions


def simulate_harsh_degradation(img_bgr: np.ndarray, sample_idx: int) -> Tuple[bytes, dict]:
    """
    Create deterministic degraded handheld capture (0.60x downscale, skew, uneven shadow,
    directional motion blur, Gaussian sensor noise, and JPEG Q=30 compression) to stress OCR.
    """
    rng = np.random.default_rng(3030 + sample_idx)

    # 1. Downscale to reduce fine stroke sharpness
    h0, w0 = img_bgr.shape[:2]
    target_w = max(380, int(round(w0 * 0.60)))
    scale = target_w / float(max(1, w0))
    target_h = max(300, int(round(h0 * scale)))
    resized = cv2.resize(img_bgr, (target_w, target_h), interpolation=cv2.INTER_AREA)

    # 2. Dark desk border + rotation skew
    pad = 20
    desk_color = (28, 30, 34)
    bordered = cv2.copyMakeBorder(
        resized, pad, pad, pad, pad, borderType=cv2.BORDER_CONSTANT, value=desk_color
    )
    sign = 1.0 if (sample_idx % 2 == 0) else -1.0
    skew_deg = float(sign * rng.uniform(7.5, 11.0))
    h, w = bordered.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    M = cv2.getRotationMatrix2D((cx, cy), skew_deg, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw = int((h * sin) + (w * cos))
    nh = int((h * cos) + (w * sin))
    M[0, 2] += (nw / 2.0) - cx
    M[1, 2] += (nh / 2.0) - cy
    rotated = cv2.warpAffine(
        bordered,
        M,
        (nw, nh),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=desk_color,
    )

    # 3. Uneven low-light shadow gradient + gamma darken
    rh, rw = rotated.shape[:2]
    axis_angle = float(rng.uniform(0.0, np.pi))
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    proj = (xx / max(1.0, rw - 1.0)) * np.cos(axis_angle) + (yy / max(1.0, rh - 1.0)) * np.sin(axis_angle)
    p_min, p_max = float(np.min(proj)), float(np.max(proj))
    norm_proj = (proj - p_min) / max(1e-5, p_max - p_min)

    low_gain = float(rng.uniform(0.17, 0.22))
    high_gain = float(rng.uniform(0.44, 0.50))
    illum = (low_gain + (high_gain - low_gain) * norm_proj)[:, :, None]

    img_f = rotated.astype(np.float32) / 255.0
    img_dark = np.power(np.clip(img_f, 0.0, 1.0), 1.38) * illum * 255.0

    # 4. Directional motion blur (5x5) + sensor Gaussian noise
    kernel = np.zeros((5, 5), dtype=np.float32)
    if sample_idx % 2 == 0:
        kernel[2, :] = 1.0 / 5.0
    else:
        np.fill_diagonal(kernel, 1.0 / 5.0)
    blurred = cv2.filter2D(img_dark, -1, kernel)
    noise = rng.normal(0.0, 5.0, size=blurred.shape).astype(np.float32)
    degraded = np.clip(blurred + noise, 0, 255).astype(np.uint8)

    ok, encoded = cv2.imencode(".jpg", degraded, [int(cv2.IMWRITE_JPEG_QUALITY), 30])
    if not ok:
        raise RuntimeError("Không thể mã hóa ảnh JPEG suy giảm chất lượng.")

    meta = {
        "skew_deg": round(skew_deg, 2),
        "target_size": f"{nw}x{nh}",
        "mean_gray": round(float(np.mean(cv2.cvtColor(degraded, cv2.COLOR_BGR2GRAY))), 2),
    }
    return encoded.tobytes(), meta


def normalize_store_text(s: str) -> str:
    """Normalize company/store names by removing reg codes and punctuation while keeping entity name."""
    t = str(s or "").upper().strip()
    t = re.sub(r"\(\s*(?:CO\.?\s*NO\.?|REG\.?\s*NO\.?|ROC)?\s*[A-Z0-9\-\s]{4,}\)", " ", t)
    t = re.sub(r"\bROC\s*NO\.?\s*[:\-]?\s*[A-Z0-9\-]+\b", " ", t)
    t = re.sub(r"[\"'.,;:()\[\]/\\&\-]+", " ", t)
    t = re.sub(r"\bSDN\s+BHD\b", "SDN BHD", t)
    t = re.sub(r"\bS\s+B\b", "SB", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def score_store_name(pred_store: str, gt_store: str, aliases: List[str]) -> Tuple[float, float]:
    """Return (store_em, store_f1) comparing predicted store against canonical SROIE GT & aliases."""
    pred_clean = normalize_store_text(pred_store)
    if not pred_clean:
        return 0.0, 0.0
    cands = [gt_store] + list(aliases or [])
    norm_cands = [normalize_store_text(c) for c in cands if normalize_store_text(c)]
    em = 1.0 if pred_clean in norm_cands else 0.0
    f1 = compute_token_f1(pred_clean, norm_cands)
    if f1 >= 0.9999:
        em = 1.0
    return em, f1


_MONTH_MAP = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}


def normalize_date_str(raw_date: str) -> str:
    """Normalize diverse receipt date strings into DD/MM/YYYY."""
    s = str(raw_date or "").strip()
    if not s:
        return ""

    # 1. Numeric DD/MM/YYYY, DD-MM-YY, YYYY-MM-DD (ignoring trailing time)
    m_ymd = re.search(r"\b(20\d{2}|19\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})\b", s)
    if m_ymd:
        y, m, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{d:02d}/{m:02d}/{y:04d}"

    m_dmy = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b", s)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 1900 if y >= 50 else 2000
        if d <= 12 and m > 12:
            d, m = m, d
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{d:02d}/{m:02d}/{y:04d}"

    # 2. Month-name forms: e.g. 07 MAR 2018 or MAR 07, 2018
    m_txt = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{2,4})\b", s)
    if m_txt:
        d = int(m_txt.group(1))
        m = _MONTH_MAP.get(m_txt.group(2).upper(), 0)
        y = int(m_txt.group(3))
        if y < 100:
            y += 1900 if y >= 50 else 2000
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{d:02d}/{m:02d}/{y:04d}"

    return s


def parse_float_amount(val) -> Optional[float]:
    """Parse floating-point currency total without rounding to VND integers."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return None
    s = re.sub(r"(?i)\b(?:RM|MYR|USD|VND|VNĐ|SGD)\b|\$|đ", "", s).strip()
    s = re.sub(r"[^\d.,\-]", "", s)
    if not s:
        return None
    if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+\.\d{1,2}", s):
        s = s.replace(",", "")
    elif s.count(",") == 1 and s.count(".") == 0:
        s = s.replace(",", ".")
    elif s.count(",") > 1 and s.count(".") == 0:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def score_extraction(parsed: dict, gt_entry: dict) -> dict:
    """Evaluate exact field extraction accuracy for store_name, date, and total_amount."""
    pred_store = str((parsed or {}).get("store_name") or "").strip()
    pred_date_raw = str((parsed or {}).get("date") or "").strip()
    pred_total_raw = (parsed or {}).get("total_amount")

    store_em, store_f1 = score_store_name(
        pred_store, gt_entry["store_name"], gt_entry.get("store_aliases", [])
    )

    pred_date_norm = normalize_date_str(pred_date_raw)
    gt_date_norm = normalize_date_str(gt_entry["date"])
    date_em = 1.0 if (pred_date_norm and pred_date_norm == gt_date_norm) else 0.0

    pred_total = parse_float_amount(pred_total_raw)
    gt_total = float(gt_entry["total_amount"])
    total_em = 1.0 if (pred_total is not None and abs(pred_total - gt_total) <= 0.015) else 0.0

    field_avg = round((store_em + date_em + total_em) / 3.0, 4)
    all_3_exact = 1.0 if (store_em == 1.0 and date_em == 1.0 and total_em == 1.0) else 0.0

    return {
        "pred_store": pred_store,
        "pred_date": pred_date_norm or pred_date_raw,
        "pred_total": pred_total,
        "store_em": store_em,
        "store_f1": store_f1,
        "date_em": date_em,
        "total_em": total_em,
        "field_avg": field_avg,
        "all_3_exact": all_3_exact,
    }


def call_gemini_extract_with_cooldown(
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    max_outer_attempts: int = 3,
) -> Tuple[dict, float]:
    """Call Gemini multimodal extraction with JSON parsing and outer cooldown if 429 occurs."""
    from llm_service import call_llm_with_retry
    from routers.invoice_router import parse_llm_json_response

    last_err = None
    for outer in range(max_outer_attempts):
        t0 = time.perf_counter()
        try:
            raw = call_llm_with_retry(
                prompt,
                image_bytes=image_bytes,
                mime_type=mime_type,
                response_mime_type="application/json",
            )
            lat = time.perf_counter() - t0
            parsed = parse_llm_json_response(raw)
            if not isinstance(parsed, dict):
                parsed = {}
            return parsed, round(lat, 3)
        except Exception as e:
            last_err = e
            msg = str(e)
            if "429" in msg or "hết lượt" in msg.lower():
                wait_s = 12 * (outer + 1)
                print(f"    [WARN] Gặp giới hạn quota (429), tạm nghỉ {wait_s}s rồi thử lại...")
                time.sleep(wait_s)
            else:
                time.sleep(3)
    print(f"    [ERR] Gemini extraction thất bại sau {max_outer_attempts} lần: {last_err}")
    return {}, 0.0


def load_or_build_ocr_cache(
    samples: List[dict],
    img_dir: Path,
    box_dir: Path,
    degraded_dir: Path,
    cache_path: Path,
    refresh_ocr: bool = False,
) -> Dict[str, dict]:
    """Run PaddleOCR once per Clean & Degraded image and cache texts + WER for reuse across runs."""
    degraded_dir.mkdir(parents=True, exist_ok=True)

    existing_cache: Dict[str, dict] = {}
    if cache_path.is_file() and not refresh_ocr:
        with open(cache_path, "r", encoding="utf-8") as f:
            existing_cache = json.load(f)

    need_full_ids = [
        s["sample_id"]
        for s in samples
        if s["sample_id"] not in existing_cache
        or not (degraded_dir / f"{s['sample_id']}_degraded.jpg").is_file()
    ]
    need_gate_ids = [
        s["sample_id"]
        for s in samples
        if s["sample_id"] in existing_cache
        and (degraded_dir / f"{s['sample_id']}_degraded.jpg").is_file()
        and ("clean_gated_ocr_text" not in existing_cache[s["sample_id"]]
             or "degraded_gated_ocr_text" not in existing_cache[s["sample_id"]])
    ]
    need_raw_deg_ids = [
        s["sample_id"]
        for s in samples
        if s["sample_id"] in existing_cache
        and (degraded_dir / f"{s['sample_id']}_degraded.jpg").is_file()
        and "degraded_raw_no_opencv_wer_pct" not in existing_cache[s["sample_id"]]
    ]

    if not need_full_ids and not need_gate_ids and not need_raw_deg_ids and not refresh_ocr:
        print(f"[*] Tái sử dụng cache OCR (kèm confidence gate & raw-vs-OpenCV) cho {len(samples)} mẫu tại '{cache_path.name}'.")
        return existing_cache

    import ocr_engine
    from ocr_engine import extract_text_with_confidence
    from paddleocr import PaddleOCR

    def _get_raw_ocr_model():
        if ocr_engine.ocr_model is None:
            print("[*] Đang khởi tạo mô hình PaddleOCR (chỉ chạy 1 lần)...")
            ocr_engine.ocr_model = PaddleOCR(use_angle_cls=True, lang="vi", enable_mkldnn=False)
        return ocr_engine.ocr_model

    todo_count = len(set(need_full_ids) | set(need_gate_ids) | set(need_raw_deg_ids))
    print(f"[*] Cập nhật OCR cache (+Confidence Gate & Raw-vs-OpenCV) cho {todo_count}/{len(samples)} mẫu SROIE...")
    for idx, s in enumerate(samples):
        sid = s["sample_id"]
        clean_path = img_dir / s["filename"]
        deg_path = degraded_dir / f"{sid}_degraded.jpg"
        is_full = refresh_ocr or (sid in need_full_ids)
        need_gate = sid in need_gate_ids
        need_raw_deg = refresh_ocr or is_full or (sid in need_raw_deg_ids)

        if not is_full and not need_gate and not need_raw_deg:
            continue

        clean_bytes = clean_path.read_bytes()
        if is_full:
            img_bgr = load_image_bgr_exif(clean_path)
            deg_bytes, deg_meta = simulate_harsh_degradation(img_bgr, idx)
            deg_path.write_bytes(deg_bytes)
        else:
            deg_bytes = deg_path.read_bytes()
            deg_meta = existing_cache[sid].get("degraded_meta", {})

        gt_box_path = box_dir / f"{sid}.txt"
        gt_transcript = parse_sroie_gt_file(gt_box_path) if gt_box_path.is_file() else ""

        if is_full or need_gate:
            t0 = time.perf_counter()
            clean_info = extract_text_with_confidence(clean_bytes)
            clean_ocr_sec = round(time.perf_counter() - t0, 3)

            t1 = time.perf_counter()
            deg_info = extract_text_with_confidence(deg_bytes)
            deg_ocr_sec = round(time.perf_counter() - t1, 3)
        else:
            clean_info = None
            deg_info = None

        if is_full:
            clean_ocr = clean_info["raw_text"]
            deg_ocr = deg_info["raw_text"]
            clean_wer = compute_wer_accuracy(gt_transcript, clean_ocr) if gt_transcript else {"wer_pct": 0.0, "accuracy_pct": 0.0}
            deg_wer = compute_wer_accuracy(gt_transcript, deg_ocr) if gt_transcript else {"wer_pct": 0.0, "accuracy_pct": 0.0}
            entry = {
                "sample_id": sid,
                "filename": s["filename"],
                "degraded_image_path": str(deg_path),
                "degraded_meta": deg_meta,
                "clean_ocr_text": clean_ocr,
                "degraded_ocr_text": deg_ocr,
                "clean_ocr_wer_pct": clean_wer["wer_pct"],
                "clean_ocr_acc_pct": clean_wer["accuracy_pct"],
                "degraded_ocr_wer_pct": deg_wer["wer_pct"],
                "degraded_ocr_acc_pct": deg_wer["accuracy_pct"],
                "clean_ocr_sec": clean_ocr_sec,
                "degraded_ocr_sec": deg_ocr_sec,
            }
        else:
            entry = dict(existing_cache[sid])

        if clean_info is not None and deg_info is not None:
            entry.update({
                "clean_gated_ocr_text": clean_info["gated_text"],
                "clean_gate_passed": clean_info["gate_passed"],
                "clean_mean_conf": clean_info["mean_confidence"],
                "clean_high_conf_ratio": clean_info["high_conf_ratio"],
                "degraded_gated_ocr_text": deg_info["gated_text"],
                "degraded_gate_passed": deg_info["gate_passed"],
                "degraded_mean_conf": deg_info["mean_confidence"],
                "degraded_high_conf_ratio": deg_info["high_conf_ratio"],
            })

        if need_raw_deg:
            deg_raw_bgr = cv2.imdecode(np.frombuffer(deg_bytes, np.uint8), cv2.IMREAD_COLOR)
            raw_no_cv_text = run_paddleocr_on_bgr(_get_raw_ocr_model(), deg_raw_bgr)
            raw_deg_wer = compute_wer_accuracy(gt_transcript, raw_no_cv_text) if gt_transcript else {"wer_pct": 0.0, "accuracy_pct": 0.0}
            entry.update({
                "degraded_raw_no_opencv_ocr_text": raw_no_cv_text,
                "degraded_raw_no_opencv_wer_pct": raw_deg_wer["wer_pct"],
                "degraded_raw_no_opencv_acc_pct": raw_deg_wer["accuracy_pct"],
            })

        existing_cache[sid] = entry
        print(
            f"  [OCR+OpenCV {idx+1:02d}/{len(samples):02d}] {sid}: "
            f"Deg Raw Acc={entry['degraded_raw_no_opencv_acc_pct']:.1f}% (WER={entry['degraded_raw_no_opencv_wer_pct']:.1f}%) -> "
            f"After OpenCV Acc={entry['degraded_ocr_acc_pct']:.1f}% (WER={entry['degraded_ocr_wer_pct']:.1f}%), "
            f"gate={entry['degraded_gate_passed']}"
        )

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(existing_cache, f, ensure_ascii=False, indent=2)
    print(f"[✓] Đã lưu cache OCR (+Confidence Gate) tại '{cache_path}'.")
    return existing_cache


def _mean_std(vals: List[float]) -> Tuple[float, float]:
    if not vals:
        return 0.0, 0.0
    m = sum(vals) / float(len(vals))
    var = sum((v - m) ** 2 for v in vals) / float(len(vals))
    return round(m, 2), round(math.sqrt(var), 2)


def aggregate_ablation_metrics(
    per_sample: List[dict],
    num_samples: int,
    runs_per_cond: int,
) -> dict:
    """Compute Clean vs Degraded metrics across 4 modes (Image Only, Raw OCR, Confidence-Gated OCR, OpenCV Image + Gated OCR)."""
    agg = {}
    for quality in ("clean", "degraded"):
        wer_list = [s[f"{quality}_ocr_wer_pct"] for s in per_sample]
        acc_list = [s.get(f"{quality}_ocr_acc_pct", max(0.0, 100.0 - s[f"{quality}_ocr_wer_pct"])) for s in per_sample]
        avg_ocr_wer = round(sum(wer_list) / max(1, len(wer_list)), 2)
        avg_ocr_acc = round(sum(acc_list) / max(1, len(acc_list)), 2)
        gate_passes = sum(1 for s in per_sample if s.get(f"{quality}_gate_passed", False))

        cond_stats = {
            "ocr_wer_pct": avg_ocr_wer,
            "ocr_acc_pct": avg_ocr_acc,
            "gate_pass_count": gate_passes,
            "gate_total": len(per_sample),
        }
        if quality == "degraded":
            raw_wer_list = [float(s.get("degraded_raw_no_opencv_wer_pct", 0.0)) for s in per_sample]
            raw_acc_list = [float(s.get("degraded_raw_no_opencv_acc_pct", 0.0)) for s in per_sample]
            cond_stats["ocr_wer_before_opencv_pct"] = round(sum(raw_wer_list) / max(1, len(raw_wer_list)), 2)
            cond_stats["ocr_acc_before_opencv_pct"] = round(sum(raw_acc_list) / max(1, len(raw_acc_list)), 2)
            cond_stats["ocr_acc_after_opencv_pct"] = avg_ocr_acc

        for mode in ("image_only", "image_plus_ocr", "image_plus_gated_ocr", "opencv_plus_gated_ocr"):
            run_store_pcts, run_date_pcts, run_total_pcts, run_avg_pcts, run_all3_pcts = [], [], [], [], []
            for r_i in range(runs_per_cond):
                r_store = [s["conditions"][f"{quality}_{mode}"]["runs"][r_i]["store_em"] * 100.0 for s in per_sample]
                r_date = [s["conditions"][f"{quality}_{mode}"]["runs"][r_i]["date_em"] * 100.0 for s in per_sample]
                r_total = [s["conditions"][f"{quality}_{mode}"]["runs"][r_i]["total_em"] * 100.0 for s in per_sample]
                r_avg = [s["conditions"][f"{quality}_{mode}"]["runs"][r_i]["field_avg"] * 100.0 for s in per_sample]
                r_all3 = [s["conditions"][f"{quality}_{mode}"]["runs"][r_i]["all_3_exact"] * 100.0 for s in per_sample]

                run_store_pcts.append(sum(r_store) / len(r_store))
                run_date_pcts.append(sum(r_date) / len(r_date))
                run_total_pcts.append(sum(r_total) / len(r_total))
                run_avg_pcts.append(sum(r_avg) / len(r_avg))
                run_all3_pcts.append(sum(r_all3) / len(r_all3))

            s_m, s_sd = _mean_std(run_store_pcts)
            d_m, d_sd = _mean_std(run_date_pcts)
            t_m, t_sd = _mean_std(run_total_pcts)
            f_m, f_sd = _mean_std(run_avg_pcts)
            a3_m, a3_sd = _mean_std(run_all3_pcts)

            f1_vals = [s["conditions"][f"{quality}_{mode}"]["avg_store_f1"] * 100.0 for s in per_sample]
            lat_vals = [s["conditions"][f"{quality}_{mode}"]["avg_latency_sec"] for s in per_sample]

            cond_stats[mode] = {
                "store_em_pct": s_m,
                "store_em_std_pp": s_sd,
                "store_f1_pct": round(sum(f1_vals) / max(1, len(f1_vals)), 2),
                "date_em_pct": d_m,
                "date_em_std_pp": d_sd,
                "total_em_pct": t_m,
                "total_em_std_pp": t_sd,
                "field_avg_pct": f_m,
                "field_avg_std_pp": f_sd,
                "all_3_exact_pct": a3_m,
                "all_3_exact_std_pp": a3_sd,
                "avg_latency_sec": round(sum(lat_vals) / max(1, len(lat_vals)), 3),
            }

        def _impact_vs_only(target_mode: str) -> dict:
            h, m, t = 0, 0, 0
            for s in per_sample:
                v_only = s["conditions"][f"{quality}_image_only"]["avg_field_score"]
                v_tgt = s["conditions"][f"{quality}_{target_mode}"]["avg_field_score"]
                if v_tgt > v_only + 1e-6:
                    h += 1
                elif v_tgt < v_only - 1e-6:
                    m += 1
                else:
                    t += 1
            return {"helped": h, "misled": m, "tied": t}

        def _delta(m_a: str, m_b: str) -> dict:
            return {
                "store_em_pp": round(cond_stats[m_a]["store_em_pct"] - cond_stats[m_b]["store_em_pct"], 2),
                "date_em_pp": round(cond_stats[m_a]["date_em_pct"] - cond_stats[m_b]["date_em_pct"], 2),
                "total_em_pp": round(cond_stats[m_a]["total_em_pct"] - cond_stats[m_b]["total_em_pct"], 2),
                "field_avg_pp": round(cond_stats[m_a]["field_avg_pct"] - cond_stats[m_b]["field_avg_pct"], 2),
                "all_3_exact_pp": round(cond_stats[m_a]["all_3_exact_pct"] - cond_stats[m_b]["all_3_exact_pct"], 2),
            }

        cond_stats["delta_ocr_minus_only_pp"] = _delta("image_plus_ocr", "image_only")
        cond_stats["delta_gated_minus_only_pp"] = _delta("image_plus_gated_ocr", "image_only")
        cond_stats["delta_gated_minus_raw_pp"] = _delta("image_plus_gated_ocr", "image_plus_ocr")
        cond_stats["delta_opencv_minus_only_pp"] = _delta("opencv_plus_gated_ocr", "image_only")
        cond_stats["delta_opencv_minus_gated_pp"] = _delta("opencv_plus_gated_ocr", "image_plus_gated_ocr")
        cond_stats["delta_opencv_minus_raw_pp"] = _delta("opencv_plus_gated_ocr", "image_plus_ocr")
        cond_stats["impact_counts"] = _impact_vs_only("image_plus_ocr")
        cond_stats["gated_impact_counts"] = _impact_vs_only("image_plus_gated_ocr")
        cond_stats["opencv_impact_counts"] = _impact_vs_only("opencv_plus_gated_ocr")
        agg[quality] = cond_stats

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "num_samples": num_samples,
        "runs_per_condition": runs_per_cond,
        "aggregate": agg,
        "samples": per_sample,
    }


def save_ablation_csv(per_sample: List[dict], csv_path: Path) -> None:
    fieldnames = [
        "sample_id",
        "gt_store",
        "gt_date",
        "gt_total",
        "clean_ocr_wer_pct",
        "clean_gate_passed",
        "degraded_raw_no_opencv_acc_pct",
        "degraded_ocr_acc_pct",
        "degraded_ocr_wer_pct",
        "degraded_gate_passed",
        "clean_only_field_avg_pct",
        "clean_raw_ocr_field_avg_pct",
        "clean_gated_ocr_field_avg_pct",
        "clean_opencv_gated_field_avg_pct",
        "degraded_only_field_avg_pct",
        "degraded_raw_ocr_field_avg_pct",
        "degraded_gated_ocr_field_avg_pct",
        "degraded_opencv_gated_field_avg_pct",
        "degraded_raw_delta_pp",
        "degraded_gated_delta_pp",
        "degraded_opencv_delta_pp",
        "degraded_raw_impact",
        "degraded_gated_impact",
        "degraded_opencv_impact",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for s in per_sample:
            c_only = round(s["conditions"]["clean_image_only"]["avg_field_score"] * 100.0, 2)
            c_raw = round(s["conditions"]["clean_image_plus_ocr"]["avg_field_score"] * 100.0, 2)
            c_gated = round(s["conditions"]["clean_image_plus_gated_ocr"]["avg_field_score"] * 100.0, 2)
            c_cv = round(s["conditions"]["clean_opencv_plus_gated_ocr"]["avg_field_score"] * 100.0, 2)
            d_only = round(s["conditions"]["degraded_image_only"]["avg_field_score"] * 100.0, 2)
            d_raw = round(s["conditions"]["degraded_image_plus_ocr"]["avg_field_score"] * 100.0, 2)
            d_gated = round(s["conditions"]["degraded_image_plus_gated_ocr"]["avg_field_score"] * 100.0, 2)
            d_cv = round(s["conditions"]["degraded_opencv_plus_gated_ocr"]["avg_field_score"] * 100.0, 2)
            raw_imp = "helped" if d_raw > d_only + 0.01 else ("misled" if d_raw < d_only - 0.01 else "tied")
            gated_imp = "helped" if d_gated > d_only + 0.01 else ("misled" if d_gated < d_only - 0.01 else "tied")
            cv_imp = "helped" if d_cv > d_only + 0.01 else ("misled" if d_cv < d_only - 0.01 else "tied")
            writer.writerow({
                "sample_id": s["sample_id"],
                "gt_store": s["gt_store"],
                "gt_date": s["gt_date"],
                "gt_total": s["gt_total"],
                "clean_ocr_wer_pct": s["clean_ocr_wer_pct"],
                "clean_gate_passed": s.get("clean_gate_passed", True),
                "degraded_raw_no_opencv_acc_pct": s.get("degraded_raw_no_opencv_acc_pct", 0.0),
                "degraded_ocr_acc_pct": s.get("degraded_ocr_acc_pct", 0.0),
                "degraded_ocr_wer_pct": s["degraded_ocr_wer_pct"],
                "degraded_gate_passed": s.get("degraded_gate_passed", False),
                "clean_only_field_avg_pct": c_only,
                "clean_raw_ocr_field_avg_pct": c_raw,
                "clean_gated_ocr_field_avg_pct": c_gated,
                "clean_opencv_gated_field_avg_pct": c_cv,
                "degraded_only_field_avg_pct": d_only,
                "degraded_raw_ocr_field_avg_pct": d_raw,
                "degraded_gated_ocr_field_avg_pct": d_gated,
                "degraded_opencv_gated_field_avg_pct": d_cv,
                "degraded_raw_delta_pp": round(d_raw - d_only, 2),
                "degraded_gated_delta_pp": round(d_gated - d_only, 2),
                "degraded_opencv_delta_pp": round(d_cv - d_only, 2),
                "degraded_raw_impact": raw_imp,
                "degraded_gated_impact": gated_imp,
                "degraded_opencv_impact": cv_imp,
            })


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Thực nghiệm đối chứng Gemini Multimodal: Chỉ gửi Ảnh gốc vs Ảnh + Raw OCR vs Ảnh + Confidence-Gated OCR."
    )
    parser.add_argument("--config", default=str(SCRIPT_DIR / "sroie_entities_gt.json"), help="File GT JSON cho SROIE.")
    parser.add_argument("--num-samples", type=int, default=20, help="Số lượng hóa đơn SROIE dùng đánh giá (mặc định: 20).")
    parser.add_argument("--runs", type=int, default=2, help="Số lần lặp mỗi điều kiện cho mỗi ảnh (mặc định: 2).")
    parser.add_argument("--delay", type=float, default=0.8, help="Thời gian nghỉ (giây) giữa các lần gọi Gemini.")
    parser.add_argument("--refresh-ocr", action="store_true", help="Bỏ qua cache OCR cũ và chạy lại PaddleOCR.")
    parser.add_argument("--reset-checkpoint", action="store_true", help="Xóa checkpoint cũ & bỏ qua dữ liệu 2 nhánh cũ, chạy lại toàn bộ 6 điều kiện.")
    parser.add_argument("--replot", action="store_true", help="Chỉ vẽ lại Hình 4.32 từ ablation_sroie_metrics.json có sẵn.")
    parser.add_argument("--model", default="gemini-3.1-flash-lite", help="Model Gemini cố định cho toàn bộ thực nghiệm (không tự fallback sang model khác).")
    parser.add_argument("--output-dir", default=str(SCRIPT_DIR / "outputs"), help="Thư mục xuất kết quả.")
    args = parser.parse_args()

    if not args.replot:
        import llm_service
        llm_service.GEMINI_MODELS = [args.model]
        llm_service.current_model_index = 0
        print(f"[*] Cố định model Gemini cho toàn bộ thực nghiệm: {args.model}")

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = out_dir / "ablation_sroie_metrics.json"
    csv_path = out_dir / "ablation_sroie_per_sample.csv"
    chart_path = out_dir / "hinh_4_32_ablation_gemini_ocr.png"

    if args.replot:
        if not metrics_path.is_file():
            print(f"[!] Không tìm thấy '{metrics_path}'.")
            return 1
        with open(metrics_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        plot_hinh_4_32_ablation_gemini_ocr(payload, str(chart_path))
        print(f"[✓] Đã vẽ lại Hình 4.32: {chart_path}")
        return 0

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    img_dir = Path(cfg["dataset_dir"])
    box_dir = Path(cfg["box_dir"])
    samples = list(cfg["samples"])[: args.num_samples]

    cache_path = out_dir / "sroie_ablation_ocr_cache.json"
    degraded_dir = out_dir / "ablation_degraded_imgs"
    ocr_cache = load_or_build_ocr_cache(
        samples=samples,
        img_dir=img_dir,
        box_dir=box_dir,
        degraded_dir=degraded_dir,
        cache_path=cache_path,
        refresh_ocr=args.refresh_ocr,
    )

    ckpt_path = out_dir / "ablation_checkpoint.json"
    if args.reset_checkpoint and ckpt_path.is_file():
        ckpt_path.unlink()

    all_8_keys = (
        "clean_image_only",
        "clean_image_plus_ocr",
        "clean_image_plus_gated_ocr",
        "clean_opencv_plus_gated_ocr",
        "degraded_image_only",
        "degraded_image_plus_ocr",
        "degraded_image_plus_gated_ocr",
        "degraded_opencv_plus_gated_ocr",
    )

    opencv_deg_dir = out_dir / "ablation_opencv_imgs"
    opencv_deg_dir.mkdir(parents=True, exist_ok=True)

    # Load prior results if already measured at same runs_per_condition & not reset
    prior_metrics_map: Dict[str, dict] = {}
    if not args.reset_checkpoint and metrics_path.is_file():
        with open(metrics_path, "r", encoding="utf-8") as f:
            prior_payload = json.load(f)
        if prior_payload.get("runs_per_condition") == args.runs:
            prior_metrics_map = {item["sample_id"]: item for item in prior_payload.get("samples", [])}

    completed_map: Dict[str, dict] = {}
    if ckpt_path.is_file():
        with open(ckpt_path, "r", encoding="utf-8") as f:
            ckpt_data = json.load(f)
        if ckpt_data.get("runs_per_condition") == args.runs:
            for item in ckpt_data.get("samples", []):
                if all(k in item.get("conditions", {}) for k in all_8_keys):
                    completed_map[item["sample_id"]] = item
            if completed_map:
                print(f"[*] Khôi phục tiến trình checkpoint: đã xong {len(completed_map)}/{len(samples)} mẫu đủ 8 nhánh.")

    per_sample_results: List[dict] = []
    print(f"\n[*] Bắt đầu Ablation 4 chế độ (Image Only vs Raw OCR vs Gated OCR vs OpenCV+Gated) trên {len(samples)} mẫu SROIE...")

    for idx, s in enumerate(samples, 1):
        sid = s["sample_id"]
        if sid in completed_map:
            per_sample_results.append(completed_map[sid])
            continue

        c_entry = ocr_cache[sid]
        clean_bytes = (img_dir / s["filename"]).read_bytes()
        deg_bytes = Path(c_entry["degraded_image_path"]).read_bytes()

        clean_cv_bytes, clean_cv_changed, clean_cv_actions = build_opencv_restored_jpeg(clean_bytes)
        deg_cv_bytes, deg_cv_changed, deg_cv_actions = build_opencv_restored_jpeg(deg_bytes)
        (opencv_deg_dir / f"{sid}_opencv.jpg").write_bytes(deg_cv_bytes)

        existing_conds = {}
        if sid in prior_metrics_map:
            existing_conds = dict(prior_metrics_map[sid].get("conditions", {}))

        clean_gated_prompt = build_invoice_prompt(
            c_entry["clean_gated_ocr_text"] if c_entry.get("clean_gate_passed") else "",
            include_ocr=bool(c_entry.get("clean_gate_passed")),
        )
        deg_gated_prompt = build_invoice_prompt(
            c_entry["degraded_gated_ocr_text"] if c_entry.get("degraded_gate_passed") else "",
            include_ocr=bool(c_entry.get("degraded_gate_passed")),
        )

        cond_specs = [
            ("clean_image_only", clean_bytes, build_invoice_prompt(include_ocr=False)),
            ("clean_image_plus_ocr", clean_bytes, build_invoice_prompt(c_entry["clean_ocr_text"], include_ocr=True)),
            ("clean_image_plus_gated_ocr", clean_bytes, clean_gated_prompt),
            ("clean_opencv_plus_gated_ocr", clean_cv_bytes, clean_gated_prompt),
            ("degraded_image_only", deg_bytes, build_invoice_prompt(include_ocr=False)),
            ("degraded_image_plus_ocr", deg_bytes, build_invoice_prompt(c_entry["degraded_ocr_text"], include_ocr=True)),
            ("degraded_image_plus_gated_ocr", deg_bytes, deg_gated_prompt),
            ("degraded_opencv_plus_gated_ocr", deg_cv_bytes, deg_gated_prompt),
        ]

        cond_results = {}
        for cond_key, img_b, prompt_txt in cond_specs:
            if cond_key in existing_conds and len(existing_conds[cond_key].get("runs", [])) == args.runs:
                cond_results[cond_key] = existing_conds[cond_key]
                continue

            # Cổng lọc không đạt => prompt Gated y hệt prompt Image Only (cùng ảnh, không OCR): dùng lại kết quả Image Only.
            if cond_key.endswith("_image_plus_gated_ocr"):
                q_prefix = cond_key.split("_image_plus_gated_ocr")[0]
                if not c_entry.get(f"{q_prefix}_gate_passed") and f"{q_prefix}_image_only" in cond_results:
                    cond_results[cond_key] = cond_results[f"{q_prefix}_image_only"]
                    continue

            # Ảnh qua OpenCV không đổi gì (Skip Deskew & Skip Contrast) => cùng ảnh & cùng prompt như image_plus_gated_ocr.
            if cond_key == "clean_opencv_plus_gated_ocr" and not clean_cv_changed and "clean_image_plus_gated_ocr" in cond_results:
                cond_results[cond_key] = cond_results["clean_image_plus_gated_ocr"]
                continue
            if cond_key == "degraded_opencv_plus_gated_ocr" and not deg_cv_changed and "degraded_image_plus_gated_ocr" in cond_results:
                cond_results[cond_key] = cond_results["degraded_image_plus_gated_ocr"]
                continue

            run_items = []
            for r_i in range(args.runs):
                parsed, lat = call_gemini_extract_with_cooldown(prompt_txt, image_bytes=img_b, mime_type="image/jpeg")
                sc = score_extraction(parsed, s)
                sc["latency_sec"] = lat
                sc["run_idx"] = r_i + 1
                run_items.append(sc)
                if args.delay > 0:
                    time.sleep(args.delay)

            n_r = float(len(run_items))
            cond_results[cond_key] = {
                "avg_store_em": round(sum(r["store_em"] for r in run_items) / n_r, 4),
                "avg_store_f1": round(sum(r["store_f1"] for r in run_items) / n_r, 4),
                "avg_date_em": round(sum(r["date_em"] for r in run_items) / n_r, 4),
                "avg_total_em": round(sum(r["total_em"] for r in run_items) / n_r, 4),
                "avg_field_score": round(sum(r["field_avg"] for r in run_items) / n_r, 4),
                "avg_all_3_exact": round(sum(r["all_3_exact"] for r in run_items) / n_r, 4),
                "avg_latency_sec": round(sum(r["latency_sec"] for r in run_items) / n_r, 3),
                "runs": run_items,
            }

        sample_record = {
            "sample_id": sid,
            "filename": s["filename"],
            "gt_store": s["store_name"],
            "gt_date": s["date"],
            "gt_total": s["total_amount"],
            "clean_ocr_wer_pct": c_entry["clean_ocr_wer_pct"],
            "clean_ocr_acc_pct": c_entry.get("clean_ocr_acc_pct", round(max(0.0, 100.0 - c_entry["clean_ocr_wer_pct"]), 4)),
            "clean_gate_passed": bool(c_entry.get("clean_gate_passed")),
            "clean_mean_conf": c_entry.get("clean_mean_conf", 0.0),
            "clean_opencv_actions": clean_cv_actions,
            "degraded_raw_no_opencv_wer_pct": float(c_entry.get("degraded_raw_no_opencv_wer_pct", 0.0)),
            "degraded_raw_no_opencv_acc_pct": float(c_entry.get("degraded_raw_no_opencv_acc_pct", 0.0)),
            "degraded_ocr_wer_pct": c_entry["degraded_ocr_wer_pct"],
            "degraded_ocr_acc_pct": c_entry.get("degraded_ocr_acc_pct", round(max(0.0, 100.0 - c_entry["degraded_ocr_wer_pct"]), 4)),
            "degraded_gate_passed": bool(c_entry.get("degraded_gate_passed")),
            "degraded_mean_conf": c_entry.get("degraded_mean_conf", 0.0),
            "degraded_opencv_actions": deg_cv_actions,
            "conditions": cond_results,
        }
        per_sample_results.append(sample_record)
        completed_map[sid] = sample_record

        with open(ckpt_path, "w", encoding="utf-8") as f:
            json.dump({"runs_per_condition": args.runs, "samples": per_sample_results}, f, ensure_ascii=False, indent=2)

        print(
            f"  [{idx:02d}/{len(samples):02d}] {sid}: "
            f"Clean (Only={cond_results['clean_image_only']['avg_field_score']*100:.0f}%, OpenCV={cond_results['clean_opencv_plus_gated_ocr']['avg_field_score']*100:.0f}%) | "
            f"Deg (Only={cond_results['degraded_image_only']['avg_field_score']*100:.1f}%, Raw={cond_results['degraded_image_plus_ocr']['avg_field_score']*100:.1f}%, Gated={cond_results['degraded_image_plus_gated_ocr']['avg_field_score']*100:.1f}%, OpenCV={cond_results['degraded_opencv_plus_gated_ocr']['avg_field_score']*100:.1f}%)"
        )

    payload = aggregate_ablation_metrics(per_sample_results, len(samples), args.runs)
    payload["model_used"] = args.model
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    save_ablation_csv(per_sample_results, csv_path)
    plot_hinh_4_32_ablation_gemini_ocr(payload, str(chart_path))

    if ckpt_path.is_file():
        ckpt_path.unlink()

    agg = payload["aggregate"]
    print("\n================ KẾT QUẢ ABLATION 4 CHẾ ĐỘ (SROIE2019) ================")
    for q_cond in ("clean", "degraded"):
        g = agg[q_cond]
        io_s = g["image_only"]
        ir_s = g["image_plus_ocr"]
        ig_s = g["image_plus_gated_ocr"]
        cv_s = g["opencv_plus_gated_ocr"]
        d_raw = g["delta_ocr_minus_only_pp"]
        d_gat = g["delta_gated_minus_only_pp"]
        d_cv = g["delta_opencv_minus_only_pp"]
        extra_ocr = ""
        if q_cond == "degraded":
            extra_ocr = (
                f" | PaddleOCR Before->After OpenCV: "
                f"Acc {g['ocr_acc_before_opencv_pct']:.2f}%->{g['ocr_acc_after_opencv_pct']:.2f}% "
                f"(WER {g['ocr_wer_before_opencv_pct']:.2f}%->{g['ocr_wer_pct']:.2f}%)"
            )
        print(f"[{q_cond.upper()} | Avg OCR WER = {g['ocr_wer_pct']:.2f}% | Gate Passed = {g['gate_pass_count']}/{g['gate_total']}{extra_ocr}]")
        print(f"  Image Only              : Store={io_s['store_em_pct']:.1f}%, Date={io_s['date_em_pct']:.1f}%, Total={io_s['total_em_pct']:.1f}%, Avg={io_s['field_avg_pct']:.1f}%, All3={io_s['all_3_exact_pct']:.1f}%")
        print(f"  Image + Raw OCR         : Store={ir_s['store_em_pct']:.1f}%, Date={ir_s['date_em_pct']:.1f}%, Total={ir_s['total_em_pct']:.1f}%, Avg={ir_s['field_avg_pct']:.1f}% ({d_raw['field_avg_pp']:+.2f}pp), All3={ir_s['all_3_exact_pct']:.1f}%")
        print(f"  Image + Gated OCR       : Store={ig_s['store_em_pct']:.1f}%, Date={ig_s['date_em_pct']:.1f}%, Total={ig_s['total_em_pct']:.1f}%, Avg={ig_s['field_avg_pct']:.1f}% ({d_gat['field_avg_pp']:+.2f}pp), All3={ig_s['all_3_exact_pct']:.1f}% | Impact vs Only: {g['gated_impact_counts']}")
        print(f"  OpenCV Image + Gated OCR: Store={cv_s['store_em_pct']:.1f}%, Date={cv_s['date_em_pct']:.1f}%, Total={cv_s['total_em_pct']:.1f}%, Avg={cv_s['field_avg_pct']:.1f}% ({d_cv['field_avg_pp']:+.2f}pp), All3={cv_s['all_3_exact_pct']:.1f}% | Impact vs Only: {g['opencv_impact_counts']}")
    print(f"[*] Hình 4.32: {chart_path}")
    print(f"[*] Logs     : {metrics_path}, {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
