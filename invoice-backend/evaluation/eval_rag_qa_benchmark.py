"""Real experimental Weaviate Hybrid Retrieval & Multimodal RAG QA evaluation -> Hình 4.30 & 4.31."""

import os
import sys

# Ensure clean PaddleOCR initialization on Windows when running real OCR ingestion
os.environ["FLAGS_enable_pir_api"] = "0"
os.environ["FLAGS_enable_pir_in_executor"] = "0"
os.environ["FLAGS_use_mkldnn"] = "0"
os.environ["FLAGS_enable_new_ir_in_executor"] = "0"
os.environ["FLAGS_use_onednn"] = "0"
os.environ["PADDLE_USE_PIR"] = "0"
os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"

import argparse
import csv
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from evaluation.metrics_utils import (
    compute_exact_match,
    compute_precision_recall_at_k,
    compute_token_f1,
)
from evaluation.plot_charts import (
    plot_hinh_4_30_retrieval_pk_rk,
    plot_hinh_4_31_qa_em_f1,
)

EVAL_CHUNK_CLASS = "EvalRagChunk"


def check_weaviate_ready(weaviate_url: str) -> bool:
    """Verify Weaviate is reachable before importing modules that connect at import time."""
    try:
        resp = httpx.get(f"{weaviate_url.rstrip('/')}/v1/.well-known/ready", timeout=5.0)
        return resp.status_code == 200
    except Exception:
        return False


def ensure_eval_chunk_schema(client) -> None:
    """Create isolated EvalRagChunk schema in Weaviate if absent."""
    if client.schema.exists(EVAL_CHUNK_CLASS):
        return
    schema = {
        "class": EVAL_CHUNK_CLASS,
        "description": "Evaluation document/invoice chunks for Hybrid Search Precision@K & Recall@K",
        "properties": [
            {"name": "doc_id", "dataType": ["text"]},
            {"name": "doc_title", "dataType": ["text"]},
            {"name": "invoice_id_ref", "dataType": ["text"]},
            {"name": "chunk_idx", "dataType": ["int"]},
            {"name": "content", "dataType": ["text"]},
            {"name": "user_id", "dataType": ["int"]},
        ],
    }
    client.schema.create_class(schema)
    print(f"[*] Đã tạo Weaviate schema '{EVAL_CHUNK_CLASS}'.")


def cleanup_eval_data(client, eval_user_id: int) -> None:
    """Delete all eval_user_id test records from EvalRagChunk, Invoice, and InvoiceItem."""
    from database import delete_all_invoices_for_user

    if client.schema.exists(EVAL_CHUNK_CLASS):
        res = (
            client.query.get(EVAL_CHUNK_CLASS, ["_additional { id }"])
            .with_where({"path": ["user_id"], "operator": "Equal", "valueInt": int(eval_user_id)})
            .with_limit(500)
            .do()
        )
        objs = (res or {}).get("data", {}).get("Get", {}).get(EVAL_CHUNK_CLASS, []) or []
        for obj in objs:
            client.data_object.delete(obj["_additional"]["id"], class_name=EVAL_CHUNK_CLASS)
        if objs:
            print(f"[*] Đã dọn dẹp {len(objs)} chunks đánh giá cũ trong '{EVAL_CHUNK_CLASS}'.")

    delete_all_invoices_for_user(int(eval_user_id))


