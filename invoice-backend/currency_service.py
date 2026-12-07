import os
import re
import time
import httpx
from typing import Dict, List, Optional, Any

# Danh mục 34 đơn vị tiền tệ phổ biến toàn cầu & khu vực (khớp 1-1 với Frontend)
SUPPORTED_CURRENCIES: List[Dict[str, Any]] = [
    {"code": "VND", "symbol": "đ", "name": "Việt Nam Đồng", "country": "Việt Nam", "decimals": 0, "default_rate_to_vnd": 1.0, "symbol_position": "after"},
    {"code": "USD", "symbol": "$", "name": "Đô la Mỹ", "country": "Hoa Kỳ", "decimals": 2, "default_rate_to_vnd": 25450.0, "symbol_position": "before"},
    {"code": "EUR", "symbol": "€", "name": "Euro", "country": "Liên minh Châu Âu", "decimals": 2, "default_rate_to_vnd": 27600.0, "symbol_position": "before"},
    {"code": "GBP", "symbol": "£", "name": "Bảng Anh", "country": "Vương quốc Anh", "decimals": 2, "default_rate_to_vnd": 32300.0, "symbol_position": "before"},
    {"code": "MYR", "symbol": "RM", "name": "Ringgit Malaysia", "country": "Malaysia", "decimals": 2, "default_rate_to_vnd": 5750.0, "symbol_position": "before"},
    {"code": "SGD", "symbol": "S$", "name": "Đô la Singapore", "country": "Singapore", "decimals": 2, "default_rate_to_vnd": 19000.0, "symbol_position": "before"},
    {"code": "THB", "symbol": "฿", "name": "Baht Thái Lan", "country": "Thái Lan", "decimals": 2, "default_rate_to_vnd": 745.0, "symbol_position": "before"},
    {"code": "JPY", "symbol": "¥", "name": "Yên Nhật", "country": "Nhật Bản", "decimals": 0, "default_rate_to_vnd": 168.0, "symbol_position": "before"},
    {"code": "KRW", "symbol": "₩", "name": "Won Hàn Quốc", "country": "Hàn Quốc", "decimals": 0, "default_rate_to_vnd": 18.5, "symbol_position": "before"},
    {"code": "CNY", "symbol": "¥", "name": "Nhân dân tệ", "country": "Trung Quốc", "decimals": 2, "default_rate_to_vnd": 3520.0, "symbol_position": "before"},
    {"code": "TWD", "symbol": "NT$", "name": "Đô la Đài Loan", "country": "Đài Loan", "decimals": 2, "default_rate_to_vnd": 790.0, "symbol_position": "before"},
    {"code": "HKD", "symbol": "HK$", "name": "Đô la Hồng Kông", "country": "Hồng Kông", "decimals": 2, "default_rate_to_vnd": 3260.0, "symbol_position": "before"},
    {"code": "AUD", "symbol": "A$", "name": "Đô la Úc", "country": "Úc", "decimals": 2, "default_rate_to_vnd": 16600.0, "symbol_position": "before"},
    {"code": "CAD", "symbol": "C$", "name": "Đô la Canada", "country": "Canada", "decimals": 2, "default_rate_to_vnd": 18200.0, "symbol_position": "before"},
    {"code": "CHF", "symbol": "CHF", "name": "Franc Thụy Sĩ", "country": "Thụy Sĩ", "decimals": 2, "default_rate_to_vnd": 28900.0, "symbol_position": "before"},
    {"code": "NZD", "symbol": "NZ$", "name": "Đô la New Zealand", "country": "New Zealand", "decimals": 2, "default_rate_to_vnd": 15100.0, "symbol_position": "before"},
    {"code": "IDR", "symbol": "Rp", "name": "Rupiah Indonesia", "country": "Indonesia", "decimals": 2, "default_rate_to_vnd": 1.6, "symbol_position": "before"},
    {"code": "PHP", "symbol": "₱", "name": "Peso Philippines", "country": "Philippines", "decimals": 2, "default_rate_to_vnd": 440.0, "symbol_position": "before"},
    {"code": "LAK", "symbol": "₭", "name": "Kip Lào", "country": "Lào", "decimals": 0, "default_rate_to_vnd": 1.18, "symbol_position": "after"},
    {"code": "KHR", "symbol": "៛", "name": "Riel Campuchia", "country": "Campuchia", "decimals": 0, "default_rate_to_vnd": 6.3, "symbol_position": "after"},
    {"code": "MMK", "symbol": "Ks", "name": "Kyat Myanmar", "country": "Myanmar", "decimals": 2, "default_rate_to_vnd": 12.1, "symbol_position": "before"},
    {"code": "BND", "symbol": "B$", "name": "Đô la Brunei", "country": "Brunei", "decimals": 2, "default_rate_to_vnd": 19000.0, "symbol_position": "before"},
    {"code": "INR", "symbol": "₹", "name": "Rupee Ấn Độ", "country": "Ấn Độ", "decimals": 2, "default_rate_to_vnd": 302.0, "symbol_position": "before"},
    {"code": "AED", "symbol": "AED", "name": "Dirham UAE", "country": "UAE", "decimals": 2, "default_rate_to_vnd": 6930.0, "symbol_position": "before"},
    {"code": "SAR", "symbol": "SAR", "name": "Riyal Ả Rập Xê Út", "country": "Ả Rập Xê Út", "decimals": 2, "default_rate_to_vnd": 6780.0, "symbol_position": "before"},
    {"code": "RUB", "symbol": "₽", "name": "Rúp Nga", "country": "Nga", "decimals": 2, "default_rate_to_vnd": 265.0, "symbol_position": "after"},
    {"code": "SEK", "symbol": "kr", "name": "Krona Thụy Điển", "country": "Thụy Điển", "decimals": 2, "default_rate_to_vnd": 2380.0, "symbol_position": "after"},
    {"code": "NOK", "symbol": "kr", "name": "Krone Na Uy", "country": "Na Uy", "decimals": 2, "default_rate_to_vnd": 2310.0, "symbol_position": "after"},
    {"code": "DKK", "symbol": "kr", "name": "Krone Đan Mạch", "country": "Đan Mạch", "decimals": 2, "default_rate_to_vnd": 3700.0, "symbol_position": "after"},
    {"code": "PLN", "symbol": "zł", "name": "Zloty Ba Lan", "country": "Ba Lan", "decimals": 2, "default_rate_to_vnd": 6350.0, "symbol_position": "after"},
    {"code": "TRY", "symbol": "₺", "name": "Lira Thổ Nhĩ Kỳ", "country": "Thổ Nhĩ Kỳ", "decimals": 2, "default_rate_to_vnd": 730.0, "symbol_position": "before"},
    {"code": "BRL", "symbol": "R$", "name": "Real Brazil", "country": "Brazil", "decimals": 2, "default_rate_to_vnd": 4400.0, "symbol_position": "before"},
    {"code": "MXN", "symbol": "Mex$", "name": "Peso Mexico", "country": "Mexico", "decimals": 2, "default_rate_to_vnd": 1260.0, "symbol_position": "before"},
    {"code": "ZAR", "symbol": "R", "name": "Rand Nam Phi", "country": "Nam Phi", "decimals": 2, "default_rate_to_vnd": 1410.0, "symbol_position": "before"},
]

