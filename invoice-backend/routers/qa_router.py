import os
import json
import time
import unicodedata
import datetime
import re
from fastapi import APIRouter, Depends

# Import định dạng dữ liệu
from schemas import QA_Request, Global_QA_Request, QA_Response, QA_Data

# Import xác thực người dùng
from auth import get_current_user

# Import các hàm truy vấn Weaviate và biến lưu lịch sử chat
from database import (
    BASE_DIR,
    get_invoice_by_id, 
    search_relevant_items, 
    global_search_invoices, 
    global_search_items,
    get_all_active_items_for_user,
    get_all_invoices_sorted,
    chat_history_db,
    save_chat_history
)

# Import service gọi AI & Đa tiền tệ
from llm_service import call_llm_with_retry
from currency_service import (
    normalize_currency_code,
    get_rate_to_vnd,
    convert_to_vnd,
    format_currency_amount,
    format_vnd,
    format_amount_with_vnd,
    enrich_invoice_currency_fields,
)

# Khởi tạo Router
router = APIRouter()

OUT_OF_SCOPE_RESPONSE = (
    "Xin lỗi, tôi là trợ lý AI chuyên về tra cứu hóa đơn, tài liệu biểu mẫu và quản lý chi tiêu. "
    "Tôi chỉ có thể hỗ trợ các câu hỏi liên quan đến hóa đơn, tài liệu biểu mẫu, sản phẩm, cửa hàng và lịch sử chi tiêu của bạn. "
    "Vui lòng đặt câu hỏi liên quan đến chứng từ hoặc tài liệu nhé!"
)

def _remove_diacritics(s: str) -> str:
    if not s:
        return ""
    s = str(s).replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode("utf-8").lower()

def check_unauthorized_user_query(question: str, current_username: str):
    """
    Cơ chế bảo mật & phân quyền: Ngăn chặn người dùng tra cứu thông tin của tài khoản khác.
    """
    if not current_username:
        return None
        
    q_norm = _remove_diacritics(question).strip()
    curr_norm = _remove_diacritics(current_username).strip()
    
    # 1. Các cụm từ hỏi chung về người khác / tài khoản khác
    generic_other_keywords = [
        "tai khoan khac", "user khac", "nguoi khac", "nguoi dung khac", 
        "ai khac", "tai khoan nguoi khac", "hoa don cua nguoi khac", 
        "tat ca nguoi dung", "tat ca user", "cac user khac", "cac tai khoan khac"
    ]
    if any(kw in q_norm for kw in generic_other_keywords):
        return (
            f"Vì lý do bảo mật và bảo vệ quyền riêng tư dữ liệu, bạn chỉ có thể tra cứu hóa đơn và dữ liệu của chính tài khoản của bạn ({current_username}). "
            "Hệ thống không hỗ trợ xem hoặc tra cứu thông tin của tài khoản khác."
        )
        
    # 2. Các mẫu hỏi trực tiếp về tài khoản/người dùng cụ thể (KHÔNG bắt từ "khách hàng" vì đó là người mua trên hóa đơn)
    patterns = [
        r'(?:tai khoan|user|account)(?:\s+cua)?\s+([a-zA-Z0-9_\-\.]+)',
        r'(?:hoa don|chi tieu|thong tin)\s+cua\s+(?:tai khoan|user|nguoi dung)\s+([a-zA-Z0-9_\-\.]+)',
        r'(?:xem|tra cuu|tim|cho toi biet|kiem tra)\s+(?:thong tin\s+)?(?:tai khoan|user|account)(?:\s+cua)?\s+([a-zA-Z0-9_\-\.]+)'
    ]
    
    ignore_words = {
        "toi", "minh", "nay", "hien tai", "tat ca", "cac", "nhung", "mot", "1", "ban", 
        "cua", "em", "anh", "chi", "toan bo", "he thong", "app", "ung dung", "khach",
        "hang", "da", "mua", "thanh", "toan", "tieu", "co", "khong", "la", "tren",
        "trong", "hoa", "don", "do", "duoc", "phai", "tra", "nhan", "lai", "gop"
    }
    
    for pat in patterns:
        matches = re.finditer(pat, q_norm)
        for m in matches:
            target_user = m.group(1).strip()
            if target_user in ignore_words:
                continue
            if target_user != curr_norm:
                return (
                    f"Vì lý do bảo mật và bảo vệ quyền riêng tư dữ liệu, bạn chỉ có thể tra cứu hóa đơn và chi tiêu của chính tài khoản của bạn ({current_username}). "
                    f"Hệ thống không hỗ trợ xem hoặc tra cứu thông tin của tài khoản khác ('{target_user}')."
                )
                
    return None


def clean_answer_text(text: str) -> str:
    """Chuẩn hóa câu trả lời của AI: giữ nguyên định dạng Markdown **in đậm** và danh sách gạch đầu dòng '- ' để hiển thị đẹp mắt."""
    if not text:
        return ""
    cleaned = text.replace("***", "**").strip()
    raw_lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not raw_lines:
        return cleaned

    formatted_lines = []
    for line in raw_lines:
        line = re.sub(r'^\*\s+', '- ', line)
        line = re.sub(r'\s{2,}', ' ', line).strip()
        if line:
            formatted_lines.append(line)

    return "\n".join(formatted_lines).strip()


def _fmt_vnd(val: float) -> str:
    return format_vnd(val)


def _fmt_item_money(val: float, currency: str = "VND", rate: float = 1.0) -> str:
    curr = normalize_currency_code(currency)
    if curr == "VND":
        return format_vnd(val)
    return format_amount_with_vnd(val, curr, rate)