def build_eval_chunks(inv_data, doc_id: str, doc_title: str, target_chunks: int = 5) -> List[dict]:
    """
    Build granular chunks purely from the real extracted InvoiceData + PaddleOCR raw_text:
    - Chunk 0: Structured summary (store/title, address/parties, date, type, total, tax, extracted items/fields)
    - Chunks 1..target_chunks-1: Sequential overlapping line slices of real PaddleOCR raw_text.
    """
    items_lines: List[str] = []
    for it in (inv_data.items or []):
        name = str(getattr(it, "item_name", "") or "").strip()
        if not name:
            continue
        qty = getattr(it, "quantity", 1)
        tot = float(getattr(it, "total_price", 0.0) or 0.0)
        unit_p = float(getattr(it, "unit_price", 0.0) or 0.0)
        if tot > 0 or unit_p > 0:
            items_lines.append(f"- {name} (SL: {qty}, Đơn giá: {unit_p:,.0f}, Thành tiền: {tot:,.0f})")
        else:
            items_lines.append(f"- {name}")

    summary_chunk = (
        f"Chứng từ: {doc_title}\n"
        f"Tiêu đề / Cửa hàng: {inv_data.store_name}\n"
        f"Địa chỉ / Đối tượng: {inv_data.store_address}\n"
        f"Ngày: {inv_data.date}\n"
        f"Phân loại: {inv_data.invoice_type}\n"
        f"Tổng tiền: {float(inv_data.total_amount or 0.0):,.2f}\n"
        f"Thuế GTGT: {float(inv_data.tax_amount or 0.0):,.2f}\n"
        f"Danh sách mặt hàng / trường thông tin:\n"
        + ("\n".join(items_lines) if items_lines else "(Không có)")
    ).strip()

    raw_lines = [ln.strip() for ln in str(inv_data.raw_text or "").splitlines() if ln.strip()]
    num_text_chunks = max(1, target_chunks - 1)
    chunks: List[dict] = [
        {
            "doc_id": doc_id,
            "doc_title": doc_title,
            "invoice_id_ref": inv_data.invoice_id,
            "chunk_idx": 0,
            "content": summary_chunk,
        }
    ]

    if not raw_lines:
        return chunks

    if len(raw_lines) <= num_text_chunks:
        for i, ln in enumerate(raw_lines, 1):
            chunks.append(
                {
                    "doc_id": doc_id,
                    "doc_title": doc_title,
                    "invoice_id_ref": inv_data.invoice_id,
                    "chunk_idx": i,
                    "content": f"{doc_title}\n{ln}",
                }
            )
        return chunks

    # Partition OCR lines into num_text_chunks sequential segments with 1-line overlap
    step = len(raw_lines) / float(num_text_chunks)
    for i in range(num_text_chunks):
        start = max(0, int(round(i * step)) - (1 if i > 0 else 0))
        end = min(len(raw_lines), int(round((i + 1) * step)))
        if end <= start:
            end = min(len(raw_lines), start + 1)
        slice_text = "\n".join(raw_lines[start:end]).strip()
        if slice_text:
            chunks.append(
                {
                    "doc_id": doc_id,
                    "doc_title": doc_title,
                    "invoice_id_ref": inv_data.invoice_id,
                    "chunk_idx": i + 1,
                    "content": f"{doc_title}\n{slice_text}",
                }
            )
    return chunks


def resolve_doc_path(dataset_dir: Path, doc_entry: dict) -> Path:
    p = Path(doc_entry["filename"])
    if p.is_file():
        return p
    return dataset_dir / doc_entry["filename"]


def _detect_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return "image/jpeg"


def _coerce_single_extracted_dict(llm_raw: str) -> dict:
    from routers.invoice_router import parse_llm_json_response

    parsed = parse_llm_json_response(llm_raw)
    if isinstance(parsed, dict) and parsed.get("sub_invoices") and not parsed.get("items"):
        return parsed
    return parsed