CURRENCY_MAP: Dict[str, Dict[str, Any]] = {c["code"]: c for c in SUPPORTED_CURRENCIES}

_RATE_CACHE_TTL_SECONDS = 6 * 3600  # 6 giờ
_rates_cache: Dict[str, Any] = {
    "rates": {c["code"]: float(c["default_rate_to_vnd"]) for c in SUPPORTED_CURRENCIES},
    "fetched_at": 0.0,
    "source": "fallback",
}

_CURRENCY_ALIASES = {
    "VND": "VND", "VNĐ": "VND", "Đ": "VND", "D": "VND", "DONG": "VND", "VIETNAM DONG": "VND",
    "USD": "USD", "US$": "USD", "$": "USD", "DOLLAR": "USD",
    "EUR": "EUR", "€": "EUR", "EURO": "EUR",
    "GBP": "GBP", "£": "GBP", "POUND": "GBP",
    "MYR": "MYR", "RM": "MYR", "RINGGIT": "MYR",
    "SGD": "SGD", "S$": "SGD", "SG$": "SGD",
    "THB": "THB", "฿": "THB", "BAHT": "THB",
    "JPY": "JPY", "YEN": "JPY", "JP¥": "JPY",
    "KRW": "KRW", "₩": "KRW", "WON": "KRW",
    "CNY": "CNY", "RMB": "CNY", "CN¥": "CNY", "YUAN": "CNY",
    "TWD": "TWD", "NT$": "TWD", "NTD": "TWD",
    "HKD": "HKD", "HK$": "HKD",
    "AUD": "AUD", "A$": "AUD", "AU$": "AUD",
    "CAD": "CAD", "C$": "CAD", "CA$": "CAD",
    "CHF": "CHF", "FRANC": "CHF", "SFR": "CHF",
    "NZD": "NZD", "NZ$": "NZD",
    "IDR": "IDR", "RP": "IDR", "RUPIAH": "IDR",
    "PHP": "PHP", "₱": "PHP", "PESO": "PHP",
    "LAK": "LAK", "₭": "LAK", "KIP": "LAK",
    "KHR": "KHR", "៛": "KHR", "RIEL": "KHR",
    "MMK": "MMK", "KS": "MMK", "KYAT": "MMK",
    "BND": "BND", "B$": "BND",
    "INR": "INR", "₹": "INR", "RS": "INR", "RUPEE": "INR",
    "AED": "AED", "DHS": "AED", "DIRHAM": "AED",
    "SAR": "SAR", "RIYAL": "SAR",
    "RUB": "RUB", "₽": "RUB", "RUBLE": "RUB", "RUBLES": "RUB",
    "SEK": "SEK", "NOK": "NOK", "DKK": "DKK",
    "PLN": "PLN", "ZŁ": "PLN", "ZL": "PLN", "ZLOTY": "PLN",
    "TRY": "TRY", "₺": "TRY", "LIRA": "TRY",
    "BRL": "BRL", "R$": "BRL", "REAL": "BRL",
    "MXN": "MXN", "MEX$": "MXN",
    "ZAR": "ZAR", "RAND": "ZAR",
}