def build_invoice_analytics_context(
    items: list,
    invoice_type: str = "Other",
    currency: str = "VND",
    exchange_rate: float = 1.0,
    mixed_currencies: bool = False,
) -> str:
  """Tính toán chính xác bằng Python cho cả Hóa đơn đa tiền tệ (SROIE) và Tài liệu Biểu mẫu (FUNSD)."""
  if not items:
    return "Không có thông tin chi tiết món hàng / trường dữ liệu."

  base_curr = normalize_currency_code(currency)
  base_rate = 1.0 if base_curr == "VND" else (float(exchange_rate) if exchange_rate and float(exchange_rate) > 1.0 else get_rate_to_vnd(base_curr))

  valid_items = []
  for item in items:
    name = str(item.get("item_name", "") or "").strip()
    if not name:
      continue
    it_curr = normalize_currency_code(item.get("currency") or base_curr)
    it_rate = float(item.get("exchange_rate") or (base_rate if it_curr == base_curr else get_rate_to_vnd(it_curr)))
    qty_f = float(item.get("quantity", 1) if item.get("quantity") is not None else 1)
    qty = int(qty_f) if qty_f == int(qty_f) else round(qty_f, 3)
    tot = float(item.get("total_price", 0.0) or 0.0)
    unit = float(item.get("unit_price", 0.0) or 0.0)
    if unit <= 0 and tot > 0 and qty > 0:
      unit = round(tot / qty, 2)
    elif tot <= 0 and unit > 0 and qty > 0:
      tot = round(unit * qty, 2)
    unit_vnd = convert_to_vnd(unit, it_curr, it_rate)
    tot_vnd = convert_to_vnd(tot, it_curr, it_rate)
    valid_items.append({
        "item_name": name,
        "quantity": qty,
        "unit_price": unit,
        "total_price": tot,
        "unit_price_vnd": unit_vnd,
        "total_price_vnd": tot_vnd,
        "currency": it_curr,
        "exchange_rate": it_rate,
    })

  if not valid_items:
    return "Không có thông tin chi tiết món hàng / trường dữ liệu."

  # Nếu là Tài liệu / Biểu mẫu (FUNSD) hoặc tất cả các mục đều có giá = 0
  is_doc_form = invoice_type == "Document/Form" or all(
      x["total_price"] <= 0 and x["unit_price"] <= 0 for x in valid_items
  )
  if is_doc_form:
    lines_str = (
        f"DANH SÁCH CÁC TRƯỜNG THÔNG TIN (KEY - VALUE) TRÊN TÀI LIỆU / BIỂU"
        f" MẪU ({len(valid_items)} trường):\n"
    )
    for idx, x in enumerate(valid_items, 1):
      lines_str += f"   - Trường {idx}: {x['item_name']}\n"
    return lines_str

  line_items_count = len(valid_items)
  total_units_count = sum(x["quantity"] for x in valid_items)
  total_items_amount = sum(x["total_price"] for x in valid_items)
  total_items_vnd = sum(x["total_price_vnd"] for x in valid_items)

  lines_str = "1. DANH SÁCH TỪNG DÒNG HÀNG (LINE ITEMS) TRÊN HÓA ĐƠN:\n"
  for idx, x in enumerate(valid_items, 1):
    lines_str += (
        f"   - Dòng {idx}: {x['item_name']} | Số lượng: {x['quantity']} |"
        f" Đơn giá: {_fmt_item_money(x['unit_price'], x['currency'], x['exchange_rate'])} | Thành tiền:"
        f" {_fmt_item_money(x['total_price'], x['currency'], x['exchange_rate'])}\n"
    )

  # Gộp các dòng trùng tên (sắp xếp theo giá trị quy đổi VNĐ để chính xác cả khi nhiều ngoại tệ)
  grouped_map = {}
  for x in valid_items:
    key = x["item_name"].upper().strip()
    if key not in grouped_map:
      grouped_map[key] = {
          "item_name": x["item_name"],
          "line_count": 0,
          "total_quantity": 0,
          "unit_price": x["unit_price"],
          "unit_price_vnd": x["unit_price_vnd"],
          "total_spend": 0.0,
          "total_spend_vnd": 0.0,
          "currency": x["currency"],
          "exchange_rate": x["exchange_rate"],
      }
    grouped_map[key]["line_count"] += 1
    grouped_map[key]["total_quantity"] += x["quantity"]
    grouped_map[key]["total_spend"] += x["total_price"]
    grouped_map[key]["total_spend_vnd"] += x["total_price_vnd"]
    if x["unit_price_vnd"] > grouped_map[key]["unit_price_vnd"]:
      grouped_map[key]["unit_price"] = x["unit_price"]
      grouped_map[key]["unit_price_vnd"] = x["unit_price_vnd"]
      grouped_map[key]["currency"] = x["currency"]
      grouped_map[key]["exchange_rate"] = x["exchange_rate"]
    if mixed_currencies and grouped_map[key]["currency"] != x["currency"]:
      grouped_map[key]["currency"] = "VND"
      grouped_map[key]["total_spend"] = grouped_map[key]["total_spend_vnd"]

  unique_products_count = len(grouped_map)
  grouped_list = sorted(
      grouped_map.values(),
      key=lambda g: (g["total_spend_vnd"], g["unit_price_vnd"]),
      reverse=True,
  )

  grouped_str = (
      "\n2. BẢNG THỐNG KÊ SAU KHI GỘP CÁC DÒNG TRÙNG TÊN (SẮP XẾP THEO TỔNG"
      " TIỀN CHI TIÊU TỪ CAO XUỐNG THẤP):\n"
  )
  for rank, g in enumerate(grouped_list, 1):
    unit_disp = _fmt_vnd(g["unit_price_vnd"]) if mixed_currencies else _fmt_item_money(g["unit_price"], g["currency"], g["exchange_rate"])
    spend_disp = _fmt_vnd(g["total_spend_vnd"]) if (mixed_currencies or g["currency"] == "VND") else _fmt_item_money(g["total_spend"], g["currency"], g["exchange_rate"])
    grouped_str += (
        f"   - Hạng {rank}: {g['item_name']} | Xuất hiện: {g['line_count']}"
        f" dòng | Tổng số lượng: {g['total_quantity']} phần | Đơn giá:"
        f" {unit_disp}/phần | TỔNG TIỀN (sau khi gộp):"
        f" {spend_disp}\n"
    )

  by_unit_price = sorted(
      grouped_map.values(), key=lambda g: g["unit_price_vnd"], reverse=True
  )
  highest_unit = by_unit_price[0]
  lowest_unit = by_unit_price[-1]
  top_spend_grouped = grouped_list[0]
  second_spend_grouped = grouped_list[1] if len(grouped_list) > 1 else None

  all_sum_str = (
      _fmt_vnd(total_items_vnd)
      if mixed_currencies
      else _fmt_item_money(total_items_amount, base_curr, base_rate)
  )
  top_spend_str = (
      _fmt_vnd(top_spend_grouped["total_spend_vnd"])
      if mixed_currencies
      else _fmt_item_money(top_spend_grouped["total_spend"], top_spend_grouped["currency"], top_spend_grouped["exchange_rate"])
  )
  top_unit_str = (
      _fmt_item_money(top_spend_grouped["unit_price"], top_spend_grouped["currency"], top_spend_grouped["exchange_rate"])
  )
  second_spend_str = (
      (
          _fmt_vnd(second_spend_grouped["total_spend_vnd"])
          if mixed_currencies
          else _fmt_item_money(second_spend_grouped["total_spend"], second_spend_grouped["currency"], second_spend_grouped["exchange_rate"])
      )
      if second_spend_grouped
      else ""
  )

  summary_str = (
      "\n3. CHỈ SỐ THỐNG KÊ TỔNG HỢP CHÍNH XÁC 100% (BẮT BUỘC DÙNG SỐ LIỆU"
      " NÀY KHI TRẢ LỜI):\n"
      f"   - Tổng số dòng hàng (line items) trên hóa đơn: {line_items_count}"
      " dòng hàng.\n"
      "   - Số loại sản phẩm khác nhau (unique products):"
      f" {unique_products_count} loại sản phẩm.\n"
      f"   - Tổng số lượng đơn vị hàng hóa (tổng số món): {total_units_count}"
      " món (đơn vị hàng hóa).\n"
      f"   - Tổng thành tiền của tất cả {line_items_count} dòng hàng:"
      f" {all_sum_str}.\n"
      "   - Loại sản phẩm khách hàng chi nhiều tiền nhất (khi gộp các dòng"
      f" trùng tên lại): {top_spend_grouped['item_name']} với tổng số tiền là"
      f" {top_spend_str}"
      f" ({top_spend_grouped['total_quantity']} phần x"
      f" {top_unit_str}, xuất hiện ở"
      f" {top_spend_grouped['line_count']} dòng)"
      + (
          f", cao hơn {second_spend_grouped['item_name']}"
          f" ({second_spend_str}).\n"
          if second_spend_grouped
          else ".\n"
      )
      + "   - Sản phẩm có đơn giá (1 đơn vị) cao nhất trên hóa đơn:"
      f" {highest_unit['item_name']} với đơn giá"
      f" {_fmt_item_money(highest_unit['unit_price'], highest_unit['currency'], highest_unit['exchange_rate'])}.\n"
      + "   - Sản phẩm có đơn giá (1 đơn vị) thấp nhất trên hóa đơn:"
      f" {lowest_unit['item_name']} với đơn giá"
      f" {_fmt_item_money(lowest_unit['unit_price'], lowest_unit['currency'], lowest_unit['exchange_rate'])}.\n"
  )

  return lines_str + grouped_str + summary_str