def ingest_documents(
    config: dict,
    dataset_dir: Path,
    eval_user_id: int,
    target_chunks: int,
    delay_sec: float,
) -> Tuple[Dict[str, str], Dict[str, int]]:
    """Run real OCR -> Gemini JSON extraction -> normalize -> save_invoice + EvalRagChunk ingestion."""
    from database import client, save_invoice, setup_database
    from invoice_normalizer import build_invoice_prompt, normalize_invoice_extracted_data
    from llm_service import call_llm_with_retry
    from ocr_engine import extract_text_from_image
    from schemas import InvoiceData

    setup_database()
    ensure_eval_chunk_schema(client)
    cleanup_eval_data(client, eval_user_id)

    doc_to_invoice_id: Dict[str, str] = {}
    chunks_per_doc: Dict[str, int] = {}

    for idx, doc in enumerate(config["documents"], 1):
        doc_id = doc["doc_id"]
        doc_title = doc.get("doc_title") or doc["chart_label"]
        img_path = resolve_doc_path(dataset_dir, doc)
        img_bytes = img_path.read_bytes()
        mime_type = _detect_mime(img_path)

        print(f"\n[Ingest {idx}/{len(config['documents'])}] {doc_id} -> {img_path.name}")
        raw_text = extract_text_from_image(img_bytes)

        llm_prompt = build_invoice_prompt(raw_text)
        llm_resp = call_llm_with_retry(
            llm_prompt,
            image_bytes=img_bytes,
            mime_type=mime_type,
            response_mime_type="application/json",
        )
        extracted_raw = _coerce_single_extracted_dict(llm_resp)
        inv_uuid = f"EVAL_{doc_id.replace('-', '')}"
        norm_dict = normalize_invoice_extracted_data(extracted_raw, raw_text)
        inv_type = norm_dict.get("invoice_type") or "Other"
        if inv_type == "Other" and doc.get("invoice_type"):
            inv_type = doc["invoice_type"]
        inv_data = InvoiceData(
            invoice_id=inv_uuid,
            store_name=str(norm_dict.get("store_name") or ""),
            store_address=str(norm_dict.get("store_address") or ""),
            date=str(norm_dict.get("date") or ""),
            invoice_type=inv_type,
            subtotal=float(norm_dict.get("subtotal", 0.0) or 0.0),
            total_amount=float(norm_dict.get("total_amount", 0.0) or 0.0),
            tax_amount=float(norm_dict.get("tax_amount", 0.0) or 0.0),
            items=norm_dict.get("items") or [],
            raw_text=str(norm_dict.get("raw_text_enriched") or raw_text or ""),
            image_path=str(img_path),
            is_submitted=True,
        )

        save_invoice(inv_data, user_id=eval_user_id, is_submitted=True)
        doc_to_invoice_id[doc_id] = inv_data.invoice_id

        doc_chunks = build_eval_chunks(inv_data, doc_id=doc_id, doc_title=doc_title, target_chunks=target_chunks)
        for ch in doc_chunks:
            chunk_obj = {
                "doc_id": ch["doc_id"],
                "doc_title": ch["doc_title"],
                "invoice_id_ref": ch["invoice_id_ref"],
                "chunk_idx": int(ch["chunk_idx"]),
                "content": ch["content"],
                "user_id": int(eval_user_id),
            }
            client.data_object.create(data_object=chunk_obj, class_name=EVAL_CHUNK_CLASS)

        chunks_per_doc[doc_id] = len(doc_chunks)
        print(
            f"[✓] {doc_id}: invoice_id={inv_data.invoice_id}, store='{inv_data.store_name}', "
            f"total={inv_data.total_amount}, chunks={len(doc_chunks)}"
        )
        if idx < len(config["documents"]) and delay_sec > 0:
            time.sleep(delay_sec)

    # Allow Weaviate inverted BM25 & HNSW indexes a brief moment to settle
    time.sleep(2.0)
    return doc_to_invoice_id, chunks_per_doc


def load_existing_eval_index(client, eval_user_id: int) -> Tuple[Dict[str, str], Dict[str, int]]:
    """Recover doc_to_invoice_id & chunks_per_doc from existing Weaviate EvalRagChunk objects."""
    if not client.schema.exists(EVAL_CHUNK_CLASS):
        raise RuntimeError(
            f"Collection '{EVAL_CHUNK_CLASS}' chưa tồn tại trong Weaviate. "
            f"Không thể dùng --skip-ingest khi chưa từng ingest dữ liệu đánh giá."
        )
    res = (
        client.query.get(EVAL_CHUNK_CLASS, ["doc_id", "invoice_id_ref", "chunk_idx"])
        .with_where({"path": ["user_id"], "operator": "Equal", "valueInt": int(eval_user_id)})
        .with_limit(500)
        .do()
    )
    rows = (res or {}).get("data", {}).get("Get", {}).get(EVAL_CHUNK_CLASS, []) or []
    if not rows:
        raise RuntimeError(
            f"Không tìm thấy dữ liệu trong '{EVAL_CHUNK_CLASS}' cho user_id={eval_user_id}. "
            f"Hãy bỏ cờ --skip-ingest ở lần chạy đầu tiên."
        )

    doc_to_invoice_id: Dict[str, str] = {}
    chunks_per_doc: Dict[str, int] = {}
    for row in rows:
        did = row.get("doc_id")
        ref = row.get("invoice_id_ref")
        if did:
            chunks_per_doc[did] = chunks_per_doc.get(did, 0) + 1
            if ref and did not in doc_to_invoice_id:
                doc_to_invoice_id[did] = ref
    return doc_to_invoice_id, chunks_per_doc