def normalize_currency_code(raw_code: Optional[str]) -> str:
    """Chuẩn hóa mã/ký hiệu tiền tệ về mã ISO 4217 thuộc danh mục hỗ trợ."""
    if not raw_code:
        return "VND"
    cleaned = str(raw_code).strip().upper()
    if cleaned in CURRENCY_MAP:
        return cleaned
    if cleaned in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[cleaned]
    for code in CURRENCY_MAP:
        if re.search(rf"\b{code}\b", cleaned):
            return code
    return "VND"


def get_currency_meta(currency: Optional[str]) -> Dict[str, Any]:
    """Lấy thông tin cấu hình của đơn vị tiền tệ."""
    code = normalize_currency_code(currency)
    return CURRENCY_MAP.get(code, CURRENCY_MAP["VND"])


def is_foreign_currency(currency: Optional[str]) -> bool:
    return normalize_currency_code(currency) != "VND"


def get_live_rates_to_vnd(force_refresh: bool = False) -> Dict[str, float]:
    """Lấy bảng tỷ giá quy đổi sang VNĐ (cache 6 giờ từ open.er-api.com, fallback an toàn)."""
    now = time.time()
    skip_network = os.getenv("DISABLE_LIVE_FX_FETCH", "").strip().lower() in ("1", "true", "yes")

    if not force_refresh and (now - _rates_cache["fetched_at"] < _RATE_CACHE_TTL_SECONDS) and _rates_cache["fetched_at"] > 0:
        return dict(_rates_cache["rates"])

    if skip_network:
        return dict(_rates_cache["rates"])

    try:
        with httpx.Client(timeout=2.5) as client:
            resp = client.get("https://open.er-api.com/v6/latest/USD")
            if resp.status_code == 200:
                payload = resp.json()
                usd_rates = payload.get("rates") or {}
                vnd_per_usd = float(usd_rates.get("VND") or 0.0)
                if vnd_per_usd > 1000.0:
                    updated = {c["code"]: float(c["default_rate_to_vnd"]) for c in SUPPORTED_CURRENCIES}
                    updated["VND"] = 1.0
                    updated["USD"] = round(vnd_per_usd, 2)
                    for item in SUPPORTED_CURRENCIES:
                        code = item["code"]
                        if code in ("VND", "USD"):
                            continue
                        per_usd = float(usd_rates.get(code) or 0.0)
                        if per_usd > 0:
                            raw_rate = vnd_per_usd / per_usd
                            updated[code] = round(raw_rate, 2) if raw_rate >= 10 else round(raw_rate, 4)
                    _rates_cache["rates"] = updated
                    _rates_cache["fetched_at"] = now
                    _rates_cache["source"] = "open.er-api.com"
                    return dict(updated)
    except Exception:
        pass

    # Fallback sang bảng tỷ giá chuẩn ngoại tuyến
    if _rates_cache["fetched_at"] == 0.0:
        _rates_cache["fetched_at"] = now - (_RATE_CACHE_TTL_SECONDS - 300)  # Thử lại sau 5 phút nếu vừa lỗi mạng
    return dict(_rates_cache["rates"])