def is_out_of_scope_question(q: str) -> bool:
    """Phát hiện sớm các câu hỏi ngoài phạm vi hóa đơn/chi tiêu/tài liệu biểu mẫu (viết code, giải toán, làm thơ...)"""
    q_norm = _remove_diacritics(q).strip()
    
    # Từ khóa ngoài phạm vi rõ ràng
    out_of_scope_keywords = [
        "code", "python", "javascript", "viet code", "lap trinh", "viet ham", "viet class",
        "html", "css", "c++", "java", "thuat toan", "bai tho", "lam tho", "ke chuyen",
        "thoi tiet", "dich tieng", "tap lam van", "giai toan", "tro chuyen"
    ]
    
    # Từ khóa cụ thể liên quan đến hóa đơn (SROIE) và tài liệu / biểu mẫu (FUNSD)
    invoice_keywords = [
        "hoa don", "chi tieu", "mua sam", "cua hang", "quan an", "tong tien", 
        "san pham", "mon hang", "gia tien", "vat", "thue", "voucher", "giam gia",
        "tai lieu", "bieu mau", "phieu", "don", "dang ky", "thong tin", "nguoi dang ky",
        "nguoi thuc hien", "ho ten", "chu ky", "checkbox", "muc", "truong",
        "compound", "investigator", "source", "form", "document"
    ]
    
    has_out = any(re.search(r'\b' + re.escape(w) + r'\b', q_norm) for w in out_of_scope_keywords)
    has_inv = any(re.search(r'\b' + re.escape(w) + r'\b', q_norm) for w in invoice_keywords)
    
    return has_out and not has_inv

OLDEST_TIME_KEYWORDS = [
    "cu nhat", "dau tien", "lan dau", "lau nhat", "som nhat",
    "oldest", "first invoice", "earliest",
]

TIME_KEYWORDS = [
    "gan nhat", "moi nhat", "cu nhat", "dau tien", "cuoi cung", "gan day", "moi day",
    "vua moi", "vua xong", "vua roi", "vua quet", "vua tai", "truoc do", "lan cuoi", "lan dau",
    "lau nhat", "som nhat", "muon nhat", "nay gio", "dao nay", "dao gan day",
    "hom nay", "hom qua", "hom kia", "sang nay", "trua nay", "chieu nay", "toi nay", "toi qua", "dem qua",
    "tuan nay", "tuan truoc", "tuan qua", "thang nay", "thang truoc", "thang qua", "dau thang", "cuoi thang",
    "nam nay", "nam ngoai", "nam truoc", "quy nay", "quy truoc",
    "theo ngay", "theo thang", "theo nam", "theo thoi gian", "sap xep theo ngay",
    "lich su mua", "lich su chi tieu", "tu ngay", "den ngay",
    "latest", "newest", "oldest", "earliest", "recent", "recently", "yesterday", "today",
    "last week", "last month", "this week", "this month", "this year", "first invoice", "last invoice",
]

TIME_REGEX_PATTERNS = [
    r'\bthang\s*(?:0?[1-9]|1[0-2])\b',
    r'\bquy\s*[1-4]\b',
    r'\bnam\s*20\d{2}\b',
    r'\b\d+\s*(?:ngay|tuan|thang|nam|gio|tieng)\s*(?:qua|truoc|gan day|nay|do lai)\b',
    r'\bngay\s+\d{1,2}[\/\-]\d{1,2}(?:[\/\-]\d{2,4})?\b',
]

COMPARE_KEYWORDS = [
    "lon nhat", "nho nhat", "be nhat", "dat nhat", "mac nhat", "re nhat",
    "cao nhat", "thap nhat", "nhieu nhat", "it nhat", "nhieu tien nhat", "it tien nhat",
    "ton kem nhat", "tiet kiem nhat",
    "so sanh", "so voi", "chenh lech", "hon kem",
    "dat hon", "mac hon", "re hon", "cao hon", "thap hon", "nhieu hon", "it hon", "lon hon", "nho hon",
    "xep hang", "thu hang", "binh quan", "trung binh",
    "tong tat ca", "tat ca hoa don", "toan bo hoa don", "tat ca chung tu", "toan bo chung tu",
    "bao nhieu hoa don", "may hoa don", "bao nhieu chung tu", "may chung tu",
    "tong chi tieu", "tong so tien", "tong chi phi",
    "tieu het bao nhieu", "da chi bao nhieu", "da tieu bao nhieu", "chi het bao nhieu",
    "tong cong tat ca", "liet ke tat ca", "danh sach hoa don", "danh sach cua hang", "danh sach quan",
    "nhung hoa don nao", "cac hoa don nao", "thong ke chi tieu", "thong ke hoa don",
    "most expensive", "cheapest", "highest", "lowest", "compare",
    "total spend", "total spending", "average", "all invoices",
]

COMPARE_REGEX_PATTERNS = [
    r'\btop\s*\d+\b',
    r'\b(?:tren|duoi|vuot|vuot qua|tu)\s+\d[\d\.,]*\s*(?:k|nghin|ngan|trieu|tr|d|dong|vnd)\b',
    r'\bgiua\s+.+\s+(?:va|voi)\s+',
]


def _contains_any_phrase(text_norm: str, phrases: list) -> bool:
    """Kiểm tra khớp cụm từ theo ranh giới từ để tránh bắt nhầm tiền tố/hậu tố."""
    if not text_norm:
        return False
    for phrase in phrases:
        if re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text_norm):
            return True
    return False


def detect_oldest_time_intent(question: str) -> bool:
    """Xác định câu hỏi thời gian có hỏi về hóa đơn cũ nhất / đầu tiên hay không."""
    return _contains_any_phrase(_remove_diacritics(question).strip(), OLDEST_TIME_KEYWORDS)


def classify_question(question: str) -> str:
    """Tầng 1 (Fast-path): Phân loại nhanh câu hỏi thành 'time', 'compare' hoặc 'normal'."""
    q_norm = _remove_diacritics(question).strip()
    if _contains_any_phrase(q_norm, TIME_KEYWORDS) or any(re.search(p, q_norm) for p in TIME_REGEX_PATTERNS):
        return "time"
    if _contains_any_phrase(q_norm, COMPARE_KEYWORDS) or any(re.search(p, q_norm) for p in COMPARE_REGEX_PATTERNS):
        return "compare"
    return "normal"


def classify_and_rewrite_with_llm(question: str) -> dict:
    """Tầng 2 (Fallback): Gọi Gemini 1 lần vừa phân loại ý định ('time'|'compare'|'normal') vừa trích xuất từ khóa tìm kiếm."""
    fallback = {
        "question_type": "normal",
        "is_oldest": False,
        "search_keywords": str(question or "").strip(),
    }
    router_prompt = f"""Bạn là bộ định tuyến truy vấn (Intent Router) cho hệ thống quản lý hóa đơn và chứng từ.
Hãy phân loại câu hỏi sau thành ĐÚNG 1 trong 3 loại và trích xuất từ khóa tìm kiếm:
1. "time": Câu hỏi lọc, sắp xếp hoặc tìm kiếm chứng từ theo mốc/khoảng thời gian, thứ tự tải lên, độ mới/cũ (kể cả cách nói tự nhiên/tiếng lóng). Đặt "is_oldest": true CHỈ KHI hỏi hóa đơn cũ nhất, đầu tiên, sớm nhất hoặc mở hàng.
2. "compare": Câu hỏi so sánh nhiều hóa đơn/quán/món với nhau, tìm lớn nhất/nhỏ nhất/đắt nhất/rẻ nhất/chát nhất, lọc theo ngưỡng tiền, tính tổng chi tiêu/trung bình/thống kê toàn hệ thống, hoặc liệt kê toàn bộ hóa đơn/cửa hàng.
3. "normal": Câu hỏi tra cứu thông tin cụ thể trên một hóa đơn/cửa hàng/món hàng/biểu mẫu nhất định (ví dụ: tổng tiền quán A là bao nhiêu, địa chỉ quán B, ngày mua của hóa đơn C, giá món D, tên bên B trong hợp đồng).

Câu hỏi: {json.dumps(str(question or ""), ensure_ascii=False)}

CHỈ TRẢ VỀ ĐÚNG 1 JSON HỢP LỆ theo mẫu (không thêm chữ hay giải thích nào khác):
{{"question_type": "time|compare|normal", "is_oldest": false, "search_keywords": "tu khoa 1, tu khoa 2"}}"""

    try:
        raw_resp = call_llm_with_retry(router_prompt, response_mime_type="application/json")
        cleaned = str(raw_resp or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r'\s*```$', '', cleaned)
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if not match:
            return fallback
        parsed = json.loads(match.group(0))
        q_type = str(parsed.get("question_type", "normal")).strip().lower()
        if q_type not in ("time", "compare", "normal"):
            q_type = "normal"
        is_oldest = bool(parsed.get("is_oldest", False)) if q_type == "time" else False
        kw = str(parsed.get("search_keywords") or "").strip() or fallback["search_keywords"]
        return {
            "question_type": q_type,
            "is_oldest": is_oldest,
            "search_keywords": kw,
        }
    except Exception as e:
        print(f"[WARN RAG Router] Tier-2 Gemini fallback lỗi, dùng mặc định 'normal': {e}")
        return fallback

