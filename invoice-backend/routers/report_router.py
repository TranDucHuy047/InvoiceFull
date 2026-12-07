from fastapi import APIRouter, Depends, HTTPException
import sqlite3
from pydantic import BaseModel
from auth import DB_NAME, get_current_user, get_current_admin
from schemas import ReportCreate

router = APIRouter()

class ReportStatusUpdate(BaseModel):
    status: str  # 'new', 'processing', 'resolved'

def init_report_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            description TEXT NOT NULL,
            invoice_id TEXT,
            status TEXT DEFAULT 'new',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    try:
        cursor.execute("ALTER TABLE reports ADD COLUMN invoice_id TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE reports ADD COLUMN status TEXT DEFAULT 'new'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE reports ADD COLUMN target_type TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE reports ADD COLUMN target_label TEXT")
    except Exception:
        pass
    conn.commit()
    conn.close()
    print("[*] SQLite database initialized for Reports.")

init_report_db()


def _resolve_report_target(invoice_id, target_type, target_label, inv_cache: dict):
    """Phân giải đối tượng báo cáo (Hóa đơn / Cuộc trò chuyện / Tài khoản / Hệ thống) kèm nhãn dễ đọc."""
    raw_id = str(invoice_id or "").strip()
    t_type = str(target_type or "").strip().lower()
    t_label = str(target_label or "").strip()

    if raw_id == "ACCOUNT" or t_type == "account":
        return "account", (t_label or "Tài khoản cá nhân")

    if t_type == "chat" or raw_id.startswith("CHAT:"):
        if t_label:
            return "chat", t_label
        sess_id = raw_id[5:] if raw_id.startswith("CHAT:") else raw_id
        if sess_id in ("", "GLOBAL", "all", "ALL"):
            return "chat", "Hỏi đáp Tổng quát (Tất cả chứng từ)"
        if sess_id not in inv_cache:
            try:
                from database import get_invoice_by_id
                inv_cache[sess_id] = get_invoice_by_id(sess_id, user_id=0)
            except Exception:
                inv_cache[sess_id] = None
        inv = inv_cache.get(sess_id)
        if inv and inv.get("store_name"):
            return "chat", f"Hội thoại: {inv.get('store_name')}"
        return "chat", f"Hội thoại: {sess_id}"

    if t_type == "invoice" or raw_id.startswith("INV_"):
        if t_label:
            return "invoice", t_label
        if raw_id and raw_id not in ("Hệ thống", "N/A"):
            if raw_id not in inv_cache:
                try:
                    from database import get_invoice_by_id
                    inv_cache[raw_id] = get_invoice_by_id(raw_id, user_id=0)
                except Exception:
                    inv_cache[raw_id] = None
            inv = inv_cache.get(raw_id)
            if inv and inv.get("store_name"):
                date_str = str(inv.get("date") or "").strip()
                label = f"{inv.get('store_name')} ({date_str})" if date_str else str(inv.get('store_name'))
                return "invoice", label
        return "invoice", (raw_id or "Hóa đơn")

    return "system", (t_label or "Hệ thống chung")