def get_rate_to_vnd(currency: Optional[str]) -> float:
    """Trả về tỷ giá quy đổi 1 đơn vị ngoại tệ -> VNĐ."""
    code = normalize_currency_code(currency)
    if code == "VND":
        return 1.0
    rates = get_live_rates_to_vnd()
    return float(rates.get(code, CURRENCY_MAP[code]["default_rate_to_vnd"]))


def round_by_currency(value: Any, currency: Optional[str] = "VND") -> float:
    """Làm tròn số tiền theo đơn vị tiền tệ (VND: số nguyên; Ngoại tệ: tối đa 2 chữ số thập phân)."""
    try:
        num = float(value or 0.0)
    except (ValueError, TypeError):
        num = 0.0

    code = normalize_currency_code(currency)
    if code == "VND":
        return float(round(num))

    decimals = int(CURRENCY_MAP.get(code, {}).get("decimals", 2))
    if decimals == 0:
        # Nếu đồng tiền 0 số lẻ nhưng có phần lẻ thực tế thì vẫn giữ 2 chữ số, ngược lại làm tròn nguyên
        if abs(num - round(num)) < 1e-4:
            return float(round(num))
        return round(num, 2)
    return round(num, decimals)


def convert_to_vnd(amount: Any, currency: Optional[str] = "VND", exchange_rate: Optional[float] = None) -> float:
    """Quy đổi số tiền sang VNĐ (luôn làm tròn về số nguyên VNĐ)."""
    try:
        val = float(amount or 0.0)
    except (ValueError, TypeError):
        val = 0.0
    code = normalize_currency_code(currency)
    if code == "VND":
        return float(round(val))
    try:
        rate = float(exchange_rate) if exchange_rate is not None and float(exchange_rate) > 0 else get_rate_to_vnd(code)
    except (ValueError, TypeError):
        rate = get_rate_to_vnd(code)
    return float(round(val * rate))


def format_vnd(amount: Any) -> str:
    """Định dạng tiền VNĐ chuẩn dấu chấm ngăn cách hàng nghìn: 1.603.100đ"""
    try:
        val = float(amount or 0.0)
    except (ValueError, TypeError):
        val = 0.0
    return f"{val:,.0f}".replace(",", ".") + "đ"


def format_currency_amount(amount: Any, currency: Optional[str] = "VND") -> str:
    """Định dạng số tiền theo đúng ký hiệu & số thập phân của từng quốc gia."""
    code = normalize_currency_code(currency)
    meta = get_currency_meta(code)
    try:
        val = float(amount or 0.0)
    except (ValueError, TypeError):
        val = 0.0

    if code == "VND":
        return format_vnd(val)

    decimals = int(meta.get("decimals", 2))
    if decimals == 0 and abs(val - round(val)) < 1e-4:
        num_str = f"{val:,.0f}"
    else:
        num_str = f"{val:,.2f}"

    sym = meta["symbol"]
    if meta.get("symbol_position") == "after":
        return f"{num_str} {sym}"
    if sym in ("RM", "AED", "SAR", "CHF", "Rp", "Ks"):
        return f"{sym} {num_str}"
    return f"{sym}{num_str}"


def format_amount_with_vnd(amount: Any, currency: Optional[str] = "VND", exchange_rate: Optional[float] = None) -> str:
    """Trả về chuỗi tiền gốc kèm quy đổi VNĐ nếu là ngoại tệ."""
    code = normalize_currency_code(currency)
    base_str = format_currency_amount(amount, code)
    if code == "VND":
        return base_str
    vnd_val = convert_to_vnd(amount, code, exchange_rate)
    return f"{base_str} (≈ {format_vnd(vnd_val)})"