def query_eval_chunks_hybrid(client, query_text: str, eval_user_id: int, alpha: float = 0.5, limit: int = 5) -> List[dict]:
    """Execute real Weaviate Hybrid Vector Search on EvalRagChunk (BM25 + Dense Vector)."""
    from weaviate.gql.get import HybridFusion

    res = (
        client.query.get(EVAL_CHUNK_CLASS, ["doc_id", "doc_title", "invoice_id_ref", "chunk_idx", "content"])
        .with_hybrid(
            query=query_text,
            alpha=float(alpha),
            properties=["doc_title", "content"],
            fusion_type=HybridFusion.RELATIVE_SCORE,
        )
        .with_additional(["score"])
        .with_where({"path": ["user_id"], "operator": "Equal", "valueInt": int(eval_user_id)})
        .with_limit(int(limit))
        .do()
    )
    if res and res.get("errors"):
        raise RuntimeError(f"Weaviate Hybrid Search lỗi: {res['errors']}")
    return (res or {}).get("data", {}).get("Get", {}).get(EVAL_CHUNK_CLASS, []) or []


def run_retrieval_benchmark(
    config: dict,
    doc_to_invoice_id: Dict[str, str],
    chunks_per_doc: Dict[str, int],
    eval_user_id: int,
    alpha: float,
) -> dict:
    """Evaluate real Weaviate Hybrid Search P@K and R@K (K=1..5) across all questions."""
    from database import client, global_search_invoices

    ks = [1, 2, 3, 4, 5]
    per_question: List[dict] = []

    print(f"\n[*] Đang chạy đánh giá Weaviate Hybrid Search (alpha={alpha}) cho {len(config['questions'])} câu hỏi...")
    for q in config["questions"]:
        target_doc_id = q["doc_id"]
        target_inv_id = doc_to_invoice_id.get(target_doc_id, "")
        total_rel = chunks_per_doc.get(target_doc_id, 5)

        chunk_hits = query_eval_chunks_hybrid(client, q["question"], eval_user_id=eval_user_id, alpha=alpha, limit=5)
        retrieved_doc_ids = [c.get("doc_id", "") for c in chunk_hits]
        scores = [round(float((c.get("_additional") or {}).get("score", 0.0) or 0.0), 4) for c in chunk_hits]

        pr = compute_precision_recall_at_k(retrieved_doc_ids, target_doc_id, total_rel, ks=ks)

        # Also measure parent-document retrieval accuracy using production database.global_search_invoices
        parent_hits = global_search_invoices(
            q["question"],
            limit=len(config["documents"]),
            user_id=eval_user_id,
            alpha=alpha,
            min_score=0.0,
        )
        parent_ids = [p.get("invoice_id", "") for p in parent_hits]
        parent_rank = (parent_ids.index(target_inv_id) + 1) if target_inv_id in parent_ids else None

        per_question.append(
            {
                "question_id": q["question_id"],
                "doc_id": target_doc_id,
                "question": q["question"],
                "total_relevant_chunks": total_rel,
                "retrieved_doc_ids": retrieved_doc_ids,
                "retrieved_scores": scores,
                "precision_at_k": pr["precision_at_k"],
                "recall_at_k": pr["recall_at_k"],
                "parent_top1_hit": 1.0 if parent_rank == 1 else 0.0,
                "parent_mrr": round(1.0 / parent_rank, 4) if parent_rank else 0.0,
                "top_chunk_previews": [
                    {
                        "doc_id": c.get("doc_id"),
                        "chunk_idx": c.get("chunk_idx"),
                        "score": round(float((c.get("_additional") or {}).get("score", 0.0) or 0.0), 4),
                    }
                    for c in chunk_hits
                ],
            }
        )
        print(
            f"  {q['question_id']} ({target_doc_id}): "
            f"P@1={pr['precision_at_k']['1']:.2f}, P@5={pr['precision_at_k']['5']:.2f}, "
            f"R@5={pr['recall_at_k']['5']:.2f}, TopDocs={retrieved_doc_ids}"
        )

    avg_p = {
        str(k): round(sum(r["precision_at_k"][str(k)] for r in per_question) / max(1, len(per_question)), 4)
        for k in ks
    }
    avg_r = {
        str(k): round(sum(r["recall_at_k"][str(k)] for r in per_question) / max(1, len(per_question)), 4)
        for k in ks
    }

    doc_lookup = {d["doc_id"]: d for d in config["documents"]}
    per_document: Dict[str, dict] = {}
    for doc in config["documents"]:
        did = doc["doc_id"]
        sub = [r for r in per_question if r["doc_id"] == did]
        per_document[did] = {
            "doc_title": doc["doc_title"],
            "chart_label": doc.get("chart_label", did),
            "question_count": len(sub),
            "precision_at_k": {
                str(k): round(sum(r["precision_at_k"][str(k)] for r in sub) / max(1, len(sub)), 4)
                for k in ks
            },
            "recall_at_k": {
                str(k): round(sum(r["recall_at_k"][str(k)] for r in sub) / max(1, len(sub)), 4)
                for k in ks
            },
        }

    parent_hit1 = round(sum(r["parent_top1_hit"] for r in per_question) / max(1, len(per_question)), 4)
    parent_mrr = round(sum(r["parent_mrr"] for r in per_question) / max(1, len(per_question)), 4)

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "alpha": alpha,
        "fusion_type": "relativeScoreFusion",
        "ks": ks,
        "avg_precision_at_k": avg_p,
        "avg_recall_at_k": avg_r,
        "parent_invoice_top1_hit": parent_hit1,
        "parent_invoice_mrr": parent_mrr,
        "per_document": per_document,
        "per_question": per_question,
    }