@router.post("/api/reports", tags=["Reports"], summary="Gửi báo cáo lỗi")
@router.post("/reports", tags=["Reports"], summary="Gửi báo cáo lỗi (alias)")
async def create_report(report: ReportCreate, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    inv_id = getattr(report, "invoice_id", None)
    inv_id_str = str(inv_id).strip() if inv_id is not None else ""
    if inv_id_str in ("", "N/A"):
        inv_id_str = ""

    t_type = str(getattr(report, "target_type", None) or "").strip().lower()
    t_label = str(getattr(report, "target_label", None) or "").strip()

    if not t_type:
        if inv_id_str == "ACCOUNT":
            t_type = "account"
        elif inv_id_str.startswith("CHAT:"):
            t_type = "chat"
        elif inv_id_str:
            t_type = "invoice"
        else:
            t_type = "system"

    if t_type == "chat":
        if not inv_id_str:
            inv_id_str = "CHAT:GLOBAL"
        elif not inv_id_str.startswith("CHAT:"):
            inv_id_str = f"CHAT:{inv_id_str}"

    db_inv_id = inv_id_str if inv_id_str else None
    cursor.execute(
        "INSERT INTO reports (user_id, description, invoice_id, status, target_type, target_label) VALUES (?, ?, ?, 'new', ?, ?)",
        (current_user["id"], report.description, db_inv_id, t_type, t_label or None),
    )
    conn.commit()
    conn.close()
    return {"status": 200, "message": "Báo cáo của bạn đã được gửi thành công!"}

@router.get("/api/reports", tags=["Reports"], summary="Lấy danh sách báo cáo lỗi của người dùng hiện tại")
@router.get("/reports", tags=["Reports"], summary="Lấy danh sách báo cáo lỗi của người dùng (alias)")
async def get_my_reports(current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        '''
        SELECT id, description, invoice_id, status, created_at, target_type, target_label
        FROM reports
        WHERE user_id = ?
        ORDER BY id DESC
        ''',
        (current_user["id"],)
    )
    rows = cursor.fetchall()
    conn.close()
    inv_cache = {}
    reports = []
    for r in rows:
        raw_inv = r[2] if (len(r) > 2 and r[2]) else "Hệ thống"
        res_type, res_label = _resolve_report_target(
            raw_inv,
            r[5] if len(r) > 5 else None,
            r[6] if len(r) > 6 else None,
            inv_cache,
        )
        reports.append({
            "id": r[0],
            "description": r[1],
            "invoice_id": raw_inv,
            "target_type": res_type,
            "target_label": res_label,
            "status": r[3] if (len(r) > 3 and r[3]) else "new",
            "created_at": r[4] if len(r) > 4 and r[4] else ""
        })
    return {"status": 200, "data": reports}

@router.get("/api/admin/reports", tags=["Admin"], summary="Lấy danh sách báo cáo lỗi")
@router.get("/admin/reports", tags=["Admin"], summary="Lấy danh sách báo cáo lỗi (alias)")
async def get_reports(admin: dict = Depends(get_current_admin)):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT r.id, r.description, r.created_at, u.username, u.email, u.full_name, r.invoice_id, r.status, r.target_type, r.target_label
        FROM reports r
        JOIN users u ON r.user_id = u.id
        ORDER BY r.id DESC
    ''')
    rows = cursor.fetchall()
    conn.close()
    inv_cache = {}
    reports = []
    for r in rows:
        raw_inv = r[6] if (len(r) > 6 and r[6]) else "Hệ thống"
        res_type, res_label = _resolve_report_target(
            raw_inv,
            r[8] if len(r) > 8 else None,
            r[9] if len(r) > 9 else None,
            inv_cache,
        )
        reports.append({
            "id": r[0],
            "description": r[1],
            "created_at": r[2],
            "username": r[3],
            "email": r[4],
            "full_name": r[5],
            "invoice_id": raw_inv,
            "target_type": res_type,
            "target_label": res_label,
            "status": r[7] if (len(r) > 7 and r[7]) else "new"
        })
    return {"status": 200, "data": reports}

@router.put("/api/admin/reports/{report_id}/status", tags=["Admin"], summary="Cập nhật trạng thái báo cáo lỗi")
@router.put("/admin/reports/{report_id}/status", tags=["Admin"], summary="Cập nhật trạng thái báo cáo lỗi (alias)")
async def update_report_status(report_id: int, payload: ReportStatusUpdate, admin: dict = Depends(get_current_admin)):
    if payload.status not in ["new", "processing", "resolved"]:
        raise HTTPException(status_code=400, detail="Trạng thái không hợp lệ. Chỉ chấp nhận: new, processing, resolved")
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE reports SET status = ? WHERE id = ?", (payload.status, report_id))
    conn.commit()
    conn.close()
    return {"status": 200, "message": "Cập nhật trạng thái thành công!"}