def detect_invoice_currency(parsed_json: Optional[dict], raw_text: str = "") -> str:
    """
    Nhận diện đơn vị tiền tệ đa quốc gia cho hóa đơn:
    Kết hợp kết quả của Gemini + ký hiệu tiền tệ + từ khóa quốc gia/thành phố/ngôn ngữ.
    """
    data = parsed_json if isinstance(parsed_json, dict) else {}
    inv_type = str(data.get("invoice_type") or "").strip()
    if inv_type == "Document/Form":
        return "VND"

    llm_raw = str(data.get("currency") or "").strip()
    llm_code = normalize_currency_code(llm_raw) if llm_raw else ""

    store_name = str(data.get("store_name") or "")
    store_addr = str(data.get("store_address") or "")
    items_text = " ".join(
        str(it.get("item_name") or it.get("name") or "")
        for it in (data.get("items") or [])
        if isinstance(it, dict)
    )
    enriched_text = str(data.get("raw_text_enriched") or "")
    combined = f"{store_name}\n{store_addr}\n{items_text}\n{enriched_text}\n{raw_text or ''}"
    low = combined.lower()

    # 1. Tín hiệu ký hiệu & mã tiền tệ đặc trưng không nhầm lẫn
    explicit_symbol_rules = [
        ("MYR", [r"\brm\s*\d", r"\(rm\)", r"\bmyr\b", r"\bamount\s*\(rm\)", r"\btax\s*\(rm\)"]),
        ("SGD", [r"\bs\$\s*\d", r"\bsg\$\s*\d", r"\bsgd\b"]),
        ("TWD", [r"\bnt\$\s*\d", r"\bntd\b", r"\btwd\b"]),
        ("HKD", [r"\bhk\$\s*\d", r"\bhkd\b"]),
        ("AUD", [r"\bau?\$\s*\d", r"\baud\b"]),
        ("CAD", [r"\bc[a]?\$\s*\d", r"\bcad\b"]),
        ("NZD", [r"\bnz\$\s*\d", r"\bnzd\b"]),
        ("BND", [r"\bb\$\s*\d", r"\bbnd\b"]),
        ("MXN", [r"\bmex\$\s*\d", r"\bmxn\b"]),
        ("BRL", [r"\br\$\s*\d", r"\bbrl\b"]),
        ("EUR", [r"€\s*\d", r"\d\s*€", r"\beur\b", r"\beuro\b"]),
        ("GBP", [r"£\s*\d", r"\d\s*£", r"\bgbp\b"]),
        ("THB", [r"฿\s*\d", r"\d\s*฿", r"\bthb\b", r"\bbaht\b"]),
        ("KRW", [r"₩\s*\d", r"\d\s*₩", r"\bkrw\b", r"\bwon\b"]),
        ("IDR", [r"\brp\.?\s*\d", r"\bidr\b", r"\brupiah\b"]),
        ("PHP", [r"₱\s*\d", r"\d\s*₱", r"\bphp\b"]),
        ("INR", [r"₹\s*\d", r"\d\s*₹", r"\binr\b", r"\brs\.?\s*\d"]),
        ("LAK", [r"₭\s*\d", r"\d\s*₭", r"\blak\b"]),
        ("KHR", [r"៛\s*\d", r"\d\s*៛", r"\bkhr\b"]),
        ("MMK", [r"\bmmk\b", r"\bks\.?\s*\d", r"\d\s*kyat\b"]),
        ("RUB", [r"₽\s*\d", r"\d\s*₽", r"\brub\b", r"\bруб"]),
        ("PLN", [r"\d\s*zł", r"\bpln\b"]),
        ("TRY", [r"₺\s*\d", r"\d\s*₺", r"\btry\b"]),
        ("CHF", [r"\bchf\s*\d", r"\d\s*chf\b", r"\bchf\b"]),
        ("AED", [r"\baed\s*\d", r"\d\s*aed\b", r"\bdhs\.?\s*\d", r"\baed\b"]),
        ("SAR", [r"\bsar\s*\d", r"\d\s*sar\b", r"\bsar\b"]),
        ("SEK", [r"\bsek\b"]),
        ("NOK", [r"\bnok\b"]),
        ("DKK", [r"\bdkk\b"]),
        ("ZAR", [r"\bzar\b"]),
        ("JPY", [r"\bjpy\b", r"\d\s*円"]),
        ("CNY", [r"\bcny\b", r"\brmb\b"]),
        ("USD", [r"\busd\b", r"\bus\$\s*\d"]),
    ]

    for code, patterns in explicit_symbol_rules:
        if any(re.search(pat, combined, re.IGNORECASE) for pat in patterns):
            return code

    # 2. Tín hiệu VND rõ ràng (khi không chứa ký hiệu ngoại tệ rõ ràng phía trên)
    has_vn_keywords = any(
        kw in low
        for kw in [
            "việt nam", "viet nam", "vietnam", "vnđ", "vnd", "thuế gtgt", "thue gtgt",
            "thành tiền", "thanh tien", "hóa đơn bán hàng", "phiếu thanh toán", "mã số thuế",
            "tổng thanh toán", "tiền mặt", "tiền thối", "hồ chí minh", "tp.hcm", "hà nội", "đà nẵng",
        ]
    ) or bool(re.search(r"\d[\d.,]*\s*(?:vnđ|vnd|đồng)\b", low))

    # 3. Nhận diện theo bảng chữ cái bản địa & địa danh / loại hình công ty từng quốc gia
    if re.search(r"[\u0E00-\u0E7F]", combined) or any(k in low for k in ["thailand", "bangkok", "chiang mai", "phuket"]):
        return "THB"
    if re.search(r"[\uAC00-\uD7AF\u1100-\u11FF]", combined) or any(k in low for k in ["korea", "seoul", "busan", "incheon"]):
        return "KRW"
    if re.search(r"[\u3040-\u30FF]", combined) or any(k in low for k in ["japan", "tokyo", "osaka", "kyoto", "nagoya", "sapporo"]):
        return "JPY"
    if any(k in low for k in ["sdn bhd", "sdn. bhd", "malaysia", "selangor", "kuala lumpur", "klang", "johor", "penang", "melaka", "perak", "sarawak", "sabah"]):
        return "MYR"
    if any(k in low for k in ["pte ltd", "pte. ltd", "singapore", "changi", "orchard road"]):
        return "SGD"
    if any(k in low for k in ["pty ltd", "pty. ltd", "australia", "sydney", "melbourne", "brisbane", "perth"]):
        return "AUD"
    if any(k in low for k in ["taiwan", "taipei", "taichung", "kaohsiung"]):
        return "TWD"
    if any(k in low for k in ["hong kong", "hongkong", "kowloon"]):
        return "HKD"
    if any(k in low for k in ["china", "beijing", "shanghai", "shenzhen", "guangzhou", "人民"]):
        return "CNY"
    if any(k in low for k in ["united states", "u.s.a", "new york", "california", "los angeles", "texas", "florida", "chicago"]):
        return "USD"
    if any(k in low for k in ["united kingdom", "london", "manchester", "birmingham"]):
        return "GBP"
    if any(k in low for k in ["germany", "deutschland", "berlin", "munich", "france", "paris", "italy", "spain", "madrid", "barcelona", "netherlands", "amsterdam", "mwst", "tva"]):
        return "EUR"
    if any(k in low for k in ["canada", "toronto", "vancouver", "montreal", "calgary", "ottawa"]):
        return "CAD"
    if any(k in low for k in ["switzerland", "zurich", "zürich", "geneva", "basel"]):
        return "CHF"
    if any(k in low for k in ["new zealand", "auckland", "wellington", "christchurch"]):
        return "NZD"
    if any(k in low for k in ["indonesia", "jakarta", "surabaya", "bandung", "bali"]):
        return "IDR"
    if any(k in low for k in ["philippines", "manila", "makati", "cebu", "quezon city"]):
        return "PHP"
    if any(k in low for k in ["india", "mumbai", "new delhi", "bengaluru", "bangalore", "chennai", "gstin"]):
        return "INR"
    if any(k in low for k in ["dubai", "abu dhabi", "u.a.e", "united arab emirates"]):
        return "AED"
    if any(k in low for k in ["saudi arabia", "riyadh", "jeddah"]):
        return "SAR"
    if re.search(r"[\u0400-\u04FF]", combined) or any(k in low for k in ["russia", "moscow"]):
        return "RUB"
    if re.search(r"[\u0E80-\u0EFF]", combined) or any(k in low for k in ["laos", "vientiane"]):
        return "LAK"
    if re.search(r"[\u1780-\u17FF]", combined) or any(k in low for k in ["cambodia", "phnom penh", "siem reap"]):
        return "KHR"
    if re.search(r"[\u1000-\u109F]", combined) or any(k in low for k in ["myanmar", "yangon", "mandalay"]):
        return "MMK"
    if any(k in low for k in ["brunei", "bandar seri begawan"]):
        return "BND"

    # Ký hiệu ¥ nhưng không có Hiragana/Katakana hoặc địa danh Nhật -> kiểm tra LLM hoặc CNY/JPY
    if "¥" in combined or "￥" in combined:
        if llm_code in ("JPY", "CNY"):
            return llm_code
        return "JPY" if re.search(r"[\u3040-\u30FF]", combined) else "CNY" if re.search(r"[\u4E00-\u9FFF]", combined) else "JPY"

    # Ký hiệu $ đứng riêng -> ưu tiên mã LLM nếu là nước dùng $
    if "$" in combined:
        if llm_code in ("USD", "SGD", "AUD", "CAD", "NZD", "HKD", "TWD", "BND", "MXN"):
            return llm_code
        if not has_vn_keywords:
            return "USD"

    if has_vn_keywords:
        return "VND"

    if llm_code and llm_code in CURRENCY_MAP:
        return llm_code

    return "VND"