# ==========================================
# --- API ĐỢT 7 & 8: HỎI ĐÁP RAG THÔNG MINH (ĐÃ BẢO MẬT BẰNG JWT) ---
# ==========================================

@router.post("/api/qa", response_model=QA_Response, tags=["Q&A RAG"])
@router.post("/api/qa/ask", response_model=QA_Response, tags=["Q&A RAG"])
async def ask_question(request: QA_Request, current_user: dict = Depends(get_current_user)):
    try:
        user_id = str(current_user["id"])
        username = current_user.get("username", "")
        
        # Kiểm tra bảo mật truy vấn tài khoản khác
        unauth_msg = check_unauthorized_user_query(request.question, username)
        if unauth_msg:
            if user_id not in chat_history_db:
                chat_history_db[user_id] = {}
            if request.invoice_id not in chat_history_db[user_id]:
                chat_history_db[user_id][request.invoice_id] = []
            chat_history_db[user_id][request.invoice_id].append({"role": "user", "content": request.question})
            chat_history_db[user_id][request.invoice_id].append({"role": "bot", "content": unauth_msg})
            save_chat_history()
            return QA_Response(status=200, message="Thành công", data=QA_Data(answer=unauth_msg))
        
        if is_out_of_scope_question(request.question):
            return QA_Response(status=200, message="Thành công", data=QA_Data(answer=OUT_OF_SCOPE_RESPONSE))
        
        # Nếu không chọn hóa đơn cụ thể (hoặc chọn 'all' / 'GLOBAL'), tự động chuyển sang hỏi đáp trên toàn bộ hóa đơn
        if not request.invoice_id or str(request.invoice_id).strip() in ("", "all", "ALL", "GLOBAL", "none", "None"):
            return await ask_question_global(Global_QA_Request(question=request.question), current_user=current_user)
        
        invoice = get_invoice_by_id(request.invoice_id, user_id=int(user_id))
        if not invoice:
            return QA_Response(status=404, message=f"Không tìm thấy hóa đơn với ID: {request.invoice_id}", data=None)
        
        all_items = invoice.get("hasItems") or []
        if not all_items:
            all_items = search_relevant_items(request.question, request.invoice_id, user_id=int(user_id))
            
        enrich_invoice_currency_fields(invoice)
        inv_type = str(invoice.get("invoice_type") or "").strip()
        is_doc_form = (
            inv_type == "Document/Form"
            or (
                float(invoice.get("total_amount") or 0.0) <= 0
                and len(all_items) > 0
                and all(float(i.get("total_price") or 0.0) <= 0 for i in all_items)
            )
        )
        inv_curr = normalize_currency_code(invoice.get("currency") or "VND")
        inv_rate = float(invoice.get("exchange_rate") or 1.0)
        analytics_str = build_invoice_analytics_context(
            all_items,
            invoice_type="Document/Form" if is_doc_form else inv_type,
            currency=inv_curr,
            exchange_rate=inv_rate,
            mixed_currencies=False,
        )
        tax_val = float(invoice.get("tax_amount") or 0.0)
        tot_val = float(invoice.get("total_amount") or 0.0)

        if is_doc_form:
            context = f"""
Thông tin tổng quan Tài liệu / Biểu mẫu (Dataset FUNSD - Chunk Cha):
- Phân loại chứng từ: Tài liệu / Biểu mẫu có cấu trúc (Document/Form)
- Tiêu đề tài liệu / Tổ chức phát hành: {invoice.get('store_name')}
- Địa chỉ / Đơn vị / Nguồn / Người đăng ký: {invoice.get('store_address')}
- Ngày tài liệu / Ngày đăng ký: {invoice.get('date')}

Chi tiết các trường thông tin (Key - Value) trích xuất trên tài liệu / biểu mẫu (Chunk Con):
{analytics_str}

Nội dung OCR & toàn bộ chi tiết trên mặt tài liệu / biểu mẫu (bao gồm các trường Key-Value, ô Checkbox [X], bảng biểu, chữ viết tay, chữ ký và con dấu):
{invoice.get('raw_text')}
"""
        else:
            rate_note = f" (Tỷ giá: 1 {inv_curr} = {format_vnd(inv_rate)})" if inv_curr != "VND" else ""
            context = f"""
Thông tin tổng quan hóa đơn (Chunk Cha):
- Tên cửa hàng: {invoice.get('store_name')}
- Địa chỉ: {invoice.get('store_address')}
- Ngày mua: {invoice.get('date')}
- Đơn vị tiền tệ gốc: {inv_curr}{rate_note}
- Tổng tiền hóa đơn: {format_amount_with_vnd(tot_val, inv_curr, inv_rate)}
- Tiền thuế GTGT / VAT / GST: {format_amount_with_vnd(tax_val, inv_curr, inv_rate)}

Chi tiết toàn bộ dòng hàng và thống kê toán học chính xác (Chunk Con & Analytics):
{analytics_str}

Nội dung OCR & chi tiết in trên mặt hóa đơn (bao gồm Mã số thuế, Số ĐT bàn, Hotline, Thu ngân, Quầy, Ticket, Tiền mặt, Tiền thối lại, VAT/GST, và Dấu mộc):
{invoice.get('raw_text')}
"""
        
        prompt = f"""Bạn là một trợ lý Document AI thông minh, hỗ trợ hỏi đáp chính xác cả Hóa đơn mua bán (SROIE) lẫn Tài liệu / Biểu mẫu có cấu trúc (FUNSD). Dựa vào HÌNH ẢNH CHỨNG TỪ GỐC ĐÍNH KÈM (nếu có) kết hợp với thông tin dữ liệu trích xuất dưới đây, hãy trả lời câu hỏi của người dùng một cách chính xác tuyệt đối bằng tiếng Việt.

{context}

QUY TẮC TRẢ LỜI BẮT BUỘC (TUÂN THỦ TUYỆT ĐỐI):
1. TRẢ LỜI TRỰC TIẾP, ĐÚNG TRỌNG TÂM, TUYỆT ĐỐI KHÔNG ĐƯA THÔNG TIN THỪA KHÔNG ĐƯỢC HỎI:
   - Người dùng hỏi điều gì thì CHỈ trả lời đúng điều đó. KHÔNG mở đầu dài dòng, rườm rà.
   - NGUYÊN TẮC KHI THÔNG TIN KHÔNG CÓ TRÊN CHỨNG TỪ (QUY TẮC CỐT LÕI):
     + Nếu thông tin, trường dữ liệu, chỉ số hoặc nội dung người dùng hỏi KHÔNG XUẤT HIỆN / KHÔNG ĐƯỢC ĐỀ CẬP trên tài liệu hoặc hóa đơn (ví dụ: hỏi về điểm số, lệ phí, tiền boa, hạn bảo hành, thông tin không có trên chứng từ...):
       BẮT BUỘC chỉ trả lời ngắn gọn, trực diện trong 1 câu: xác nhận rõ trên tài liệu/hóa đơn này không có thông tin đó (ví dụ: "Trên tài liệu này không ghi nhận thông tin về điểm số khóa luận tốt nghiệp hay số tiền lệ phí.").
     + TUYỆT ĐỐI KHÔNG tự ý liệt kê, tóm tắt hoặc xả lại các thông tin khác đang có trong tài liệu/hóa đơn (như thông tin sinh viên, tên đề tài, con dấu, các mặt hàng...) để "bù đắp". Người dùng KHÔNG yêu cầu tóm tắt tài liệu thì KHÔNG ĐƯỢC tự ý đưa ra. Dừng câu trả lời ngay lập tức!
2. ĐỊNH DẠNG MARKDOWN GỌN GÀNG, TỰ NHIÊN:
   - Viết câu trả lời tự nhiên, mạch lạc, ngắn gọn.
   - Sử dụng cú pháp **in đậm** cho các số tiền, tổng cộng, số lượng, tên mặt hàng, nhãn trường (Key), giá trị (Value) và thông tin quan trọng.
   - Chỉ sử dụng danh sách gạch đầu dòng `- ` khi người dùng thực sự yêu cầu liệt kê danh sách (như "liệt kê các mặt hàng", "tài liệu gồm những thông tin nào", "tóm tắt tài liệu").
3. ĐỐI VỚI TÀI LIỆU / BIỂU MẪU CÓ CẤU TRÚC (FUNSD - Document/Form):
   - Khi người dùng hỏi về thông tin có trên tài liệu/biểu mẫu (như: *Người đăng ký/Người thực hiện/Investigator tên gì? Ngày đăng ký/Ngày thử nghiệm là ngày nào? Địa chỉ/Đơn vị/Nguồn (Source) ghi trong tài liệu là gì? Hợp chất/Compound hoặc chủ đề là gì? Ô Checkbox nào được đánh dấu X hoặc chọn? Chữ ký của ai? Tài liệu này có những thông tin chính nào?*), hãy đối chiếu trực tiếp cả "DANH SÁCH CÁC TRƯỜNG THÔNG TIN (KEY - VALUE)", phần "Nội dung OCR" lẫn HÌNH ẢNH TÀI LIỆU ĐÍNH KÈM để trả lời đầy đủ, chính xác từng chi tiết.
   - Khi người dùng yêu cầu tóm tắt hoặc hỏi tài liệu gồm những thông tin chính nào, hãy phân nhóm và liệt kê rõ ràng các mục chính.
4. ĐỐI VỚI HÓA ĐƠN MUA HÀNG (SROIE):
   - Khi người dùng hỏi về tổng số lượng và tổng tiền của một mặt hàng xuất hiện ở nhiều dòng trên hóa đơn, BẮT BUỘC lấy đúng số liệu đã cộng gộp tại mục "2. BẢNG THỐNG KÊ SAU KHI GỘP CÁC DÒNG TRÙNG TÊN".
   - Khi người dùng hỏi số dòng hàng (line items), số loại sản phẩm khác nhau (unique products) và tổng số lượng đơn vị hàng hóa, BẮT BUỘC trả lời đúng theo mục "3. CHỈ SỐ THỐNG KÊ TỔNG HỢP CHÍNH XÁC 100%".
   - Khi người dùng hỏi nếu gộp các dòng trùng tên lại thì chi nhiều tiền nhất cho loại sản phẩm nào, BẮT BUỘC trả lời đúng sản phẩm hạng 1 tại mục "2. BẢNG THỐNG KÊ SAU KHI GỘP CÁC DÒNG TRÙNG TÊN" và mục "3. CHỈ SỐ THỐNG KÊ TỔNG HỢP CHÍNH XÁC 100%".
   - Khi người dùng hỏi về Mã số thuế, Số điện thoại bàn, Hotline, Số phiếu/Ticket, Thu ngân, Tiền thuế GTGT, hoặc các chi tiết thị giác trên mặt hóa đơn (như dấu mộc đỏ, chữ ký, ghi chú...), hãy đối chiếu trực tiếp cả phần "Nội dung OCR" lẫn HÌNH ẢNH HÓA ĐƠN ĐÍNH KÈM để trả lời chính xác từng chi tiết.

CÂU HỎI CỦA NGƯỜI DÙNG: {request.question}
"""
        # Nâng cấp Multimodal RAG: Đọc file ảnh hóa đơn gốc (nếu tồn tại) để truyền kèm cho Gemini
        image_bytes = None
        mime_type = "image/jpeg"
        img_rel_path = invoice.get("image_path")
        if img_rel_path:
            img_abs_path = img_rel_path if os.path.isabs(img_rel_path) else os.path.join(BASE_DIR, img_rel_path)
            if os.path.exists(img_abs_path):
                try:
                    with open(img_abs_path, "rb") as f_img:
                        image_bytes = f_img.read()
                    ext_lower = os.path.splitext(img_abs_path)[1].lower()
                    if ext_lower == ".png":
                        mime_type = "image/png"
                    elif ext_lower == ".webp":
                        mime_type = "image/webp"
                except Exception as e:
                    print(f"[WARN] Không thể đọc ảnh hóa đơn cho Multimodal Q&A: {e}")

        answer_text = call_llm_with_retry(prompt, image_bytes=image_bytes, mime_type=mime_type)
        final_answer = clean_answer_text(answer_text)
        
        if user_id not in chat_history_db:
            chat_history_db[user_id] = {}
        if request.invoice_id not in chat_history_db[user_id]:
            chat_history_db[user_id][request.invoice_id] = []
        
        chat_history_db[user_id][request.invoice_id].append({"role": "user", "content": request.question})
        chat_history_db[user_id][request.invoice_id].append({"role": "bot", "content": final_answer})
        save_chat_history()
        
        return QA_Response(status=200, message="Thành công", data=QA_Data(answer=final_answer))
        
    except Exception as e:
        return QA_Response(status=500, message=f"Lỗi hệ thống Q&A: {str(e)}", data=None)


