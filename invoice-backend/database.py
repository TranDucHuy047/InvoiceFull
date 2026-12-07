import weaviate
try:
    from weaviate.gql.get import HybridFusion
except ImportError:
    HybridFusion = None
import os
import time

from currency_service import (
    normalize_currency_code,
    round_by_currency,
    get_rate_to_vnd,
    convert_to_vnd,
    enrich_invoice_currency_fields,
)

# Lấy URL từ biến môi trường (nếu chạy Docker), ngược lại fallback về localhost (nếu chạy code chay)
from dotenv import load_dotenv
load_dotenv()
WEAVIATE_URL = os.getenv("WEAVIATE_URL", "http://127.0.0.1:8080")
client = weaviate.Client(url=WEAVIATE_URL)
import json
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CHAT_HISTORY_FILE = os.path.join(BASE_DIR, "chat_history.json")

def load_chat_history():
    if os.path.exists(CHAT_HISTORY_FILE):
        try:
            with open(CHAT_HISTORY_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading chat history: {e}")
    return {}

def save_chat_history():
    try:
        with open(CHAT_HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(chat_history_db, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving chat history: {e}")

chat_history_db = load_chat_history()

def reload_chat_history() -> dict:
    """Nạp lại lịch sử chat từ đĩa vào biến dict hiện có trên RAM (giữ nguyên reference)."""
    loaded = load_chat_history()
    if isinstance(loaded, dict):
        chat_history_db.clear()
        chat_history_db.update(loaded)
    return chat_history_db

def setup_database():
    """Khởi tạo cấu trúc Schema Parent/Child cho Hierarchical Chunking.
    Chỉ tạo schema khi chưa tồn tại, giữ nguyên dữ liệu cũ."""
    
    # Nếu schema đã tồn tại → bỏ qua, KHÔNG xóa dữ liệu
    # Nâng cấp schema cho đợt 9: Thêm các thuộc tính mới
    if client.schema.exists("Invoice"):
        try:
            client.schema.property.create("Invoice", {"name": "user_id", "dataType": ["number"]})
            print("[*] Added user_id property")
        except Exception as e:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "is_deleted", "dataType": ["boolean"]})
            print("[*] Added is_deleted property")
        except Exception:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "deleted_at", "dataType": ["date"]})
            print("[*] Added deleted_at property")
        except Exception:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "image_path", "dataType": ["text"]})
            print("[*] Added image_path property")
        except Exception:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "tax_amount", "dataType": ["number"]})
            print("[*] Added tax_amount property")
        except Exception:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "invoice_type", "dataType": ["text"]})
            print("[*] Added invoice_type property")
        except Exception:
            pass
        try:
            client.schema.property.create("Invoice", {"name": "delete_reason", "dataType": ["text"]})
            print("[*] Added delete_reason property")
        except Exception:
            pass
        for prop_name, prop_type in [("currency", "text"), ("exchange_rate", "number"), ("total_amount_vnd", "number")]:
            try:
                client.schema.property.create("Invoice", {"name": prop_name, "dataType": [prop_type]})
                print(f"[*] Added {prop_name} property")
            except Exception:
                pass

    if client.schema.exists("InvoiceItem"):
        try:
            client.schema.property.create("InvoiceItem", {"name": "unit", "dataType": ["text"]})
            print("[*] Added unit property to InvoiceItem")
        except Exception:
            pass

    if client.schema.exists("Invoice") and client.schema.exists("InvoiceItem"):
        print("[*] Weaviate Schema đã tồn tại và sẵn sàng.")
        return

    # 1. Tạo Schema cho Chunk Con (Từng món hàng) — chỉ khi chưa có
    if not client.schema.exists("InvoiceItem"):
        item_schema = {
            "class": "InvoiceItem",
            "description": "Dữ liệu chi tiết từng món hàng (Chunk con)",
            "properties": [
                {"name": "item_name", "dataType": ["text"]},
                {"name": "unit", "dataType": ["text"]},
                {"name": "quantity", "dataType": ["number"]},
                {"name": "unit_price", "dataType": ["number"]},
                {"name": "total_price", "dataType": ["number"]},
                {"name": "invoice_id_ref", "dataType": ["text"]},
                {"name": "user_id", "dataType": ["number"]}
            ]
        }
        client.schema.create_class(item_schema)
    
    # 2. Tạo Schema cho Chunk Cha (Hóa đơn tổng) — chỉ khi chưa có
    if not client.schema.exists("Invoice"):
        invoice_schema = {
            "class": "Invoice",
            "description": "Dữ liệu tổng thể của hóa đơn (Chunk cha)",
            "properties": [
                {"name": "invoice_id", "dataType": ["text"]},
                {"name": "store_name", "dataType": ["text"]},
                {"name": "store_address", "dataType": ["text"]},
                {"name": "date", "dataType": ["text"]},
                {"name": "invoice_type", "dataType": ["text"]},
                {"name": "currency", "dataType": ["text"]},
                {"name": "exchange_rate", "dataType": ["number"]},
                {"name": "total_amount_vnd", "dataType": ["number"]},
                {"name": "total_amount", "dataType": ["number"]},
                {"name": "tax_amount", "dataType": ["number"]},
                {"name": "user_id", "dataType": ["number"]},
                {"name": "is_deleted", "dataType": ["boolean"]},
                {"name": "is_submitted", "dataType": ["boolean"]},
                {"name": "deleted_at", "dataType": ["date"]},
                {"name": "delete_reason", "dataType": ["text"]},
                {"name": "image_path", "dataType": ["text"]},
                {"name": "raw_text", "dataType": ["text"]},
                {
                    "name": "hasItems",
                    "dataType": ["InvoiceItem"],
                    "description": "Liên kết chéo (Cross-reference) đến các món hàng"
                }
            ]
        }
        client.schema.create_class(invoice_schema)
            
    print("[*] Đã khởi tạo thành công Weaviate Schema (Invoice & InvoiceItem).")


