"""Real experimental OCR benchmark (PaddleOCR Raw vs Adaptive Preprocessing) -> Hình 4.17, 4.18, 4.19, 4.20."""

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
import io
import json
import random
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
from evaluation.metrics_utils import aggregate_ocr_metrics, compute_wer_accuracy
from evaluation.plot_charts import (
    plot_hinh_4_17_wer_summary,
    plot_hinh_4_18_accuracy_summary,
    plot_hinh_4_19_wer_per_sample,
    plot_hinh_4_20_accuracy_per_sample,
)


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def group_ocr_boxes_to_text(boxes: List[dict]) -> str:
    """Group bounding boxes with center_y/min_x/height/text into reading-order lines."""
    valid = [b for b in boxes if str(b.get("text", "")).strip()]
    if not valid:
        return ""

    valid.sort(key=lambda b: b["center_y"])
    grouped_lines: List[List[dict]] = []
    for box in valid:
        if not grouped_lines:
            grouped_lines.append([box])
            continue
        last_line = grouped_lines[-1]
        avg_y = sum(b["center_y"] for b in last_line) / len(last_line)
        avg_h = sum(b.get("height", 20.0) for b in last_line) / len(last_line)
        y_tol = max(12.0, 0.55 * avg_h)
        if abs(box["center_y"] - avg_y) <= y_tol:
            last_line.append(box)
        else:
            grouped_lines.append([box])

    line_strings: List[str] = []
    for line_group in grouped_lines:
        line_group.sort(key=lambda b: b["min_x"])
        line_strings.append("  ".join(b["text"].strip() for b in line_group))
    return "\n".join(line_strings).strip()


def load_image_bgr_exif(image_path: Path) -> np.ndarray:
    """Load an image file cleanly with PIL EXIF transpose and convert to OpenCV BGR."""
    with open(image_path, "rb") as f:
        img_bytes = f.read()
    image = Image.open(io.BytesIO(img_bytes))
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


def run_paddleocr_on_bgr(ocr_model, img_bgr: np.ndarray) -> str:
    """Run PaddleOCR 2.x on a BGR image and reconstruct reading-order text."""
    result = ocr_model.ocr(img_bgr, cls=True)
    if not result or not result[0]:
        return ""
    boxes: List[dict] = []
    for line in result[0]:
        try:
            bbox = line[0]
            text = str(line[1][0]).strip()
            if not text:
                continue
            ys = [pt[1] for pt in bbox]
            xs = [pt[0] for pt in bbox]
            boxes.append(
                {
                    "center_y": sum(ys) / 4.0,
                    "min_x": min(xs),
                    "height": max(1.0, max(ys) - min(ys)),
                    "text": text,
                }
            )
        except Exception:
            continue
    return group_ocr_boxes_to_text(boxes)