@router.post("/api/qa/global", response_model=QA_Response, tags=["Q&A RAG"])
async def ask_question_global(request: Global_QA_Request, current_user: dict = Depends(get_current_user)):
    try:
        user_id = str(current_user["id"])
        username = current_user.get("username", "")
        
        # Kiểm tra bảo mật truy vấn tài khoản khác
        unauth_msg = check_unauthorized_user_query(request.question, username)
        if unauth_msg:
            global_id = "GLOBAL"
            if user_id not in chat_history_db:
                chat_history_db[user_id] = {}
            if global_id not in chat_history_db[user_id]:
                chat_history_db[user_id][global_id] = []
            chat_history_db[user_id][global_id].append({"role": "user", "content": request.question})
            chat_history_db[user_id][global_id].append({"role": "bot", "content": unauth_msg})
            save_chat_history()
            return QA_Response(status=200, message="Thành công", data=QA_Data(answer=unauth_msg))
        
        if is_out_of_scope_question(request.question):
            return QA_Response(status=200, message="Thành công", data=QA_Data(answer=OUT_OF_SCOPE_RESPONSE))

        # Nếu câu hỏi có đính kèm mã hóa đơn cụ thể (dạng ID: INV_XXXXXXXX), chuyển thẳng sang luồng ask_question (Multimodal RAG có kèm ảnh gốc)
        specific_invoice_match = re.search(r'ID:\s*(INV_[A-Za-z0-9]+)', request.question)
        if specific_invoice_match:
            specific_invoice_id = specific_invoice_match.group(1)
            print(f"[DEBUG RAG] Phát hiện mã hóa đơn cụ thể {specific_invoice_id} trong Global Q&A -> Chuyển sang luồng Multimodal ask_question")
            return await ask_question(
                QA_Request(invoice_id=specific_invoice_id, question=request.question),
                current_user=current_user
            )
        
        # === PHÂN LOẠI CÂU HỎI (2 TẦNG: TỪ KHÓA FAST-PATH + GEMINI FALLBACK) ===
        question_type = classify_question(request.question)
        is_oldest = detect_oldest_time_intent(request.question)
        search_keywords = request.question

        if question_type == "normal":
            llm_route = classify_and_rewrite_with_llm(request.question)
            question_type = llm_route["question_type"]
            if question_type == "time":
                is_oldest = bool(llm_route.get("is_oldest", False)) or is_oldest
            search_keywords = (llm_route.get("search_keywords") or request.question).strip()
            print(
                f"[DEBUG RAG] Tier-1='normal' -> Tier-2 Gemini='{question_type}' "
                f"(is_oldest={is_oldest}, keywords='{search_keywords}')"
            )
            time.sleep(1)

        if question_type == "time":
            # Câu hỏi về thời gian → Lấy TẤT CẢ hóa đơn đã sắp xếp theo ngày
            relevant_invoices = get_all_invoices_sorted(descending=not is_oldest, user_id=int(user_id))
            print(f"[DEBUG RAG] Câu hỏi về thời gian → Lấy {len(relevant_invoices)} hóa đơn đã sắp xếp theo ngày ({'cũ→mới' if is_oldest else 'mới→cũ'})")
        elif question_type == "compare":
            # Câu hỏi so sánh → Lấy TẤT CẢ hóa đơn để so sánh
            relevant_invoices = get_all_invoices_sorted(descending=True, user_id=int(user_id))
            print(f"[DEBUG RAG] Câu hỏi so sánh → Lấy {len(relevant_invoices)} hóa đơn để so sánh")
        else:
            # Câu hỏi thông thường → dùng Hybrid Vector Search (BM25 + Dense Vector) với từ khóa đã trích xuất
            relevant_invoices = global_search_invoices(search_keywords, user_id=int(user_id))
        
        is_item_query = any(w in _remove_diacritics(request.question) for w in [
            "mon", "san pham", "hang hoa", "an gi", "uong gi", "do an", "thuc uong", 
            "dat nhat", "re nhat", "it nhat", "nhieu nhat", "gia", "tien", "mua gi",
            "tai lieu", "bieu mau", "phieu", "don", "dang ky", "thong tin", "nguoi",
            "truong", "muc", "checkbox", "compound", "investigator", "source"
        ])
        if is_item_query or question_type in ("compare", "time"):
            # Luôn lấy danh sách đầy đủ các món hàng từ các hóa đơn chưa bị xóa
            relevant_items = get_all_active_items_for_user(int(user_id))
            print(f"[DEBUG RAG] Câu hỏi liên quan món hàng/so sánh -> Lấy {len(relevant_items)} món hàng active của user")
        else:
            relevant_items = global_search_items(request.question, user_id=int(user_id))

        # === LẤY LỊCH SỬ CHAT GẦN NHẤT ĐỂ HỖ TRỢ CÂU HỎI THAM CHIẾU ===
        CONTEXT_KEYWORDS = ["vừa hỏi", "ở trên", "trước đó", "câu trước", "đã hỏi", "đã nói", "2 hóa đơn", "hai hóa đơn", "những hóa đơn"]
        has_context_ref = any(kw in request.question.lower() for kw in CONTEXT_KEYWORDS)
        
        history_str = ""
        global_id = "GLOBAL"
        recent_history = chat_history_db.get(user_id, {}).get(global_id, [])
        if recent_history:
            recent_msgs = recent_history[-10:]
            history_str = "LỊCH SỬ HỘI THOẠI GẦN ĐÂY:\n"
            for msg in recent_msgs:
                role_label = "Người dùng" if msg["role"] == "user" else "Trợ lý"
                history_str += f"  {role_label}: {msg['content']}\n"
        
        if not relevant_invoices or (has_context_ref and question_type == "normal"):
            relevant_invoices = get_all_invoices_sorted(
                descending=(not is_oldest if question_type == "time" else True),
                user_id=int(user_id),
            )
            print(f"[DEBUG RAG] Bổ sung danh sách hóa đơn: {len(relevant_invoices)} hóa đơn")
        
        if question_type == "time":
            order_desc = "TỪ CŨ NHẤT ĐẾN MỚI NHẤT" if is_oldest else "TỪ GẦN NHẤT ĐẾN CŨ NHẤT"
            context_str = f"DỮ LIỆU TỔNG QUAN CÁC HÓA ĐƠN (ĐÃ SẮP XẾP THEO THỜI GIAN IMPORT {order_desc}):\n"
        else:
            context_str = "DỮ LIỆU TỔNG QUAN CÁC HÓA ĐƠN (SẮP XẾP TỪ IMPORT MỚI NHẤT ĐẾN CŨ NHẤT):\n"
        
        commercial_invs = []
        doc_invs = []
        for idx, inv in enumerate(relevant_invoices):
            enrich_invoice_currency_fields(inv)
            store_name = inv.get('store_name')
            store_name_display = store_name if store_name and store_name.strip() else "Không rõ tên cửa hàng / tiêu đề"
            store_address = inv.get('store_address')
            store_address_display = store_address.strip() if store_address and store_address.strip() else "Không rõ địa chỉ / đơn vị"
            inv_type = inv.get('invoice_type') or 'Other'
            
            upload_ts = int(inv.get('_additional', {}).get('creationTimeUnix', 0)) / 1000
            upload_str = datetime.datetime.fromtimestamp(upload_ts).strftime('%Y-%m-%d %H:%M:%S') if upload_ts > 0 else "Không rõ"
            
            order_note = f" [Vị trí {idx+1} - {'mới nhất' if idx == 0 and not is_oldest else 'cũ nhất' if idx == 0 and is_oldest else ''}]" if question_type == "time" else ""
            raw_t = repr(inv.get('raw_text', ''))
            inv_curr = normalize_currency_code(inv.get('currency') or 'VND')
            inv_rate = float(inv.get('exchange_rate') or 1.0)
            tax_amt = float(inv.get('tax_amount') or 0.0)
            tot_amt = float(inv.get('total_amount') or 0.0)
            if inv_type == "Document/Form":
                doc_invs.append(inv)
                context_str += (
                    f"- Tài liệu/Biểu mẫu (FUNSD) {inv.get('invoice_id')}: Tiêu đề '{store_name_display}', "
                    f"Đơn vị/Địa chỉ/Người đăng ký: '{store_address_display}', ngày tài liệu {inv.get('date')}, "
                    f"tải lên lúc {upload_str}{order_note}. Nội dung OCR thô: {raw_t}\n"
                )
            else:
                commercial_invs.append(inv)
                context_str += (
                    f"- Hóa đơn ({inv_type}, tiền tệ {inv_curr}) {inv.get('invoice_id')}: Quán {store_name_display}, Địa chỉ: '{store_address_display}', "
                    f"ngày mua {inv.get('date')}, tải lên lúc {upload_str}, tổng tiền {format_amount_with_vnd(tot_amt, inv_curr, inv_rate)}, "
                    f"Tiền thuế VAT/GST: {format_amount_with_vnd(tax_amt, inv_curr, inv_rate)}{order_note}. Nội dung OCR thô: {raw_t}\n"
                )

        total_spend_all = sum(float(inv.get('total_amount_vnd') or 0.0) for inv in commercial_invs)
        priced_invs = [inv for inv in commercial_invs if float(inv.get('total_amount_vnd') or 0.0) > 0]
        highest_inv = max(priced_invs, key=lambda x: float(x.get('total_amount_vnd') or 0.0)) if priced_invs else None
        lowest_inv = min(priced_invs, key=lambda x: float(x.get('total_amount_vnd') or 0.0)) if priced_invs else None
        context_str += (
            "\nTHỐNG KÊ TỔNG HỢP CHÍNH XÁC 100% TOÀN HỆ THỐNG (ĐÃ QUY ĐỔI ĐỒNG BỘ SANG VNĐ — BẮT BUỘC DÙNG CHÍNH XÁC SỐ LIỆU NÀY KHI TRẢ LỜI):\n"
            f"- Tổng số chứng từ đang lưu: {len(relevant_invoices)} ({len(commercial_invs)} hóa đơn mua hàng, {len(doc_invs)} tài liệu/biểu mẫu).\n"
            f"- Tổng chi tiêu tích lũy của tất cả hóa đơn (đã quy đổi VNĐ): {_fmt_vnd(total_spend_all)}.\n"
        )
        if highest_inv:
            h_amt_str = format_amount_with_vnd(highest_inv.get('total_amount') or 0.0, highest_inv.get('currency') or 'VND', highest_inv.get('exchange_rate') or 1.0)
            context_str += (
                f"- Hóa đơn có giá trị quy đổi cao nhất: {highest_inv.get('store_name') or 'Không rõ'} "
                f"(ngày {highest_inv.get('date') or 'Không rõ'}) với tổng tiền {h_amt_str}.\n"
            )
        if lowest_inv:
            l_amt_str = format_amount_with_vnd(lowest_inv.get('total_amount') or 0.0, lowest_inv.get('currency') or 'VND', lowest_inv.get('exchange_rate') or 1.0)
            context_str += (
                f"- Hóa đơn có giá trị quy đổi thấp nhất (> 0đ): {lowest_inv.get('store_name') or 'Không rõ'} "
                f"(ngày {lowest_inv.get('date') or 'Không rõ'}) với tổng tiền {l_amt_str}.\n"
            )
            
        context_str += "\nDỮ LIỆU CHI TIẾT CÁC MÓN HÀNG (SROIE) VÀ TRƯỜNG THÔNG TIN TÀI LIỆU (FUNSD):\n"
        if relevant_items:
            distinct_currs = set()
            for item in relevant_items:
                store = item.get('store_name', '')
                date = item.get('date', '')
                it_curr = normalize_currency_code(item.get('currency') or 'VND')
                it_rate = float(item.get('exchange_rate') or 1.0)
                price = float(item.get('total_price', 0.0) or item.get('unit_price', 0.0) or 0.0)
                unit_p = float(item.get('unit_price', 0.0) or price)
                store_info = f", Chứng từ: {store}" if store else ""
                date_info = f", Ngày: {date}" if date else ""
                if price <= 0 and unit_p <= 0:
                    context_str += f"- Trường thông tin (Key-Value): '{item.get('item_name')}' ({store_info.lstrip(', ')}{date_info})\n"
                else:
                    distinct_currs.add(it_curr)
                    context_str += f"- Món: '{item.get('item_name')}' | Đơn giá: {_fmt_item_money(unit_p, it_curr, it_rate)} | Thành tiền: {_fmt_item_money(price, it_curr, it_rate)} (Số lượng: {item.get('quantity', 1)}{store_info}{date_info})\n"
            context_str += "\nTHỐNG KÊ GỘP DÒNG TRÙNG TÊN & SỐ LƯỢNG:\n" + build_invoice_analytics_context(relevant_items, mixed_currencies=len(distinct_currs) > 1 or any(c != "VND" for c in distinct_currs)) + "\n"
        else:
            context_str += "- Hiện tại không có dữ liệu món hàng / trường thông tin cụ thể.\n"
        
        current_time_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        prompt = f"""Bạn là một trợ lý Document AI thông minh chuyên phân tích dữ liệu Hóa đơn kế toán (SROIE) và Tài liệu / Biểu mẫu có cấu trúc (FUNSD).
Thời gian hiện tại của hệ thống là: {current_time_str}.
LƯU Ý QUAN TRỌNG: 
- Nếu người dùng hỏi các câu như "nãy giờ", "vừa xong", "gần đây", hãy so sánh "thời gian tải lên" (import time) của các hóa đơn với thời gian hiện tại để lọc ra các hóa đơn mới được tải lên trong vòng vài tiếng đổ lại.
- Nếu người dùng hỏi "hôm nay", hãy lọc các hóa đơn có thời gian tải lên (hoặc ngày mua) khớp với ngày hôm nay ({current_time_str[:10]}).
Dưới đây là thông tin được trích xuất từ cơ sở dữ liệu:

--- DỮ LIỆU HÓA ĐƠN ---
{context_str}
-----------------------

{history_str}

HƯỚNG DẪN TRẢ LỜI (TUÂN THỦ TUYỆT ĐỐI):
0. NGUYÊN TẮC BẢO MẬT & QUYỀN RIÊNG TƯ TÀI KHOẢN (BẮT BUỘC):
   - Người dùng đang đăng nhập hiện tại có tên tài khoản là: '{username}'. Dữ liệu hóa đơn bên trên CHỈ THUỘC VỀ tài khoản '{username}'.
   - Nếu người dùng hỏi về tài khoản khác, người dùng khác (ví dụ: 'tài khoản tien123...', 'user khác...', 'hóa đơn của người khác'):
     BẮT BUỘC TỪ CHỐI và trả lời: "Vì lý do bảo mật và bảo vệ quyền riêng tư dữ liệu, bạn chỉ có thể tra cứu thông tin hóa đơn của chính tài khoản của bạn ({username}). Hệ thống không hỗ trợ xem hoặc tra cứu thông tin của tài khoản khác."
   - TUYỆT ĐỐI KHÔNG dùng dữ liệu của tài khoản hiện tại để trả lời thay thế như thể đó là dữ liệu của tài khoản khác.
1. Trả lời trực tiếp vào trọng tâm câu hỏi bằng ngôn ngữ tự nhiên, ngắn gọn. TUYỆT ĐỐI KHÔNG trình bày các bước suy luận, không tạo tiêu đề "Kết quả:" hay "Giải thích:".
   - NGUYÊN TẮC THÔNG TIN KHÔNG CÓ TRONG HỆ THỐNG: Nếu người dùng hỏi về thông tin, chỉ số, cửa hàng hoặc chứng từ không tồn tại trong dữ liệu, BẮT BUỘC chỉ trả lời ngắn gọn: "Hệ thống không tìm thấy thông tin về [thông tin được hỏi]." TUYỆT ĐỐI KHÔNG tự ý liệt kê các hóa đơn hay chi tiêu khác nếu người dùng không yêu cầu.
2. LUẬT SỐ LƯỢNG: Nếu câu hỏi của người dùng ở dạng số ít (ví dụ: "hóa đơn gần nhất", "món đắt nhất", "món rẻ nhất", "hóa đơn lớn nhất"), BẮT BUỘC CHỈ TRẢ VỀ ĐÚNG 1 KẾT QUẢ DUY NHẤT. Nếu có nhiều món có giá cao nhất bằng nhau, hãy liệt kê các món đó.
3. QUY TẮC SO SÁNH GIÁ TIỀN & TOÁN HỌC CHÍNH XÁC:
   - Khi tìm "món đắt nhất / rẻ nhất / nhiều tiền nhất / ít tiền nhất", BẮT BUỘC đối chiếu chính xác giá trị số trong phần "DỮ LIỆU CHI TIẾT CÁC MÓN HÀNG ĐÃ MUA".
   - Số tiền lớn hơn thì đắt hơn: Ví dụ 60.000đ lớn hơn 55.000đ, nên món 60.000đ ĐẮT HƠN món 55.000đ. TUYỆT ĐỐI KHÔNG BAO GIỜ kết luận món có giá tiền thấp hơn lại là món đắt nhất.
   - Nêu rõ tên món, tên cửa hàng và giá tiền chính xác.
3b. QUY TẮC ĐỊA CHỈ & VỊ TRÍ CỬA HÀNG (TUÂN THỦ TUYỆT ĐỐI):
   - Khi người dùng hỏi về địa chỉ hoặc vị trí (ví dụ: "địa chỉ là gì", "quán ở đâu", "quán ở quận nào", "địa chỉ ở đâu"):
     + BẮT BUỘC sử dụng chính xác thông tin được ghi tại trường "Địa chỉ" của hóa đơn.
     + TUYỆT ĐỐI KHÔNG tự ý suy đoán, phóng tác hoặc bịa đặt thêm quận/huyện hay tên đường khác không có trong dữ liệu.
     + Nếu địa chỉ ghi "Không rõ địa chỉ", hãy trả lời trung thực là hóa đơn không thể hiện địa chỉ cụ thể.
4. KỸ THUẬT CHAIN-OF-THOUGHT CHO THỜI GIAN:
   - Khi so sánh ngày tháng, tự sắp xếp các ngày tháng theo thời gian thực tế để chọn đúng hóa đơn "gần nhất/mới nhất" (ngày lớn nhất) hoặc "cũ nhất" (ngày nhỏ nhất).
5. BẢO MẬT MÃ NỘI BỘ: TUYỆT ĐỐI KHÔNG xuất các mã kỹ thuật (như INV_f9665622...). Hãy gọi tên theo định dạng tự nhiên: [Tên cửa hàng/món hàng] vào ngày [Ngày tháng] với giá/tổng tiền [Số tiền].
6. Nếu hóa đơn bị khuyết tên cửa hàng (ghi là "Không rõ tên cửa hàng"), hãy trả lời: "Hóa đơn ngày [Ngày tháng] với tổng tiền [Số tiền] (chưa rõ tên cửa hàng)".
7. Nếu câu hỏi yêu cầu phân loại: "ăn gì" chỉ lọc đồ ăn, "uống gì" chỉ lọc thức uống.
8. LUẬT NGỮ CẢNH: Nếu người dùng tham chiếu đến câu hỏi trước đó (ví dụ: "2 hóa đơn tôi vừa hỏi", "hóa đơn ở trên"), hãy dựa vào phần LỊCH SỬ HỘI THOẠI GẦN ĐÂY để xác định chính xác các hóa đơn đã được đề cập, sau đó dùng DỮ LIỆU HÓA ĐƠN để tính toán.
9. ĐỊNH DẠNG MARKDOWN RÕ RÀNG: Viết câu trả lời tự nhiên, mạch lạc; sử dụng **in đậm** để làm nổi bật các số tiền, tổng cộng, tên mặt hàng, tên cửa hàng và ngày tháng quan trọng.

Câu hỏi của người dùng: "{request.question}"

Câu trả lời:"""
        
        answer_text = call_llm_with_retry(prompt)
        final_answer = clean_answer_text(answer_text)
        
        global_id = "GLOBAL"
        if user_id not in chat_history_db:
            chat_history_db[user_id] = {}
        if global_id not in chat_history_db[user_id]:
            chat_history_db[user_id][global_id] = []
            
        chat_history_db[user_id][global_id].append({"role": "user", "content": request.question})
        chat_history_db[user_id][global_id].append({"role": "bot", "content": final_answer})
        save_chat_history()
        
        return QA_Response(status=200, message="Thành công", data=QA_Data(answer=final_answer))
        
    except Exception as e:
        return QA_Response(status=500, message=f"Lỗi hệ thống Global Q&A: {str(e)}", data=None)

