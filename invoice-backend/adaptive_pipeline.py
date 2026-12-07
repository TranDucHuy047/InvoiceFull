import sys
import math
import cv2
import numpy as np

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')


# --- THUẬT TOÁN ĐO ĐẠC CHỈ SỐ ẢNH ---

def measure_image_metrics(gray: np.ndarray):
    """Đo đạc 3 chỉ số quan trọng: Độ sáng trung bình, Độ tương phản, và Độ nét (Laplacian)."""
    mean_brightness = float(np.mean(gray))
    std_contrast = float(np.std(gray))
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    return {
        "brightness": mean_brightness,
        "contrast": std_contrast,
        "blur_var": blur_var,
    }


def trim_dark_borders(img_bgr: np.ndarray, dark_thresh: float = 95.0, pad: int = 8) -> tuple[np.ndarray, bool]:
    """Cắt bỏ phần viền tối (bàn tối hoặc tam giác đen sinh ra sau bước xoay nghiêng)."""
    if img_bgr is None or img_bgr.size == 0:
        return img_bgr, False
    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    row_p92 = np.percentile(gray, 92, axis=1)
    col_p92 = np.percentile(gray, 92, axis=0)

    valid_rows = np.where(row_p92 >= dark_thresh)[0]
    valid_cols = np.where(col_p92 >= dark_thresh)[0]
    if valid_rows.size == 0 or valid_cols.size == 0:
        return img_bgr, False

    r0 = max(0, int(valid_rows[0]) - pad)
    r1 = min(h, int(valid_rows[-1]) + 1 + pad)
    c0 = max(0, int(valid_cols[0]) - pad)
    c1 = min(w, int(valid_cols[-1]) + 1 + pad)

    new_h = r1 - r0
    new_w = c1 - c0
    if new_h < h * 0.50 or new_w < w * 0.50:
        return img_bgr, False
    if r0 == 0 and r1 == h and c0 == 0 and c1 == w:
        return img_bgr, False
    return img_bgr[r0:r1, c0:c1], True