def save_invoice(invoice_data, user_id: int = 0, is_submitted: bool = False):
    """Thuật toán Hierarchical Chunking: Lưu và liên kết vector (Hỗ trợ đa tiền tệ & quy đổi VNĐ)"""
    inv_type = getattr(invoice_data, "invoice_type", "Other") or "Other"
    if inv_type == "Document/Form":
        curr = "VND"
        rate = 1.0
    else:
        curr = normalize_currency_code(getattr(invoice_data, "currency", "VND"))
        raw_rate = getattr(invoice_data, "exchange_rate", None)
        try:
            rate_f = float(raw_rate or 0.0)
        except (ValueError, TypeError):
            rate_f = 0.0
        rate = 1.0 if curr == "VND" else (rate_f if rate_f > 1.0 else get_rate_to_vnd(curr))

    tot_val = round_by_currency(invoice_data.total_amount or 0.0, curr)
    tax_val = round_by_currency(getattr(invoice_data, "tax_amount", 0.0) or 0.0, curr)
    tot_vnd = 0.0 if inv_type == "Document/Form" else convert_to_vnd(tot_val, curr, rate)

    inv_obj = {
        "invoice_id": invoice_data.invoice_id,
        "store_name": invoice_data.store_name,
        "store_address": getattr(invoice_data, "store_address", "") or "",
        "date": invoice_data.date,
        "invoice_type": inv_type,
        "currency": curr,
        "exchange_rate": float(rate),
        "total_amount_vnd": float(tot_vnd),
        "total_amount": float(tot_val),
        "tax_amount": float(tax_val),
        "raw_text": invoice_data.raw_text,
        "image_path": getattr(invoice_data, "image_path", "") or "",
        "user_id": int(user_id),
        "is_deleted": False,
        "delete_reason": getattr(invoice_data, "delete_reason", "") or "",
        "is_submitted": bool(is_submitted or getattr(invoice_data, "is_submitted", False))
    }

    # Bước 1: Lưu thông tin Cha (Invoice) (Tự động đồng bộ schema nếu Weaviate vừa khởi động lại)
    try:
        invoice_uuid = client.data_object.create(data_object=inv_obj, class_name="Invoice")
    except Exception:
        setup_database()
        invoice_uuid = client.data_object.create(data_object=inv_obj, class_name="Invoice")

    # Bước 2 & 3: Băm nhỏ từng món hàng (Chunking) và tạo Liên kết (Cross-Reference)
    saved_chunks = 0
    if invoice_data.items:
        for item in invoice_data.items:
            if isinstance(item, dict):
                i_name = str(item.get("item_name", "") or item.get("name", "") or "")
                i_unit_label = str(item.get("unit", "") or "")
                raw_qty = item.get("quantity", 1)
                raw_u = item.get("unit_price", 0.0)
                raw_t = item.get("total_price", 0.0)
            else:
                i_name = str(getattr(item, "item_name", "") or getattr(item, "name", "") or "")
                i_unit_label = str(getattr(item, "unit", "") or "")
                raw_qty = getattr(item, "quantity", 1)
                raw_u = getattr(item, "unit_price", 0.0)
                raw_t = getattr(item, "total_price", 0.0)

            try:
                i_qty_f = float(raw_qty if raw_qty is not None else 1)
            except (ValueError, TypeError):
                i_qty_f = 1.0
            if i_qty_f < 0:
                i_qty_f = 1.0
            i_qty = int(i_qty_f) if i_qty_f == int(i_qty_f) else round(i_qty_f, 3)
            i_unit = round_by_currency(raw_u or 0.0, curr)
            i_total = round_by_currency(raw_t or 0.0, curr)

            item_obj = {
                "item_name": i_name,
                "unit": i_unit_label,
                "quantity": i_qty,
                "unit_price": i_unit,
                "total_price": i_total,
                "invoice_id_ref": invoice_data.invoice_id,
                "user_id": int(user_id)
            }
            try:
                item_uuid = client.data_object.create(data_object=item_obj, class_name="InvoiceItem")
            except Exception:
                setup_database()
                item_uuid = client.data_object.create(data_object=item_obj, class_name="InvoiceItem")
            
            # Trỏ mũi tên liên kết từ Cha xuống Con
            client.data_object.reference.add(
                from_class_name="Invoice",
                from_uuid=invoice_uuid,
                from_property_name="hasItems",
                to_class_name="InvoiceItem",
                to_uuid=item_uuid
            )
            saved_chunks += 1
            
    print(f"[*] Đã lưu hóa đơn {invoice_data.invoice_id} kèm {saved_chunks} món hàng vào Weaviate.")