def enrich_invoice_currency_fields(inv: Optional[dict]) -> Optional[dict]:
    """Đảm bảo dict hóa đơn luôn có đủ currency, exchange_rate, total_amount_vnd & subtotal chuẩn."""
    if not inv or not isinstance(inv, dict):
        return inv

    inv_type = str(inv.get("invoice_type") or "Other").strip()
    if inv_type == "Document/Form":
        inv["currency"] = "VND"
        inv["exchange_rate"] = 1.0
        inv["total_amount_vnd"] = 0.0
        inv["subtotal"] = 0.0
        return inv

    raw_curr = str(inv.get("currency") or "").strip()
    curr = normalize_currency_code(raw_curr) if raw_curr else detect_invoice_currency(inv, str(inv.get("raw_text") or ""))

    # Nếu bản ghi cũ chưa lưu đúng ngoại tệ dù văn bản/địa chỉ rõ ràng là ngoại tệ -> tự suy luận lại
    if not raw_curr or (curr == "VND"):
        detected = detect_invoice_currency({**inv, "currency": raw_curr}, str(inv.get("raw_text") or ""))
        if detected != "VND":
            curr = detected

    inv["currency"] = curr
    total_val = round_by_currency(inv.get("total_amount") or 0.0, curr)
    tax_val = round_by_currency(inv.get("tax_amount") or 0.0, curr)
    inv["total_amount"] = total_val
    inv["tax_amount"] = tax_val
    inv["subtotal"] = round_by_currency(max(0.0, total_val - tax_val), curr)

    if curr == "VND":
        inv["exchange_rate"] = 1.0
        inv["total_amount_vnd"] = float(round(total_val))
    else:
        try:
            saved_rate = float(inv.get("exchange_rate") or 0.0)
        except (ValueError, TypeError):
            saved_rate = 0.0
        rate = saved_rate if saved_rate > 1.0 else get_rate_to_vnd(curr)
        inv["exchange_rate"] = rate
        try:
            saved_vnd = float(inv.get("total_amount_vnd") or 0.0)
        except (ValueError, TypeError):
            saved_vnd = 0.0
        # Tính lại nếu chưa có hoặc lệch rõ rệt so với total_val * rate
        expected_vnd = convert_to_vnd(total_val, curr, rate)
        inv["total_amount_vnd"] = expected_vnd if saved_vnd <= 0 or saved_rate <= 1.0 else float(round(saved_vnd))

    return inv


def list_currencies_payload(force_refresh: bool = False) -> dict:
    """Trả về payload API danh sách toàn bộ tiền tệ kèm tỷ giá VNĐ hiện hành."""
    rates = get_live_rates_to_vnd(force_refresh=force_refresh)
    items = []
    for c in SUPPORTED_CURRENCIES:
        code = c["code"]
        items.append({
            "code": code,
            "symbol": c["symbol"],
            "name": c["name"],
            "country": c["country"],
            "decimals": c["decimals"],
            "symbol_position": c["symbol_position"],
            "rate_to_vnd": float(rates.get(code, c["default_rate_to_vnd"])),
        })
    return {
        "base": "VND",
        "source": _rates_cache.get("source", "fallback"),
        "count": len(items),
        "currencies": items,
    }