# ==========================================
# --- API ĐỢT 6: LỊCH SỬ CHAT THEO USER ID ---
# ==========================================

@router.get("/api/history/sessions", tags=["Q&A RAG"])
async def get_chat_sessions(current_user: dict = Depends(get_current_user)):
    """Trả về danh sách các phiên chat của user (bao gồm GLOBAL và các hóa đơn)"""
    user_id = str(current_user["id"])
    user_history = chat_history_db.get(user_id, {})
    sessions = []
    
    from database import get_invoice_by_id
    
    for session_id, messages in user_history.items():
        if not messages:
            continue
            
        last_msg = messages[-1]["content"]
        if session_id == "GLOBAL":
            session_name = "Hỏi đáp Tổng quát"
        else:
            inv = get_invoice_by_id(session_id, user_id=int(user_id))
            if inv and inv.get("store_name"):
                is_doc = inv.get("invoice_type") == "Document/Form" or float(inv.get("total_amount", 0.0) or 0.0) == 0
                prefix = "Tài liệu" if is_doc else "Hóa đơn"
                session_name = f"{prefix} {inv.get('store_name')}"
            else:
                session_name = f"Chứng từ {session_id}"
                
        sessions.append({
            "session_id": session_id,
            "session_name": session_name,
            "last_message": last_msg,
            "msg_count": len(messages)
        })
        
    return {"status": 200, "message": "Thành công", "data": sessions}