def _resolve_image_path(inv: dict) -> dict:
    """Tự động khôi phục đường dẫn ảnh nếu file tồn tại trong thư mục uploads/ và chuẩn hóa đa tiền tệ"""
    if not inv or not isinstance(inv, dict):
        return inv
    inv_id = inv.get("invoice_id")
    if inv_id and not inv.get("image_path"):
        uploads_dir = os.path.join(BASE_DIR, "uploads")
        for ext in ("jpg", "png", "jpeg", "webp"):
            candidate = f"{inv_id}.{ext}"
            if os.path.exists(os.path.join(uploads_dir, candidate)):
                inv["image_path"] = f"uploads/{candidate}"
                break
    if not inv.get("invoice_type"):
        inv["invoice_type"] = "Other"
    enrich_invoice_currency_fields(inv)
    return inv

def get_invoice_by_id(invoice_id: str, user_id: int = 0):
    """Truy vấn hóa đơn từ Weaviate dựa vào invoice_id kèm liên kết chéo và kiểm tra quyền sở hữu"""
    where_cond = {
        "path": ["invoice_id"],
        "operator": "Equal",
        "valueString": invoice_id
    }
    if user_id and int(user_id) > 0:
        where_cond = {
            "operator": "And",
            "operands": [
                where_cond,
                {"path": ["user_id"], "operator": "Equal", "valueNumber": int(user_id)}
            ]
        }

    inv_fields = [
        "invoice_id", "store_name", "store_address", "date", "invoice_type",
        "currency", "exchange_rate", "total_amount_vnd",
        "total_amount", "tax_amount", "raw_text", "user_id", "is_deleted",
        "delete_reason", "image_path", "is_submitted",
        "hasItems {... on InvoiceItem { item_name unit quantity unit_price total_price }}",
    ]
    result = client.query.get("Invoice", inv_fields).with_where(where_cond).do()

    if result and result.get("errors"):
        setup_database()
        result = client.query.get("Invoice", inv_fields).with_where(where_cond).do()
    
    try:
        items = result["data"]["Get"]["Invoice"]
        if items:
            return _resolve_image_path(items[0])
    except Exception as e:
        print(f"[!] Lỗi khi truy vấn hóa đơn {invoice_id}: {e}")
    return None    

# ==========================================
# --- NÂNG CẤP: HYBRID VECTOR SEARCH (BM25 + DENSE VECTOR) ---
# ==========================================

def _filter_hybrid_results(items: list, min_score: float = 0.0, keep_min_if_nonempty: int = 0) -> list:
    """Lọc kết quả Hybrid Search theo ngưỡng score (relativeScoreFusion), tránh rỗng trên tập dữ liệu nhỏ."""
    if not items:
        return []
    if min_score <= 0.0:
        return items
    # Nếu là kết quả fallback nearText (không có _additional.score) thì giữ nguyên vì Weaviate đã lọc theo distance
    if not any("score" in (item.get("_additional") or {}) for item in items):
        return items

    filtered = []
    for item in items:
        add_info = item.get("_additional") or {}
        try:
            score = float(add_info.get("score", 0.0) or 0.0)
        except (ValueError, TypeError):
            score = 0.0
        if score >= min_score:
            filtered.append(item)

    if not filtered and keep_min_if_nonempty > 0:
        return items[:keep_min_if_nonempty]
    return filtered


def _execute_hybrid_query(
    class_name: str,
    fields: list,
    query_text: str,
    properties: list,
    where_filter: dict,
    limit: int,
    alpha: float = 0.5,
    fallback_fields: list = None,
    fallback_properties: list = None,
    near_text_distance: float = 0.75,
) -> list:
    """Thực thi Hybrid Search (BM25 + Dense Vector) trên Weaviate kèm retry schema cũ và fallback nearText."""
    q_str = str(query_text or "").strip()
    if not q_str:
        return []

    def _run_hybrid(sel_fields, sel_props):
        hybrid_kwargs = {
            "query": q_str,
            "alpha": float(alpha),
            "properties": sel_props,
        }
        if HybridFusion is not None:
            hybrid_kwargs["fusion_type"] = HybridFusion.RELATIVE_SCORE

        q = (
            client.query.get(class_name, sel_fields)
            .with_hybrid(**hybrid_kwargs)
            .with_additional(["score"])
        )
        if where_filter:
            q = q.with_where(where_filter)
        return q.with_limit(limit).do()

    try:
        result = _run_hybrid(fields, properties)
        if result and result.get("errors") and (fallback_fields or fallback_properties):
            result = _run_hybrid(fallback_fields or fields, fallback_properties or properties)

        items = (result or {}).get("data", {}).get("Get", {}).get(class_name)
        if items is not None:
            return items or []
    except Exception:
        pass

    # Fallback an toàn về pure vector search nếu Weaviate node cũ hoặc module hybrid gặp sự cố
    try:
        q_fb = client.query.get(class_name, fallback_fields or fields).with_near_text({
            "concepts": [q_str],
            "distance": near_text_distance,
        })
        if where_filter:
            q_fb = q_fb.with_where(where_filter)
        fb_res = q_fb.with_limit(limit).do()
        return (fb_res or {}).get("data", {}).get("Get", {}).get(class_name, []) or []
    except Exception:
        return []