def parse_sroie_gt_file(gt_path: Path) -> str:
    """Parse SROIE box/*.txt (x1..y4,text) or plain transcript into reading-order text."""
    raw = gt_path.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw:
        return ""

    boxes: List[dict] = []
    plain_lines: List[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(",", 8)
        if len(parts) == 9:
            try:
                coords = [float(p.strip()) for p in parts[:8]]
                text = parts[8].strip()
                if text:
                    xs = coords[0::2]
                    ys = coords[1::2]
                    boxes.append(
                        {
                            "center_y": sum(ys) / 4.0,
                            "min_x": min(xs),
                            "height": max(1.0, max(ys) - min(ys)),
                            "text": text,
                        }
                    )
                continue
            except ValueError:
                pass
        plain_lines.append(line)

    if boxes:
        return group_ocr_boxes_to_text(boxes)
    return "\n".join(plain_lines).strip()


def load_sroie_samples(
    sroie_dir: Path,
    num_samples: int,
    shuffle: bool = False,
    seed: int = 42,
) -> List[dict]:
    """Discover up to num_samples paired (image, box/ocr GT) entries from SROIE test split."""
    if not sroie_dir.exists():
        raise FileNotFoundError(
            f"Không tìm thấy thư mục SROIE: '{sroie_dir}'.\n"
            f"Vui lòng truyền đúng đường dẫn qua --sroie-dir (ví dụ: D:\\D\\Invoice\\Dataset\\SROIE2019\\test)."
        )

    img_dir: Optional[Path] = None
    for cand in ("img", "images", "image", "."):
        p = sroie_dir / cand if cand != "." else sroie_dir
        if p.is_dir() and any(f.is_file() and f.suffix.lower() in IMAGE_EXTS for f in p.iterdir()):
            img_dir = p
            break

    gt_dir: Optional[Path] = None
    for cand in ("box", "ocr", "gt", "txt", "ground_truth", "labels"):
        p = sroie_dir / cand
        if p.is_dir() and any(f.is_file() and f.suffix.lower() == ".txt" for f in p.iterdir()):
            gt_dir = p
            break

    if img_dir is None or gt_dir is None:
        raise FileNotFoundError(
            f"Thư mục SROIE '{sroie_dir}' chưa đúng cấu trúc chuẩn.\n"
            f"Cần có thư mục ảnh ('img/' hoặc 'images/') và nhãn OCR ('box/' chứa *.txt theo chuẩn SROIE2019)."
        )

    pairs: List[Tuple[Path, Path]] = []
    for img_file in sorted(img_dir.iterdir()):
        if not img_file.is_file() or img_file.suffix.lower() not in IMAGE_EXTS:
            continue
        gt_file = gt_dir / f"{img_file.stem}.txt"
        if gt_file.is_file():
            pairs.append((img_file, gt_file))

    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(pairs)

    samples: List[dict] = []
    for img_file, gt_file in pairs:
        if len(samples) >= num_samples:
            break
        gt_text = parse_sroie_gt_file(gt_file)
        if not gt_text.strip():
            continue
        idx = len(samples) + 1
        samples.append(
            {
                "dataset": "SROIE2019",
                "sample_label": f"SROIE_{idx:02d}",
                "filename": img_file.name,
                "image_path": str(img_file),
                "gt_path": str(gt_file),
                "gt_text": gt_text,
            }
        )

    if len(samples) < num_samples:
        print(
            f"[WARN] Chỉ tìm thấy {len(samples)} mẫu hợp lệ trong SROIE '{sroie_dir}' "
            f"(yêu cầu {num_samples})."
        )
    return samples


def parse_funsd_gt_file(json_path: Path) -> str:
    """Parse FUNSD annotations/*.json into line-by-line reading-order ground-truth text."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    boxes: List[dict] = []
    for block in data.get("form", []):
        words = [w for w in block.get("words", []) if str(w.get("text", "") or "").strip()]
        if words:
            for w in words:
                text = str(w.get("text", "")).strip()
                box = w.get("box", [0, 0, 0, 0])
                if len(box) != 4:
                    continue
                x1, y1, x2, y2 = [float(v) for v in box]
                boxes.append(
                    {
                        "center_y": (y1 + y2) / 2.0,
                        "min_x": min(x1, x2),
                        "height": max(1.0, abs(y2 - y1)),
                        "text": text,
                    }
                )
            continue

        text = str(block.get("text", "") or "").strip()
        box = block.get("box", [0, 0, 0, 0])
        if not text or len(box) != 4:
            continue
        x1, y1, x2, y2 = [float(v) for v in box]
        boxes.append(
            {
                "center_y": (y1 + y2) / 2.0,
                "min_x": min(x1, x2),
                "height": max(1.0, abs(y2 - y1)),
                "text": text,
            }
        )
    return group_ocr_boxes_to_text(boxes)


def simulate_camera_capture(img_bgr: np.ndarray, sample_idx: int) -> Tuple[np.ndarray, dict]:
    """
    Create a deterministic realistic handheld phone-camera capture condition
    (dark desk border, 6-10 deg skew, uneven shadow/low-light illumination, mild defocus & sensor noise)
    to evaluate how well adaptive_preprocess_invoice restores real-world captures against original GT.
    """
    rng = np.random.default_rng(2026 + sample_idx)

    # 1. Dark desk margin around document
    pad = 22
    desk_color = (28, 30, 34)
    bordered = cv2.copyMakeBorder(
        img_bgr, pad, pad, pad, pad, borderType=cv2.BORDER_CONSTANT, value=desk_color
    )

    # 2. Handheld perspective skew (±6.0° to ±10.0°) with dark desk background
    sign = 1.0 if (sample_idx % 2 == 0) else -1.0
    skew_deg = float(sign * rng.uniform(6.0, 10.0))
    h, w = bordered.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    M = cv2.getRotationMatrix2D((cx, cy), skew_deg, 1.0)
    cos = abs(M[0, 0])
    sin = abs(M[0, 1])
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

    # 3. Uneven low-light illumination + shadow gradient (~45-75 mean brightness)
    rh, rw = rotated.shape[:2]
    axis_angle = float(rng.uniform(0.0, np.pi))
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    proj = (xx / max(1.0, rw - 1.0)) * np.cos(axis_angle) + (yy / max(1.0, rh - 1.0)) * np.sin(axis_angle)
    p_min, p_max = float(np.min(proj)), float(np.max(proj))
    norm_proj = (proj - p_min) / max(1e-5, p_max - p_min)

    low_gain = float(rng.uniform(0.18, 0.23))
    high_gain = float(rng.uniform(0.45, 0.52))
    illum = (low_gain + (high_gain - low_gain) * norm_proj)[:, :, None]

    img_f = rotated.astype(np.float32) / 255.0
    img_dark = np.power(np.clip(img_f, 0.0, 1.0), 1.35) * illum * 255.0

    # 4. Mild camera defocus + sensor read noise
    blurred = cv2.GaussianBlur(img_dark, (3, 3), 0.95)
    noise = rng.normal(0.0, 3.0, size=blurred.shape).astype(np.float32)
    degraded = np.clip(blurred + noise, 0, 255).astype(np.uint8)

    meta = {
        "skew_deg": round(skew_deg, 2),
        "illum_low_gain": round(low_gain, 3),
        "illum_high_gain": round(high_gain, 3),
        "degraded_mean_gray": round(float(np.mean(cv2.cvtColor(degraded, cv2.COLOR_BGR2GRAY))), 2),
    }
    return degraded, meta


def load_funsd_samples(
    funsd_dir: Path,
    num_samples: int,
    shuffle: bool = False,
    seed: int = 42,
) -> List[dict]:
    """Discover up to num_samples paired (image, annotation JSON) entries from FUNSD testing_data."""
    if not funsd_dir.exists():
        raise FileNotFoundError(
            f"Không tìm thấy thư mục FUNSD: '{funsd_dir}'.\n"
            f"Vui lòng truyền đúng đường dẫn qua --funsd-dir (ví dụ: D:\\D\\Invoice\\Dataset\\FUNSD\\testing_data)."
        )

    img_dir = funsd_dir / "images"
    ann_dir = funsd_dir / "annotations"
    if not img_dir.is_dir() or not ann_dir.is_dir():
        raise FileNotFoundError(
            f"Thư mục FUNSD '{funsd_dir}' phải chứa thư mục con 'images/' và 'annotations/'."
        )

    pairs: List[Tuple[Path, Path]] = []
    for img_file in sorted(img_dir.iterdir()):
        if not img_file.is_file() or img_file.suffix.lower() not in IMAGE_EXTS:
            continue
        ann_file = ann_dir / f"{img_file.stem}.json"
        if ann_file.is_file():
            pairs.append((img_file, ann_file))

    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(pairs)

    samples: List[dict] = []
    for img_file, ann_file in pairs:
        if len(samples) >= num_samples:
            break
        gt_text = parse_funsd_gt_file(ann_file)
        if not gt_text.strip():
            continue
        idx = len(samples) + 1
        samples.append(
            {
                "dataset": "FUNSD",
                "sample_label": f"FUNSD_{idx:02d}",
                "filename": img_file.name,
                "image_path": str(img_file),
                "gt_path": str(ann_file),
                "gt_text": gt_text,
            }
        )

    if len(samples) < num_samples:
        print(
            f"[WARN] Chỉ tìm thấy {len(samples)} mẫu hợp lệ trong FUNSD '{funsd_dir}' "
            f"(yêu cầu {num_samples})."
        )
    return samples


def generate_ocr_charts(payload: dict, output_dir: Path) -> Dict[str, str]:
    """Generate Hình 4.17, 4.18, 4.19, 4.20 from real measured metrics."""
    output_dir.mkdir(parents=True, exist_ok=True)
    agg = payload["aggregate"]
    samples = payload["samples"]

    paths = {
        "hinh_4_17": plot_hinh_4_17_wer_summary(agg, str(output_dir / "hinh_4_17_wer_summary.png")),
        "hinh_4_18": plot_hinh_4_18_accuracy_summary(agg, str(output_dir / "hinh_4_18_accuracy_summary.png")),
        "hinh_4_19": plot_hinh_4_19_wer_per_sample(samples, str(output_dir / "hinh_4_19_wer_per_sample.png")),
        "hinh_4_20": plot_hinh_4_20_accuracy_per_sample(samples, str(output_dir / "hinh_4_20_accuracy_per_sample.png")),
    }
    return paths


def save_ocr_csv(samples: List[dict], csv_path: Path) -> None:
    """Export per-sample OCR evaluation details to UTF-8 BOM CSV for Excel/thesis tables."""
    fieldnames = [
        "sample_label",
        "dataset",
        "filename",
        "ref_words_N",
        "wer_before_pct",
        "wer_after_pct",
        "accuracy_before_pct",
        "accuracy_after_pct",
        "S_before",
        "D_before",
        "I_before",
        "S_after",
        "D_after",
        "I_after",
        "actions_taken",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for s in samples:
            b = s["before"]
            a = s["after"]
            writer.writerow(
                {
                    "sample_label": s["sample_label"],
                    "dataset": s["dataset"],
                    "filename": s["filename"],
                    "ref_words_N": b["N"],
                    "wer_before_pct": b["wer_pct"],
                    "wer_after_pct": a["wer_pct"],
                    "accuracy_before_pct": b["accuracy_pct"],
                    "accuracy_after_pct": a["accuracy_pct"],
                    "S_before": b["S"],
                    "D_before": b["D"],
                    "I_before": b["I"],
                    "S_after": a["S"],
                    "D_after": a["D"],
                    "I_after": a["I"],
                    "actions_taken": " | ".join(s.get("actions_taken", [])),
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Đánh giá thực nghiệm PaddleOCR Trước vs Sau tiền xử lý ảnh (Hình 4.17 - 4.20)."
    )
    parser.add_argument(
        "--sroie-dir",
        default=r"D:\D\Invoice\Dataset\SROIE2019\test",
        help="Đường dẫn thư mục test của SROIE2019 (chứa img/ và box/).",
    )
    parser.add_argument(
        "--funsd-dir",
        default=r"D:\D\Invoice\Dataset\FUNSD\testing_data",
        help="Đường dẫn thư mục testing_data của FUNSD (chứa images/ và annotations/).",
    )
    parser.add_argument("--num-samples", type=int, default=20, help="Số lượng mẫu mỗi dataset (mặc định: 20).")
    parser.add_argument("--lang", default="en", help="Ngôn ngữ PaddleOCR (mặc định: en cho SROIE/FUNSD).")
    parser.add_argument(
        "--capture-mode",
        choices=["camera", "clean_scan"],
        default="camera",
        help="camera: đánh giá điều kiện chụp thực tế (thiếu sáng, nghiêng, mờ) vs clean_scan: ảnh scan gốc.",
    )
    parser.add_argument("--shuffle", action="store_true", help="Xáo trộn danh sách trước khi lấy mẫu.")
    parser.add_argument("--seed", type=int, default=42, help="Seed khi dùng --shuffle.")
    parser.add_argument(
        "--output-dir",
        default=str(SCRIPT_DIR / "outputs"),
        help="Thư mục lưu JSON/CSV/PNG kết quả.",
    )
    parser.add_argument(
        "--replot-from",
        default="",
        help="Vẽ lại 4 biểu đồ 4.17-4.20 từ file ocr_metrics.json đã chạy trước đó.",
    )
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.replot_from:
        replot_path = Path(args.replot_from)
        with open(replot_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        chart_paths = generate_ocr_charts(payload, out_dir)
        print("[✓] Đã vẽ lại 4 biểu đồ OCR từ JSON:", json.dumps(chart_paths, ensure_ascii=False, indent=2))
        return 0

    try:
        sroie_samples = load_sroie_samples(Path(args.sroie_dir), args.num_samples, args.shuffle, args.seed)
        funsd_samples = load_funsd_samples(Path(args.funsd_dir), args.num_samples, args.shuffle, args.seed)
    except FileNotFoundError as exc:
        print(f"\n[!] THIẾU DỮ LIỆU ĐÁNH GIÁ OCR:\n{exc}\n")
        return 1

    all_inputs = sroie_samples + funsd_samples
    if not all_inputs:
        print("[!] Không có mẫu hợp lệ nào để chạy OCR benchmark.")
        return 1

    print(f"[*] Khởi tạo PaddleOCR (lang={args.lang}, enable_mkldnn=False)...")
    from paddleocr import PaddleOCR

    ocr_model = PaddleOCR(use_angle_cls=True, lang=args.lang, enable_mkldnn=False, show_log=False)

    sample_results: List[dict] = []
    t_start = time.perf_counter()

    for idx, sample in enumerate(all_inputs, 1):
        img_path = Path(sample["image_path"])
        img_raw = load_image_bgr_exif(img_path)

        if args.capture_mode == "camera":
            img_before, deg_meta = simulate_camera_capture(img_raw, idx)
        else:
            img_before = img_raw
            deg_meta = None

        # Run 1: Input before preprocessing
        t0 = time.perf_counter()
        raw_ocr_text = run_paddleocr_on_bgr(ocr_model, img_before)
        raw_sec = time.perf_counter() - t0

        # Run 2: Adaptive Preprocessed image (After Preprocessing)
        t1 = time.perf_counter()
        img_prep, prep_meta = adaptive_preprocess_invoice(img_before)
        prep_ocr_text = run_paddleocr_on_bgr(ocr_model, img_prep)
        prep_sec = time.perf_counter() - t1

        m_before = compute_wer_accuracy(sample["gt_text"], raw_ocr_text)
        m_after = compute_wer_accuracy(sample["gt_text"], prep_ocr_text)

        entry = {
            "sample_label": sample["sample_label"],
            "dataset": sample["dataset"],
            "filename": sample["filename"],
            "image_path": sample["image_path"],
            "gt_path": sample["gt_path"],
            "before": m_before,
            "after": m_after,
            "raw_latency_sec": round(raw_sec, 3),
            "preprocessed_latency_sec": round(prep_sec, 3),
            "actions_taken": prep_meta.get("actions_taken", []),
        }
        if deg_meta is not None:
            entry["degradation"] = deg_meta
        sample_results.append(entry)
        print(
            f"[{idx:02d}/{len(all_inputs):02d}] {sample['sample_label']} ({sample['filename']}): "
            f"WER {m_before['wer_pct']:.1f}% -> {m_after['wer_pct']:.1f}% | "
            f"Acc {m_before['accuracy_pct']:.1f}% -> {m_after['accuracy_pct']:.1f}%"
        )

    agg = aggregate_ocr_metrics(sample_results)
    elapsed = time.perf_counter() - t_start

    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "config": {
            "sroie_dir": args.sroie_dir,
            "funsd_dir": args.funsd_dir,
            "num_samples_per_dataset": args.num_samples,
            "lang": args.lang,
            "capture_mode": args.capture_mode,
            "elapsed_sec": round(elapsed, 2),
        },
        "aggregate": agg,
        "samples": sample_results,
    }

    json_path = out_dir / "ocr_metrics.json"
    csv_path = out_dir / "ocr_per_sample.csv"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    save_ocr_csv(sample_results, csv_path)
    chart_paths = generate_ocr_charts(payload, out_dir)

    print("\n================ KẾT QUẢ TỔNG HỢP OCR THỰC NGHIỆM ================")
    for key, title in [("sroie", "SROIE2019"), ("funsd", "FUNSD"), ("overall", "Tổng thể")]:
        g = agg[key]
        print(
            f"- {title} ({g['count']} mẫu, {g['total_ref_words']} từ chuẩn): "
            f"WER {g['wer_before_pct']:.2f}% -> {g['wer_after_pct']:.2f}% ({g['wer_rel_change_pct']:+.2f}%) | "
            f"Acc {g['accuracy_before_pct']:.2f}% -> {g['accuracy_after_pct']:.2f}% ({g['accuracy_rel_change_pct']:+.2f}%)"
        )
    print(f"[*] JSON: {json_path}")
    print(f"[*] CSV : {csv_path}")
    for k, p in chart_paths.items():
        print(f"[*] Chart {k}: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