@router.get("/api/history/{invoice_id}", tags=["Q&A RAG"])
@router.get("/api/qa/history/{invoice_id}", tags=["Q&A RAG"])
async def get_chat_history(invoice_id: str, current_user: dict = Depends(get_current_user)):
    user_id = str(current_user["id"])
    target_id = "GLOBAL" if (not invoice_id or invoice_id.strip() in ("", "all", "ALL", "GLOBAL", "none", "None")) else invoice_id
    history = chat_history_db.get(user_id, {}).get(target_id, [])
    return {"status": 200, "message": "Thành công", "data": history}

@router.get("/api/history", tags=["Q&A RAG"])
@router.get("/api/qa/history", tags=["Q&A RAG"])
async def get_chat_history_default(current_user: dict = Depends(get_current_user)):
    return await get_chat_history("GLOBAL", current_user)

@router.delete("/api/history/{session_id}", tags=["Q&A RAG"], summary="Xóa một phiên trò chuyện")
@router.delete("/api/qa/history/{session_id}", tags=["Q&A RAG"])
async def delete_chat_session(session_id: str, current_user: dict = Depends(get_current_user)):
    """Xóa một cuộc trò chuyện cụ thể (hoặc 'GLOBAL') của user"""
    user_id = str(current_user["id"])
    target_id = "GLOBAL" if (not session_id or session_id.strip() in ("", "all", "ALL", "GLOBAL", "none", "None")) else session_id
    if user_id in chat_history_db and target_id in chat_history_db[user_id]:
        del chat_history_db[user_id][target_id]
        save_chat_history()
        return {"status": 200, "message": f"Đã xóa lịch sử cuộc trò chuyện '{target_id}'."}
    return {"status": 200, "message": "Không tìm thấy cuộc trò chuyện để xóa."}

@router.delete("/api/history", tags=["Q&A RAG"], summary="Xóa toàn bộ các phiên trò chuyện của user")
@router.delete("/api/qa/history", tags=["Q&A RAG"])
async def delete_all_chat_sessions(current_user: dict = Depends(get_current_user)):
    """Xóa toàn bộ các cuộc trò chuyện của user"""
    user_id = str(current_user["id"])
    if user_id in chat_history_db:
        chat_history_db[user_id] = {}
        save_chat_history()
    return {"status": 200, "message": "Đã xóa toàn bộ lịch sử các cuộc trò chuyện."}