def search_relevant_items(
    question: str,
    invoice_id: str,
    limit: int = 25,
    max_distance: float = 0.75,
    user_id: int = None,
    alpha: float = 0.5,
    min_score: float = 0.0,
):
    """Hybrid Vector Search (BM25 + Dense Vector) trên Chunk con InvoiceItem."""
    where_filter = {
        "path": ["invoice_id_ref"],
        "operator": "Equal",
        "valueString": invoice_id,
    }
    if user_id is not None:
        where_filter = {
            "operator": "And",
            "operands": [
                where_filter,
                {"path": ["user_id"], "operator": "Equal", "valueNumber": int(user_id)},
            ],
        }

    items = _execute_hybrid_query(
        class_name="InvoiceItem",
        fields=["item_name", "unit", "quantity", "unit_price", "total_price"],
        query_text=question,
        properties=["item_name", "unit"],
        where_filter=where_filter,
        limit=limit,
        alpha=alpha,
        fallback_fields=["item_name", "quantity", "unit_price", "total_price"],
        fallback_properties=["item_name"],
        near_text_distance=max_distance,
    )
    return _filter_hybrid_results(items, min_score=min_score, keep_min_if_nonempty=3)


def global_search_invoices(
    search_query: str,
    limit: int = 15,
    max_distance: float = 0.7,
    user_id: int = 0,
    alpha: float = 0.5,
    min_score: float = 0.15,
):
    """Tìm kiếm hóa đơn/tài liệu toàn hệ thống bằng Hybrid Vector Search (BM25 + Dense Vector)."""
    where_filter = {
        "operator": "And",
        "operands": [
            {"path": ["user_id"], "operator": "Equal", "valueNumber": int(user_id)},
            {"path": ["is_deleted"], "operator": "NotEqual", "valueBoolean": True},
        ],
    }

    invoices = _execute_hybrid_query(
        class_name="Invoice",
        fields=[
            "invoice_id",
            "store_name",
            "store_address",
            "date",
            "invoice_type",
            "currency",
            "exchange_rate",
            "total_amount_vnd",
            "total_amount",
            "tax_amount",
            "image_path",
            "raw_text",
        ],
        query_text=search_query,
        properties=["store_name", "store_address", "date", "invoice_type", "raw_text"],
        where_filter=where_filter,
        limit=limit,
        alpha=alpha,
        fallback_fields=["invoice_id", "store_name", "store_address", "date", "total_amount", "image_path", "raw_text"],
        fallback_properties=["store_name", "store_address", "raw_text"],
        near_text_distance=max_distance,
    )
    filtered_invs = _filter_hybrid_results(invoices, min_score=min_score, keep_min_if_nonempty=3)
    for inv in filtered_invs:
        enrich_invoice_currency_fields(inv)
    return filtered_invs


def global_search_items(
    search_query: str,
    limit: int = 30,
    max_distance: float = 0.7,
    user_id: int = 0,
    alpha: float = 0.5,
    min_score: float = 0.15,
):
    """Tìm kiếm món hàng/trường dữ liệu toàn hệ thống bằng Hybrid Vector Search (BM25 + Dense Vector)."""
    where_filter = {
        "path": ["user_id"],
        "operator": "Equal",
        "valueNumber": int(user_id),
    }

    items = _execute_hybrid_query(
        class_name="InvoiceItem",
        fields=["item_name", "unit", "quantity", "unit_price", "total_price", "invoice_id_ref"],
        query_text=search_query,
        properties=["item_name", "unit"],
        where_filter=where_filter,
        limit=limit,
        alpha=alpha,
        fallback_fields=["item_name", "quantity", "total_price", "invoice_id_ref"],
        fallback_properties=["item_name"],
        near_text_distance=max_distance,
    )
    return _filter_hybrid_results(items, min_score=min_score, keep_min_if_nonempty=5)