def auto_detect_and_crop_receipt(img_bgr: np.ndarray, margin: int = 16) -> tuple[np.ndarray, bool]:
    """Phát hiện vùng giấy hóa đơn sáng nằm trên nền bàn tối và cắt gọn, tránh cắt nhầm ảnh scan nền trắng."""
    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # Kiểm tra 4 góc ngoài (12x12 px): chỉ kích hoạt Otsu crop khi >= 3 góc tối (< 115)
    k = max(6, min(12, h // 20, w // 20))
    corner_means = [
        float(np.mean(gray[:k, :k])),
        float(np.mean(gray[:k, -k:])),
        float(np.mean(gray[-k:, :k])),
        float(np.mean(gray[-k:, -k:])),
    ]
    if sum(1 for c in corner_means if c < 115.0) < 3:
        return img_bgr, False

    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    # Bảo đảm vùng giấy là tiền cảnh trắng (255)
    thresh_corners = [int(thresh[0, 0]), int(thresh[0, -1]), int(thresh[-1, 0]), int(thresh[-1, -1])]
    if sum(1 for c in thresh_corners if c == 255) >= 3:
        thresh = cv2.bitwise_not(thresh)

    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img_bgr, False

    # Nếu phát hiện từ 2 tờ hóa đơn tách rời nằm cạnh nhau trong cùng ảnh -> KHÔNG crop bỏ mất tờ thứ 2
    large_rects = []
    for cnt in contours:
        bx, by, bw, bh = cv2.boundingRect(cnt)
        if bw >= w * 0.15 and bh >= h * 0.25 and (bw < w * 0.96 or bh < h * 0.96):
            large_rects.append((bx, by, bw, bh))
    if len(large_rects) >= 2:
        return img_bgr, False

    c = max(contours, key=cv2.contourArea)
    rx, ry, rw, rh = cv2.boundingRect(c)

    if rw >= w * 0.25 and rh >= h * 0.25 and (rw < w * 0.96 or rh < h * 0.96):
        rx = max(0, rx - margin)
        rw = min(w - rx, rw + 2 * margin)
        ry = max(0, ry - margin)
        rh = min(h - ry, rh + 2 * margin)
        return img_bgr[ry:ry + rh, rx:rx + rw], True

    return img_bgr, False


def estimate_skew_adaptive(gray: np.ndarray, max_abs_angle: float = 35.0) -> float:
    """Ước lượng góc nghiêng dòng chữ chính xác bằng HoughLinesP sau khi tăng tương phản vùng trung tâm."""
    h, w = gray.shape[:2]
    r0, r1 = int(h * 0.06), max(int(h * 0.94), int(h * 0.06) + 1)
    c0, c1 = int(w * 0.06), max(int(w * 0.94), int(w * 0.06) + 1)
    inner = gray[r0:r1, c0:c1]
    if inner.size < 100:
        inner = gray

    p2, p98 = np.percentile(inner, (2, 98))
    if p98 > p2 + 5.0:
        norm_inner = np.clip((inner.astype(np.float32) - p2) * (255.0 / (p98 - p2)), 0, 255).astype(np.uint8)
    else:
        norm_inner = inner.copy()
    norm_inner = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(norm_inner)

    blur = cv2.GaussianBlur(norm_inner, (5, 5), 0)
    edges = cv2.Canny(blur, 45, 135, apertureSize=3)
    width = norm_inner.shape[1]
    min_len = max(40, int(width * 0.15))
    lines = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180,
        threshold=max(30, int(width * 0.04)),
        minLineLength=min_len,
        maxLineGap=20,
    )

    angles = []
    if lines is not None and len(lines) > 0:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            angle = math.degrees(math.atan2(float(y2 - y1), float(x2 - x1)))
            if -max_abs_angle <= angle <= max_abs_angle:
                angles.append(angle)
    if len(angles) >= 3:
        return float(np.median(angles))

    # Fallback sang minAreaRect nếu không đủ đoạn thẳng dài
    _, bw = cv2.threshold(norm_inner, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(bw > 0))
    if len(coords) >= 80:
        rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
        angle = float(rect[-1])
        if angle > 45:
            angle -= 90
        if abs(angle) <= max_abs_angle:
            return angle
    return 0.0


def rotate_bound_clean(image: np.ndarray, angle: float) -> np.ndarray:
    """Xoay ảnh không bị mất góc và điền viền trắng sạch."""
    h, w = image.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    M = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    cos = abs(M[0, 0])
    sin = abs(M[0, 1])
    nw = int((h * sin) + (w * cos))
    nh = int((h * cos) + (w * sin))
    M[0, 2] += (nw / 2.0) - cx
    M[1, 2] += (nh / 2.0) - cy
    return cv2.warpAffine(
        image,
        M,
        (nw, nh),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


# --- PIPELINE TIỀN XỬ LÝ THÍCH ỨNG (ADAPTIVE PREPROCESSING PIPELINE) ---

def adaptive_preprocess_invoice(img_bgr: np.ndarray) -> tuple[np.ndarray, dict]:
    """
    Pipeline tiền xử lý thích ứng thế hệ mới:
    1. Auto-Crop biên tối & viền bàn (chỉ chạy khi >= 3 góc tối, không cắt hỏng ảnh scan nền trắng).
    2. Upscale thông minh cho ảnh hẹp (w < 750 -> 800px), tránh bóp nhỏ chiều ngang hóa đơn cuộn dài.
    3. Tự nắn nghiêng (Deskew) khi |angle| >= 2.0° và tỉa tam giác viền tối sau xoay.
    4. Chuẩn hóa chiếu sáng 3 vùng (Flat-Field cho ảnh tối/bóng đổ; CLAHE nhẹ cho mực nhạt; Bỏ qua nếu ảnh scan sạch).
    5. Khử mờ nhẹ có chọn lọc khi blur_var < 140.0.
    """
    if img_bgr is None or img_bgr.size == 0:
        return img_bgr, {"status": "empty_input"}

    output = img_bgr.copy()
    actions_taken = []

    # 1. TỰ ĐỘNG CẮT SÁT BIÊN TỐI / NỀN BÀN
    output, was_cropped = auto_detect_and_crop_receipt(output)
    if was_cropped:
        actions_taken.append(f"Auto_Crop_Receipt ({output.shape[1]}x{output.shape[0]})")

    # 2. UPSCALE CHỮ SIÊU NHỎ (w < 380) & GIỚI HẠN BỀ NGANG QUÁ LỚN (KHÔNG BÓP HÓA ĐƠN CUỘN DÀI)
    h, w = output.shape[:2]
    if w < 380:
        scale = 600.0 / w
        output = cv2.resize(output, (600, int(h * scale)), interpolation=cv2.INTER_CUBIC)
        actions_taken.append(f"Smart_Upscale ({w}px -> 600px, {scale:.2f}x)")
    elif w > 2200 or (max(h, w) > 4200 and w > 1400):
        scale = min(2200.0 / w, 4200.0 / max(h, w))
        output = cv2.resize(output, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        actions_taken.append(f"Downscale_Cap ({w}x{h} -> {output.shape[1]}x{output.shape[0]})")

    gray = cv2.cvtColor(output, cv2.COLOR_BGR2GRAY)

    # 3. NGƯỠNG GÓC XOAY (DESKEW THRESHOLD >= 2.0°)
    angle = estimate_skew_adaptive(gray)
    applied_angle = 0.0
    if abs(angle) >= 2.0:
        output = rotate_bound_clean(output, angle)
        applied_angle = angle
        actions_taken.append(f"Deskew ({angle:+.1f}°)")
        gray = cv2.cvtColor(output, cv2.COLOR_BGR2GRAY)
    else:
        actions_taken.append(f"Skip Deskew (|{angle:.1f}°| < 2.0°)")

    metrics = measure_image_metrics(gray)
    brightness = metrics["brightness"]
    contrast = metrics["contrast"]
    p5, p92 = [float(v) for v in np.percentile(gray, (5, 92))]

    # 4. CHUẨN HÓA CHIẾU SÁNG 3 VÙNG (KHÔNG OVER-PROCESS ẢNH SCAN SẠCH)
    if brightness < 160.0 or p92 < 210.0:
        sigma = max(25.0, min(output.shape[0], output.shape[1]) * 0.055)
        bg = cv2.GaussianBlur(gray, (0, 0), sigma)
        bg = np.maximum(bg, 20).astype(np.uint8)
        flat = cv2.divide(gray, bg, scale=248)
        lo = min(95.0, float(np.percentile(flat, 2)))
        hi = 248.0
        if hi > lo + 10.0:
            stretched = np.clip((flat.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
        else:
            stretched = flat
        clahe = cv2.createCLAHE(clipLimit=1.2, tileGridSize=(8, 8))
        restored = clahe.apply(stretched)
        output = cv2.cvtColor(restored, cv2.COLOR_GRAY2BGR)
        actions_taken.append(f"Illumination_FlatField_Restore (mean={brightness:.1f}, p92={p92:.1f})")
    elif brightness < 195.0 or contrast < 25.0:
        hsv = cv2.cvtColor(output, cv2.COLOR_BGR2HSV)
        clahe = cv2.createCLAHE(clipLimit=1.2, tileGridSize=(8, 8))
        hsv[:, :, 2] = clahe.apply(hsv[:, :, 2])
        output = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        actions_taken.append(f"Gentle_Contrast_Enhance (clip=1.2, mean={brightness:.1f})")
    else:
        actions_taken.append(f"Skip_Contrast_CleanScan (mean={brightness:.1f}, std={contrast:.1f})")

    # 5. KHỬ MỜ & TĂNG NÉT CHỌN LỌC KHI ẢNH BỊ MỜ THỰC SỰ
    gray_post = cv2.cvtColor(output, cv2.COLOR_BGR2GRAY)
    metrics_post = measure_image_metrics(gray_post)
    if metrics_post["blur_var"] < 140.0:
        smoothed = cv2.bilateralFilter(gray_post, 5, 25, 25)
        blur_layer = cv2.GaussianBlur(smoothed, (0, 0), 1.1)
        sharpened = cv2.addWeighted(smoothed, 1.45, blur_layer, -0.45, 0)
        output = cv2.cvtColor(sharpened, cv2.COLOR_GRAY2BGR)
        actions_taken.append(f"Smart_Deblur (blur_var={metrics_post['blur_var']:.1f})")

    log_meta = {
        "metrics_before": metrics,
        "p5_before": round(p5, 2),
        "p92_before": round(p92, 2),
        "applied_angle": applied_angle,
        "actions_taken": actions_taken,
    }
    return output, log_meta