def _extract_answer_for_full_chat(raw_answer: str) -> str:
    """If running full_chat mode, extract primary **bold** span if present for fair fallback inspection."""
    text = str(raw_answer or "").strip()
    bolds = re.findall(r"\*\*(.+?)\*\*", text)
    if len(bolds) == 1:
        return bolds[0].strip()
    return text


def run_qa_benchmark(
    config: dict,
    doc_to_invoice_id: Dict[str, str],
    dataset_dir: Path,
    eval_user_id: int,
    alpha: float,
    qa_runs: int,
    mode: str,
    delay_sec: float,
) -> dict:
    """Run real Multimodal Hybrid RAG Q&A via Weaviate Hybrid Search + Gemini."""
    from database import client, get_invoice_by_id, search_relevant_items
    from llm_service import call_llm_with_retry
    from routers.qa_router import build_invoice_analytics_context, clean_answer_text

    doc_map = {d["doc_id"]: d for d in config["documents"]}
    qa_results: List[dict] = []

    print(f"\n[*] Đang chạy đánh giá Hỏi Đáp Multimodal RAG (mode={mode}, runs={qa_runs})...")
    for q_idx, q in enumerate(config["questions"], 1):
        did = q["doc_id"]

        # Pure Weaviate Hybrid Retrieval: locate chunks + top retrieved parent doc dynamically (no oracle raw_text leak)
        chunk_hits = query_eval_chunks_hybrid(client, q["question"], eval_user_id=eval_user_id, alpha=alpha, limit=5)
        relevant_chunks_str = "\n".join(
            f"[Chunk {c.get('chunk_idx')} - {c.get('doc_title')} | score={(c.get('_additional') or {}).get('score', 0)}]\n{c.get('content')}"
            for c in chunk_hits
        )

        top_inv_id = str(chunk_hits[0].get("invoice_id_ref") or "") if chunk_hits else ""
        invoice = get_invoice_by_id(top_inv_id, user_id=eval_user_id) if top_inv_id else None

        items_hybrid = search_relevant_items(q["question"], top_inv_id, limit=25, user_id=eval_user_id, alpha=alpha) if top_inv_id else []
        all_items = (invoice.get("hasItems") if invoice else None) or items_hybrid
        inv_type = str((invoice or {}).get("invoice_type") or doc_map[did].get("invoice_type", "Other"))
        analytics_str = build_invoice_analytics_context(all_items or [], invoice_type=inv_type)

        # Attach source image of the top retrieved document for Multimodal RAG
        image_bytes = None
        mime_type = "image/jpeg"
        if invoice and invoice.get("image_path") and Path(invoice["image_path"]).is_file():
            img_path = Path(invoice["image_path"])
            image_bytes = img_path.read_bytes()
            mime_type = _detect_mime(img_path)

        if mode == "concise":
            prompt = f"""Bạn là trợ lý Document AI đang thực hiện bài kiểm thử trả lời câu hỏi trên chứng từ (SROIE / FUNSD).
Chỉ dựa vào các đoạn ngữ cảnh truy xuất được từ Weaviate Hybrid Search và hình ảnh chứng từ truy xuất hàng đầu đính kèm bên dưới:

--- NGỮ CẢNH HYBRID VECTOR SEARCH WEAVIATE (TOP-5 CHUNKS) ---
{relevant_chunks_str}

--- THỐNG KÊ MẶT HÀNG / TRƯỜNG DỮ LIỆU ---
{analytics_str}

YÊU CẦU BẮT BUỘC:
1. Chỉ xuất ra DUY NHẤT đáp án ngắn gọn, trực tiếp trả lời đúng trọng tâm câu hỏi (liệt kê đầy đủ các ý được hỏi bằng dấu phẩy hoặc dấu chấm phẩy, nếu là phép tính suy luận thì xuất kết quả cuối cùng).
2. KHÔNG viết câu mở đầu ("Dựa trên hóa đơn...", "Theo Điều 4..."), KHÔNG giải thích dài dòng, KHÔNG markdown (**).
3. Nếu ngữ cảnh truy xuất không có thông tin, chỉ trả lời: Không có thông tin.

CÂU HỎI: {q["question"]}
ĐÁP ÁN NGẮN GỌN:"""
        else:
            prompt = f"""Bạn là trợ lý Document AI thông minh. Dựa vào HÌNH ẢNH CHỨNG TỪ ĐÍNH KÈM và ngữ cảnh Hybrid Search Weaviate dưới đây, hãy trả lời chính xác bằng tiếng Việt (ngắn gọn, trực diện):

{relevant_chunks_str}

{analytics_str}

CÂU HỎI: {q["question"]}"""

        ground_truths = [q["ground_truth"]] + list(q.get("aliases", []))
        run_em: List[float] = []
        run_f1: List[float] = []
        run_lat: List[float] = []
        last_pred = ""

        for r_i in range(max(1, qa_runs)):
            t0 = time.perf_counter()
            raw_ans = call_llm_with_retry(prompt, image_bytes=image_bytes, mime_type=mime_type)
            lat = time.perf_counter() - t0
            pred_clean = clean_answer_text(raw_ans).strip()
            eval_span = pred_clean if mode == "concise" else _extract_answer_for_full_chat(pred_clean)
            em = compute_exact_match(eval_span, ground_truths)
            f1 = compute_token_f1(eval_span, ground_truths)
            run_em.append(em)
            run_f1.append(f1)
            run_lat.append(lat)
            last_pred = eval_span
            if delay_sec > 0 and (q_idx < len(config["questions"]) or r_i < qa_runs - 1):
                time.sleep(delay_sec)

        avg_em = round(sum(run_em) / len(run_em), 4)
        avg_f1 = round(sum(run_f1) / len(run_f1), 4)
        avg_lat = round(sum(run_lat) / len(run_lat), 3)

        qa_results.append(
            {
                "question_id": q["question_id"],
                "doc_id": did,
                "group_code": q.get("group_code", did),
                "difficulty": q.get("difficulty", "medium"),
                "retrieved_top1_doc": top_inv_id,
                "question": q["question"],
                "ground_truth": q["ground_truth"],
                "aliases": q.get("aliases", []),
                "prediction": last_pred,
                "exact_match": avg_em,
                "f1_score": avg_f1,
                "latency_sec": avg_lat,
            }
        )
        print(
            f"  [{q_idx:02d}/{len(config['questions']):02d}] {q['question_id']} ({q.get('difficulty', 'medium')}): "
            f"Pred='{last_pred}' vs GT='{q['ground_truth']}' | EM={avg_em:.2f}, F1={avg_f1:.2f} ({avg_lat:.2f}s)"
        )

    avg_em_all = round(sum(r["exact_match"] for r in qa_results) / max(1, len(qa_results)), 4)
    avg_f1_all = round(sum(r["f1_score"] for r in qa_results) / max(1, len(qa_results)), 4)
    avg_lat_all = round(sum(r["latency_sec"] for r in qa_results) / max(1, len(qa_results)), 3)

    by_difficulty = {}
    for diff in ("easy", "medium", "hard"):
        sub = [r for r in qa_results if r.get("difficulty") == diff]
        if sub:
            by_difficulty[diff] = {
                "count": len(sub),
                "avg_exact_match": round(sum(r["exact_match"] for r in sub) / len(sub), 4),
                "avg_f1_score": round(sum(r["f1_score"] for r in sub) / len(sub), 4),
                "avg_latency_sec": round(sum(r["latency_sec"] for r in sub) / len(sub), 3),
            }

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "qa_runs": qa_runs,
        "alpha": alpha,
        "summary": {
            "total_questions": len(qa_results),
            "avg_exact_match": avg_em_all,
            "avg_f1_score": avg_f1_all,
            "avg_latency_sec": avg_lat_all,
            "by_difficulty": by_difficulty,
        },
        "per_question": qa_results,
    }