def get_all_active_items_for_user(user_id: int = 0):
    """Lấy danh sách tất cả món hàng từ các hóa đơn chưa bị xóa của user"""
    try:
        where_cond = {
            "operator": "And",
            "operands": [
                {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id},
                {"path": ["is_deleted"], "operator": "NotEqual", "valueBoolean": True}
            ]
        }
        inv_res = client.query.get(
            "Invoice",
            ["invoice_id", "store_name", "store_address", "date", "invoice_type", "currency", "exchange_rate", "total_amount", "total_amount_vnd", "raw_text"],
        ).with_where(where_cond).with_limit(200).do()
        invoices = inv_res.get("data", {}).get("Get", {}).get("Invoice", [])
        for inv in invoices:
            enrich_invoice_currency_fields(inv)
        inv_map = {inv["invoice_id"]: inv for inv in invoices if inv.get("invoice_id")}
        
        if not inv_map:
            return []
            
        item_res = client.query.get("InvoiceItem", ["item_name", "quantity", "unit_price", "total_price", "invoice_id_ref"]).with_where(
            {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
        ).with_limit(500).do()
        items = item_res.get("data", {}).get("Get", {}).get("InvoiceItem", [])
        
        active_items = []
        for it in items:
            ref = it.get("invoice_id_ref")
            if ref in inv_map and it.get("item_name") and str(it.get("item_name")).strip():
                parent = inv_map[ref]
                curr = parent.get("currency", "VND")
                rate = float(parent.get("exchange_rate") or 1.0)
                it["store_name"] = parent.get("store_name", "")
                it["store_address"] = parent.get("store_address", "")
                it["date"] = parent.get("date", "")
                it["currency"] = curr
                it["exchange_rate"] = rate
                raw_price = float(it.get("total_price", 0.0) or it.get("unit_price", 0.0) or 0.0)
                it["total_price_vnd"] = convert_to_vnd(raw_price, curr, rate)
                active_items.append(it)
                
        # Sắp xếp các món theo giá tiền quy đổi VNĐ giảm dần (đắt nhất lên đầu)
        active_items.sort(key=lambda x: float(x.get("total_price_vnd", 0.0) or 0.0), reverse=True)
        return active_items
    except Exception as e:
        print(f"[!] Lỗi get_all_active_items_for_user: {e}")
        return []



# ==========================================
# --- NÂNG CẤP: LẤY TẤT CẢ HÓA ĐƠN + SẮP XẾP THEO NGÀY ---
# ==========================================

def get_all_invoices_sorted(descending: bool = True, user_id: int = 0):
    """Lấy tất cả hóa đơn và sắp xếp theo thời gian tải lên.
    descending=True: mới nhất trước, descending=False: cũ nhất trước."""
    try:
        where_cond = {
            "operator": "And",
            "operands": [
                {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id},
                {"path": ["is_deleted"], "operator": "NotEqual", "valueBoolean": True}
            ]
        }
        result = client.query.get(
            "Invoice",
            ["invoice_id", "store_name", "store_address", "date", "invoice_type", "currency", "exchange_rate", "total_amount_vnd", "total_amount", "tax_amount", "image_path", "raw_text"],
        ).with_additional(["creationTimeUnix"]).with_where(where_cond).with_limit(100).do()
        invoices = result.get("data", {}).get("Get", {}).get("Invoice", []) or []
        for inv in invoices:
            _resolve_image_path(inv)
    except Exception as e:
        print(f"[!] Lỗi khi lấy danh sách hóa đơn đã sắp xếp: {e}")
        return []
    
    # Sắp xếp theo thời gian upload
    invoices.sort(key=lambda inv: int(inv.get("_additional", {}).get("creationTimeUnix", 0)), reverse=descending)
    
    return invoices

# ==========================================
# --- NÂNG CẤP ĐỢT 8: CRUD HÓA ĐƠN (LỌC, XÓA) ---
# ==========================================

def get_filtered_invoices(min_amount: float = None, max_amount: float = None, limit: int = 100, user_id: int = 0):
    """Đợt 8: Truy vấn danh sách hóa đơn, hỗ trợ lọc theo số tiền"""
    
    where_operands = [
        {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id},
        {"path": ["is_deleted"], "operator": "NotEqual", "valueBoolean": True}
    ]

    
    if min_amount is not None:
        where_operands.append({"path": ["total_amount"], "operator": "GreaterThanEqual", "valueNumber": min_amount})
    if max_amount is not None:
        where_operands.append({"path": ["total_amount"], "operator": "LessThanEqual", "valueNumber": max_amount})
        
    query = client.query.get("Invoice", ["invoice_id", "store_name", "store_address", "date", "invoice_type", "currency", "exchange_rate", "total_amount_vnd", "total_amount", "tax_amount", "image_path", "raw_text", "is_submitted", "_additional { creationTimeUnix }"])
    
    # Ráp điều kiện lọc (nếu có)
    if len(where_operands) == 1:
        query = query.with_where(where_operands[0])
    elif len(where_operands) > 1:
        query = query.with_where({"operator": "And", "operands": where_operands})
        
    try:
        # NOTE: Using a redundant condition here because the previous code did it, but it works.
        result = query.with_limit(limit).do()
        invoices = result.get("data", {}).get("Get", {}).get("Invoice", [])
        
        # Inject 'id' for frontend compatibility & auto-resolve image_path
        for inv in invoices:
            if "invoice_id" in inv:
                inv["id"] = inv["invoice_id"]
            _resolve_image_path(inv)
                
        return invoices
    except Exception as e:
        print(f"[!] Lỗi khi lọc danh sách hóa đơn: {e}")
        return []

def delete_invoice_completely(invoice_id: str, user_id: int = 0, delete_file: bool = True):
    """Đợt 8: Xóa triệt để Chunk Cha (Invoice), Chunk Con (InvoiceItem) và file ảnh vật lý"""
    success = False
    
    # 1. Tìm UUID và image_path của Chunk Cha
    inv_result = client.query.get("Invoice", ["image_path", "_additional { id }"]).with_where(
        {"operator": "And", "operands": [
            {"path": ["invoice_id"], "operator": "Equal", "valueString": invoice_id},
            {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
        ]}
    ).do()
    
    data = inv_result.get("data")
    if not data:
        return False
        
    inv_items = data.get("Get", {}).get("Invoice", [])
    
    # 2. Xóa Chunk Cha và xóa file ảnh vật lý nếu có
    for item in inv_items:
        uid = item["_additional"]["id"]
        client.data_object.delete(uid, class_name="Invoice")
        success = True
        if delete_file:
            img_rel = item.get("image_path")
            if img_rel:
                img_abs = os.path.join(BASE_DIR, img_rel)
                if os.path.exists(img_abs):
                    try:
                        os.remove(img_abs)
                    except Exception:
                        pass
        
    # 3. Tìm UUID của các Chunk Con liên kết
    item_result = client.query.get("InvoiceItem", ["_additional { id }"]).with_where(
        {"path": ["invoice_id_ref"], "operator": "Equal", "valueString": invoice_id}
    ).do()
    
    item_data = item_result.get("data")
    if item_data:
        item_uuids = [item["_additional"]["id"] for item in item_data.get("Get", {}).get("InvoiceItem", [])]
        
        # 4. Xóa Chunk Con
        for uid in item_uuids:
            client.data_object.delete(uid, class_name="InvoiceItem")
            
    return success
from datetime import datetime, timezone

def soft_delete_invoice(invoice_id: str, user_id: int = 0, delete_reason: str = ""):
    inv_result = client.query.get("Invoice", ["_additional { id }"]).with_where(
        {"operator": "And", "operands": [
            {"path": ["invoice_id"], "operator": "Equal", "valueString": invoice_id},
            {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
        ]}
    ).do()
    
    data = inv_result.get("data")
    if not data:
        return False
        
    inv_uuids = [item["_additional"]["id"] for item in data.get("Get", {}).get("Invoice", [])]
    now_iso = datetime.now(timezone.utc).isoformat()
    
    for uid in inv_uuids:
        client.data_object.update(uuid=uid, class_name="Invoice", data_object={
                "is_deleted": True,
                "deleted_at": now_iso,
                "delete_reason": delete_reason or "Không rõ lý do"
            }
        )
    return True

def restore_invoice(invoice_id: str, user_id: int = 0):
    inv_result = client.query.get("Invoice", ["_additional { id }"]).with_where(
        {"operator": "And", "operands": [
            {"path": ["invoice_id"], "operator": "Equal", "valueString": invoice_id},
            {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
        ]}
    ).do()
    
    data = inv_result.get("data")
    if not data:
        return False
        
    inv_uuids = [item["_additional"]["id"] for item in data.get("Get", {}).get("Invoice", [])]
    for uid in inv_uuids:
        client.data_object.update(uuid=uid, class_name="Invoice", data_object={
                "is_deleted": False,
                "delete_reason": ""
            }
        )
    return True

def get_trash_invoices(user_id: int = 0):
    where_operands = [
        {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id},
        {"path": ["is_deleted"], "operator": "Equal", "valueBoolean": True}
    ]
    query = client.query.get("Invoice", ["invoice_id", "store_name", "date", "invoice_type", "currency", "exchange_rate", "total_amount_vnd", "total_amount", "deleted_at", "delete_reason", "image_path", "_additional { id }"])
    query = query.with_where({"operator": "And", "operands": where_operands})
    
    try:
        result = query.with_limit(100).do()
        invoices = result.get("data", {}).get("Get", {}).get("Invoice", [])
        
        valid_invoices = []
        now = datetime.now(timezone.utc)
        
        for inv in invoices:
            if "invoice_id" in inv:
                inv["id"] = inv["invoice_id"]
            enrich_invoice_currency_fields(inv)
                
            # Check 30 days
            del_at = inv.get("deleted_at")
            should_hard_delete = False
            if del_at:
                try:
                    # Parse ISO format, handles Z at the end
                    del_date = datetime.fromisoformat(del_at.replace('Z', '+00:00'))
                    days_passed = (now - del_date).days
                    if days_passed >= 30:
                        should_hard_delete = True
                except:
                    pass
            
            if should_hard_delete:
                delete_invoice_completely(inv["invoice_id"], user_id)
            else:
                valid_invoices.append(inv)
                
        return valid_invoices
    except Exception as e:
        print(f"[!] Lỗi khi lấy danh sách thùng rác: {e}")
        return []



def delete_all_invoices_for_user(user_id: int) -> int:
    """
    Cascade Delete: Xóa toàn bộ hóa đơn và item liên kết của một user trong Weaviate.
    Được gọi tự động khi tài khoản user bị xóa.
    """
    deleted_count = 0
    try:
        # 1. Tìm tất cả hóa đơn thuộc user_id
        inv_result = client.query.get("Invoice", ["invoice_id", "_additional { id }"]).with_where(
            {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
        ).with_limit(10000).do()
        
        invoices = inv_result.get("data", {}).get("Get", {}).get("Invoice", [])
        print(f"[*] Đang thực hiện Cascade Delete: Tìm thấy {len(invoices)} hóa đơn của user_id={user_id}")
        
        for inv in invoices:
            uid = inv["_additional"]["id"]
            inv_id = inv.get("invoice_id")
            
            # Xóa các InvoiceItem con tương ứng
            if inv_id:
                try:
                    item_result = client.query.get("InvoiceItem", ["_additional { id }"]).with_where(
                        {"path": ["invoice_id_ref"], "operator": "Equal", "valueString": inv_id}
                    ).with_limit(1000).do()
                    for itm in item_result.get("data", {}).get("Get", {}).get("InvoiceItem", []):
                        client.data_object.delete(itm["_additional"]["id"], class_name="InvoiceItem")
                except Exception as e:
                    print(f"[!] Lỗi xóa InvoiceItem theo invoice_id_ref={inv_id}: {e}")
                    
            # Xóa Invoice cha
            client.data_object.delete(uid, class_name="Invoice")
            deleted_count += 1
            
        # 2. Xóa các InvoiceItem mồ côi nếu có user_id tương ứng
        try:
            item_by_uid = client.query.get("InvoiceItem", ["_additional { id }"]).with_where(
                {"path": ["user_id"], "operator": "Equal", "valueNumber": user_id}
            ).with_limit(10000).do()
            for itm in item_by_uid.get("data", {}).get("Get", {}).get("InvoiceItem", []):
                client.data_object.delete(itm["_additional"]["id"], class_name="InvoiceItem")
        except Exception:
            pass
            
        print(f"[✓] Cascade Delete hoàn tất: Đã xóa {deleted_count} hóa đơn của user_id={user_id}")
    except Exception as e:
        print(f"[!] Lỗi khi xóa toàn bộ hóa đơn của user {user_id}: {e}")
        
    return deleted_count

def empty_trash_invoices(user_id: int = 0) -> int:
    """Xóa vĩnh viễn toàn bộ hóa đơn trong thùng rác của user"""
    trash = get_trash_invoices(user_id=user_id)
    count = 0
    for inv in trash:
        inv_id = inv.get("invoice_id")
        if inv_id:
            delete_invoice_completely(inv_id, user_id=user_id)
            count += 1
    return count

def batch_delete_invoices_completely(invoice_ids: list, user_id: int = 0) -> int:
    """Xóa vĩnh viễn danh sách hóa đơn được chọn"""
    count = 0
    for inv_id in invoice_ids:
        if inv_id:
            delete_invoice_completely(inv_id, user_id=user_id)
            count += 1
    return count

def batch_restore_invoices(invoice_ids: list, user_id: int = 0) -> int:
    """Khôi phục danh sách hóa đơn được chọn"""
    count = 0
    for inv_id in invoice_ids:
        if inv_id:
            if restore_invoice(inv_id, user_id=user_id):
                count += 1
    return count


def _ensure_weaviate_ready():
    """Kiểm tra kết nối tới Weaviate trước khi export/import dữ liệu sao lưu."""
    try:
        ready = client.is_ready()
    except Exception as e:
        raise RuntimeError(
            "Không thể kết nối tới Weaviate Vector DB. Vui lòng kiểm tra container Weaviate đang chạy."
        ) from e
    if not ready:
        raise RuntimeError(
            "Không thể kết nối tới Weaviate Vector DB. Vui lòng kiểm tra container Weaviate đang chạy."
        )


def _fetch_all_weaviate_objects(class_name: str, properties: list, page_size: int = 500) -> list:
    """Phân trang bằng cursor (_additional.id) để lấy toàn bộ đối tượng thuộc một class."""
    if not client.schema.exists(class_name):
        return []
    all_rows = []
    last_uuid = None
    while True:
        query = client.query.get(class_name, properties).with_limit(page_size)
        if last_uuid:
            query = query.with_after(last_uuid)
        res = query.do()
        if res and res.get("errors"):
            raise RuntimeError(f"Lỗi truy vấn Weaviate ({class_name}): {res['errors']}")
        batch = (res or {}).get("data", {}).get("Get", {}).get(class_name) or []
        if not batch:
            break
        all_rows.extend(batch)
        last_uuid = (batch[-1].get("_additional") or {}).get("id")
        if len(batch) < page_size or not last_uuid:
            break
    return all_rows


def _normalize_exported_item(item: dict) -> dict:
    """Chuẩn hóa dữ liệu InvoiceItem khi xuất snapshot."""
    item_uuid = (item.get("_additional") or {}).get("id")
    return {
        "_uuid": item_uuid,
        "item_name": str(item.get("item_name") or ""),
        "unit": str(item.get("unit") or ""),
        "quantity": float(item.get("quantity") if item.get("quantity") is not None else 1),
        "unit_price": float(item.get("unit_price") or 0.0),
        "total_price": float(item.get("total_price") or 0.0),
        "invoice_id_ref": str(item.get("invoice_id_ref") or ""),
        "user_id": int(float(item.get("user_id") or 0)),
    }


def export_all_weaviate_data() -> dict:
    """Xuất toàn bộ Invoice, InvoiceItem và liên kết hasItems từ Weaviate ra dict snapshot."""
    _ensure_weaviate_ready()
    setup_database()

    invoice_fields = [
        "invoice_id",
        "store_name",
        "store_address",
        "date",
        "invoice_type",
        "currency",
        "exchange_rate",
        "total_amount_vnd",
        "total_amount",
        "tax_amount",
        "user_id",
        "is_deleted",
        "is_submitted",
        "deleted_at",
        "delete_reason",
        "image_path",
        "raw_text",
        "_additional { id creationTimeUnix }",
        "hasItems { ... on InvoiceItem { _additional { id } item_name unit quantity unit_price total_price invoice_id_ref user_id } }",
    ]
    raw_invoices = _fetch_all_weaviate_objects("Invoice", invoice_fields)

    exported_invoices = []
    seen_item_uuids = set()
    linked_item_count = 0

    for inv in raw_invoices:
        inv_add = inv.get("_additional") or {}
        inv_items_raw = inv.get("hasItems") or []
        norm_items = []
        for it in inv_items_raw:
            if not isinstance(it, dict):
                continue
            norm_it = _normalize_exported_item(it)
            if norm_it.get("_uuid"):
                seen_item_uuids.add(norm_it["_uuid"])
            norm_items.append(norm_it)
            linked_item_count += 1

        exported_invoices.append({
            "_uuid": inv_add.get("id"),
            "_creation_time_unix": int(inv_add.get("creationTimeUnix") or 0),
            "invoice_id": str(inv.get("invoice_id") or ""),
            "store_name": str(inv.get("store_name") or ""),
            "store_address": str(inv.get("store_address") or ""),
            "date": str(inv.get("date") or ""),
            "invoice_type": str(inv.get("invoice_type") or "Other"),
            "currency": str(inv.get("currency") or "VND"),
            "exchange_rate": float(inv.get("exchange_rate") or 1.0),
            "total_amount_vnd": float(inv.get("total_amount_vnd") or 0.0),
            "total_amount": float(inv.get("total_amount") or 0.0),
            "tax_amount": float(inv.get("tax_amount") or 0.0),
            "user_id": int(float(inv.get("user_id") or 0)),
            "is_deleted": bool(inv.get("is_deleted", False)),
            "is_submitted": bool(inv.get("is_submitted", False)),
            "deleted_at": inv.get("deleted_at") or "",
            "delete_reason": str(inv.get("delete_reason") or ""),
            "image_path": str(inv.get("image_path") or ""),
            "raw_text": str(inv.get("raw_text") or ""),
            "items": norm_items,
        })

    exported_invoices.sort(key=lambda x: int(x.get("_creation_time_unix") or 0))

    item_fields = [
        "_additional { id }",
        "item_name",
        "unit",
        "quantity",
        "unit_price",
        "total_price",
        "invoice_id_ref",
        "user_id",
    ]
    raw_items = _fetch_all_weaviate_objects("InvoiceItem", item_fields)
    orphan_items = []
    for it in raw_items:
        it_uuid = (it.get("_additional") or {}).get("id")
        if it_uuid and it_uuid in seen_item_uuids:
            continue
        orphan_items.append(_normalize_exported_item(it))

    return {
        "version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "invoice_count": len(exported_invoices),
        "item_count": linked_item_count + len(orphan_items),
        "invoices": exported_invoices,
        "orphan_items": orphan_items,
    }


def import_all_weaviate_data(snapshot: dict) -> dict:
    """Làm sạch class Invoice/InvoiceItem và khôi phục dữ liệu hóa đơn từ snapshot JSON."""
    _ensure_weaviate_ready()
    if not isinstance(snapshot, dict):
        raise ValueError("Dữ liệu weaviate_invoices.json không hợp lệ.")

    if client.schema.exists("Invoice"):
        client.schema.delete_class("Invoice")
    if client.schema.exists("InvoiceItem"):
        client.schema.delete_class("InvoiceItem")
    setup_database()

    inv_count = 0
    item_count = 0

    ordered_invoices = sorted(
        snapshot.get("invoices", []),
        key=lambda x: int(x.get("_creation_time_unix") or 0),
    )

    for inv in ordered_invoices:
        inv_obj = {
            "invoice_id": str(inv.get("invoice_id") or ""),
            "store_name": str(inv.get("store_name") or ""),
            "store_address": str(inv.get("store_address") or ""),
            "date": str(inv.get("date") or ""),
            "invoice_type": str(inv.get("invoice_type") or "Other"),
            "currency": str(inv.get("currency") or "VND"),
            "exchange_rate": float(inv.get("exchange_rate") or 1.0),
            "total_amount_vnd": float(inv.get("total_amount_vnd") or 0.0),
            "total_amount": float(inv.get("total_amount") or 0.0),
            "tax_amount": float(inv.get("tax_amount") or 0.0),
            "raw_text": str(inv.get("raw_text") or ""),
            "image_path": str(inv.get("image_path") or ""),
            "user_id": int(float(inv.get("user_id") or 0)),
            "is_deleted": bool(inv.get("is_deleted", False)),
            "is_submitted": bool(inv.get("is_submitted", False)),
            "delete_reason": str(inv.get("delete_reason") or ""),
        }
        del_at = inv.get("deleted_at")
        if isinstance(del_at, str) and del_at.strip():
            inv_obj["deleted_at"] = del_at.strip()

        inv_uuid = inv.get("_uuid") or None
        created_inv_uuid = client.data_object.create(
            data_object=inv_obj,
            class_name="Invoice",
            uuid=inv_uuid,
        )
        inv_count += 1

        for item in inv.get("items", []):
            item_obj = {
                "item_name": str(item.get("item_name") or ""),
                "unit": str(item.get("unit") or ""),
                "quantity": float(item.get("quantity") if item.get("quantity") is not None else 1),
                "unit_price": float(item.get("unit_price") or 0.0),
                "total_price": float(item.get("total_price") or 0.0),
                "invoice_id_ref": str(item.get("invoice_id_ref") or inv_obj["invoice_id"]),
                "user_id": int(float(item.get("user_id") if item.get("user_id") is not None else inv_obj["user_id"])),
            }
            item_uuid = item.get("_uuid") or None
            created_item_uuid = client.data_object.create(
                data_object=item_obj,
                class_name="InvoiceItem",
                uuid=item_uuid,
            )
            client.data_object.reference.add(
                from_class_name="Invoice",
                from_uuid=created_inv_uuid,
                from_property_name="hasItems",
                to_class_name="InvoiceItem",
                to_uuid=created_item_uuid,
            )
            item_count += 1

        time.sleep(0.003)

    for orphan in snapshot.get("orphan_items", []):
        orphan_obj = {
            "item_name": str(orphan.get("item_name") or ""),
            "unit": str(orphan.get("unit") or ""),
            "quantity": float(orphan.get("quantity") if orphan.get("quantity") is not None else 1),
            "unit_price": float(orphan.get("unit_price") or 0.0),
            "total_price": float(orphan.get("total_price") or 0.0),
            "invoice_id_ref": str(orphan.get("invoice_id_ref") or ""),
            "user_id": int(float(orphan.get("user_id") or 0)),
        }
        client.data_object.create(
            data_object=orphan_obj,
            class_name="InvoiceItem",
            uuid=orphan.get("_uuid") or None,
        )
        item_count += 1

    return {"restored_invoices": inv_count, "restored_items": item_count}