def save_qa_csv(qa_payload: dict, csv_path: Path) -> None:
    fieldnames = [
        "question_id",
        "doc_id",
        "group_code",
        "difficulty",
        "retrieved_top1_doc",
        "question",
        "ground_truth",
        "prediction",
        "exact_match",
        "f1_score",
        "latency_sec",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in qa_payload["per_question"]:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Đánh giá thực nghiệm Hybrid Vector Search Weaviate (Hình 4.30) & Multimodal RAG Q&A (Hình 4.31)."
    )
    parser.add_argument(
        "--config",
        default=str(SCRIPT_DIR / "qa_ground_truth.json"),
        help="File JSON cấu hình 4 tài liệu & 16 câu hỏi chuẩn.",
    )
    parser.add_argument("--dataset-dir", default="", help="Ghi đè đường dẫn thư mục hoi_dap (nếu khác trong JSON).")
    parser.add_argument("--user-id", type=int, default=999999, help="User ID cô lập dùng cho đánh giá trong Weaviate.")
    parser.add_argument("--alpha", type=float, default=0.5, help="Trọng số Hybrid Search alpha (0=BM25, 1=Vector, mặc định 0.5).")
    parser.add_argument("--chunks-per-doc", type=int, default=5, help="Số chunk mỗi chứng từ trong EvalRagChunk (mặc định: 5).")
    parser.add_argument("--qa-runs", type=int, default=3, help="Số lần lặp mỗi câu hỏi Q&A (mặc định: 3).")
    parser.add_argument(
        "--mode",
        choices=("concise", "full_chat"),
        default="concise",
        help="concise = xuất giá trị chuẩn để chấm EM/F1 công bằng; full_chat = prompt hội thoại đầy đủ.",
    )
    parser.add_argument("--delay", type=float, default=1.5, help="Thời gian nghỉ (giây) giữa các lần gọi Gemini API.")
    parser.add_argument("--skip-ingest", action="store_true", help="Bỏ qua bước OCR/Ingest, dùng lại dữ liệu đã lưu trong Weaviate.")
    parser.add_argument("--cleanup", action="store_true", help="Xóa toàn bộ dữ liệu test (user_id=999999) khỏi Weaviate sau khi đánh giá.")
    parser.add_argument("--output-dir", default=str(SCRIPT_DIR / "outputs"), help="Thư mục lưu kết quả JSON/CSV/PNG.")
    parser.add_argument("--replot-from-dir", default="", help="Vẽ lại Hình 4.30 & 4.31 từ retrieval_metrics.json và rag_qa_metrics.json có sẵn.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.replot_from_dir:
        r_dir = Path(args.replot_from_dir)
        ret_json = r_dir / "retrieval_metrics.json"
        qa_json = r_dir / "rag_qa_metrics.json"
        if ret_json.is_file():
            with open(ret_json, "r", encoding="utf-8") as f:
                ret_payload = json.load(f)
            p430 = plot_hinh_4_30_retrieval_pk_rk(ret_payload, str(out_dir / "hinh_4_30_retrieval_pk_rk.png"))
            print(f"[✓] Đã vẽ lại Hình 4.30: {p430}")
        if qa_json.is_file():
            with open(qa_json, "r", encoding="utf-8") as f:
                qa_payload = json.load(f)
            p431 = plot_hinh_4_31_qa_em_f1(qa_payload["per_question"], str(out_dir / "hinh_4_31_qa_em_f1.png"))
            print(f"[✓] Đã vẽ lại Hình 4.31: {p431}")
        return 0

    with open(args.config, "r", encoding="utf-8") as f:
        config = json.load(f)

    dataset_dir = Path(args.dataset_dir) if args.dataset_dir else Path(config["dataset_dir"])
    missing_files = [str(resolve_doc_path(dataset_dir, d)) for d in config["documents"] if not resolve_doc_path(dataset_dir, d).is_file()]
    if missing_files:
        print("[!] Không tìm thấy các file ảnh trong bộ hoi_dap:")
        for mf in missing_files:
            print(f"    - {mf}")
        return 1

    weaviate_url = os.getenv("WEAVIATE_URL", "http://127.0.0.1:8080")
    if not check_weaviate_ready(weaviate_url):
        print(
            f"\n[!] Không thể kết nối tới Weaviate tại {weaviate_url}.\n"
            f"    Vui lòng khởi động Docker Desktop, sau đó chạy trong thư mục D:\\D\\Invoice\\invoice-backend:\n"
            f"    docker compose up -d weaviate t2v-transformers\n"
        )
        return 1

    from database import client

    try:
        if args.skip_ingest:
            doc_to_invoice_id, chunks_per_doc = load_existing_eval_index(client, args.user_id)
            print(f"[*] Sử dụng lại dữ liệu Weaviate đã có: {chunks_per_doc}")
        else:
            doc_to_invoice_id, chunks_per_doc = ingest_documents(
                config=config,
                dataset_dir=dataset_dir,
                eval_user_id=args.user_id,
                target_chunks=args.chunks_per_doc,
                delay_sec=args.delay,
            )

        retrieval_payload = run_retrieval_benchmark(
            config=config,
            doc_to_invoice_id=doc_to_invoice_id,
            chunks_per_doc=chunks_per_doc,
            eval_user_id=args.user_id,
            alpha=args.alpha,
        )
        ret_json_path = out_dir / "retrieval_metrics.json"
        with open(ret_json_path, "w", encoding="utf-8") as f:
            json.dump(retrieval_payload, f, ensure_ascii=False, indent=2)
        h430_path = plot_hinh_4_30_retrieval_pk_rk(
            retrieval_payload, str(out_dir / "hinh_4_30_retrieval_pk_rk.png")
        )

        qa_payload = run_qa_benchmark(
            config=config,
            doc_to_invoice_id=doc_to_invoice_id,
            dataset_dir=dataset_dir,
            eval_user_id=args.user_id,
            alpha=args.alpha,
            qa_runs=args.qa_runs,
            mode=args.mode,
            delay_sec=args.delay,
        )
        qa_json_path = out_dir / "rag_qa_metrics.json"
        qa_csv_path = out_dir / "qa_details.csv"
        with open(qa_json_path, "w", encoding="utf-8") as f:
            json.dump(qa_payload, f, ensure_ascii=False, indent=2)
        save_qa_csv(qa_payload, qa_csv_path)
        h431_path = plot_hinh_4_31_qa_em_f1(
            qa_payload["per_question"], str(out_dir / "hinh_4_31_qa_em_f1.png")
        )

        print("\n================ KẾT QUẢ HYBRID SEARCH & RAG Q&A ================")
        print(f"- Precision@1..5 : {retrieval_payload['avg_precision_at_k']}")
        print(f"- Recall@1..5    : {retrieval_payload['avg_recall_at_k']}")
        print(f"- Parent Top-1 Hit: {retrieval_payload['parent_invoice_top1_hit']} | MRR: {retrieval_payload['parent_invoice_mrr']}")
        s = qa_payload["summary"]
        print(f"- QA Exact Match : {s['avg_exact_match']:.4f} | Token F1: {s['avg_f1_score']:.4f} | Latency: {s['avg_latency_sec']:.2f}s")
        print(f"[*] Hình 4.30: {h430_path}")
        print(f"[*] Hình 4.31: {h431_path}")
        print(f"[*] Logs JSON/CSV: {ret_json_path}, {qa_json_path}, {qa_csv_path}")
        return 0
    finally:
        if args.cleanup:
            cleanup_eval_data(client, args.user_id)
            print(f"[*] Đã xóa sạch dữ liệu đánh giá test (user_id={args.user_id}).")


if __name__ == "__main__":
    raise SystemExit(main())
