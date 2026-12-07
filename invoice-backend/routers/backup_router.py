from fastapi import APIRouter, Depends, HTTPException
from auth import get_current_admin
from database import (
    BASE_DIR,
    export_all_weaviate_data,
    import_all_weaviate_data,
    reload_chat_history,
)
import os
import glob
import json
import zipfile
import shutil
from datetime import datetime

router = APIRouter()
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
WEAVIATE_BACKUP_FILE = "weaviate_invoices.json"


def ensure_backup_dir():
    if not os.path.exists(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)


@router.get("/api/admin/backups", tags=["Admin"], summary="Lấy danh sách các bản sao lưu")
@router.get("/admin/backups", tags=["Admin"], summary="Lấy danh sách các bản sao lưu (alias)")
async def get_backups(admin: dict = Depends(get_current_admin)):
    ensure_backup_dir()
    backups = []

    # List all .zip files in BACKUP_DIR
    files = glob.glob(os.path.join(BACKUP_DIR, "*.zip"))
    files.sort(key=os.path.getctime, reverse=True)

    for f in files:
        size = os.path.getsize(f)
        size_mb = round(size / (1024 * 1024), 2)
        if size_mb == 0:
            size_str = f"{round(size / 1024, 2)} KB"
        else:
            size_str = f"{size_mb} MB"

        c_time = os.path.getctime(f)
        dt = datetime.fromtimestamp(c_time).strftime('%d/%m/%Y %H:%M')

        backups.append({
            "name": os.path.basename(f),
            "size": size_str,
            "created_at": dt,
            "type": "Sao lưu"
        })

    return {"status": 200, "data": backups}


@router.post("/api/admin/backups", tags=["Admin"], summary="Tạo bản sao lưu mới")
@router.post("/admin/backups", tags=["Admin"], summary="Tạo bản sao lưu mới (alias)")
async def create_backup(admin: dict = Depends(get_current_admin)):
    ensure_backup_dir()

    try:
        weaviate_snapshot = export_all_weaviate_data()
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_filename = f"backup_{timestamp}.zip"
    backup_path = os.path.join(BACKUP_DIR, backup_filename)

    files_to_backup = ["users.db", "chat_history.json"]
    uploads_dir = os.path.join(BASE_DIR, "uploads")

    try:
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for rel_file in files_to_backup:
                abs_file = os.path.join(BASE_DIR, rel_file)
                if os.path.exists(abs_file):
                    zipf.write(abs_file, arcname=rel_file)
            if os.path.exists(uploads_dir):
                for root, _, upload_files in os.walk(uploads_dir):
                    for ufile in upload_files:
                        upath = os.path.join(root, ufile)
                        arcname = os.path.relpath(upath, BASE_DIR).replace("\\", "/")
                        zipf.write(upath, arcname=arcname)
            zipf.writestr(
                WEAVIATE_BACKUP_FILE,
                json.dumps(weaviate_snapshot, ensure_ascii=False, indent=2),
            )
        return {
            "status": 200,
            "message": (
                f"Sao lưu thành công ({weaviate_snapshot['invoice_count']} hóa đơn, "
                f"{weaviate_snapshot['item_count']} mặt hàng, tài khoản & lịch sử chat)!"
            ),
        }
    except Exception as e:
        if os.path.exists(backup_path):
            os.remove(backup_path)
        raise HTTPException(status_code=500, detail=f"Lỗi khi sao lưu: {str(e)}")


@router.post("/api/admin/backups/restore", tags=["Admin"], summary="Khôi phục dữ liệu từ bản sao lưu")
@router.post("/admin/backups/restore", tags=["Admin"], summary="Khôi phục dữ liệu từ bản sao lưu (alias)")
async def restore_backup(filename: str, admin: dict = Depends(get_current_admin)):
    if not filename or os.path.basename(filename) != filename or not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Tên tệp sao lưu không hợp lệ.")

    ensure_backup_dir()
    backup_path = os.path.join(BACKUP_DIR, filename)

    if not os.path.exists(backup_path):
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp sao lưu này.")

    temp_dir = os.path.join(BASE_DIR, "temp_restore")
    try:
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir)
        os.makedirs(temp_dir)

        with zipfile.ZipFile(backup_path, 'r') as zipf:
            zipf.extractall(temp_dir)

        weaviate_json_path = os.path.join(temp_dir, WEAVIATE_BACKUP_FILE)
        weaviate_stats = None
        if os.path.exists(weaviate_json_path):
            with open(weaviate_json_path, 'r', encoding='utf-8') as wf:
                snapshot = json.load(wf)
            weaviate_stats = import_all_weaviate_data(snapshot)

        # Chỉ khôi phục các tệp/thư mục dữ liệu nội bộ hợp lệ (không chép weaviate_invoices.json ra gốc)
        allowed_entries = {"users.db", "chat_history.json", "uploads"}
        for item in os.listdir(temp_dir):
            if item not in allowed_entries:
                continue
            src = os.path.join(temp_dir, item)
            dst = os.path.join(BASE_DIR, item)
            if os.path.isdir(src):
                if os.path.exists(dst):
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.copy2(src, dst)

        reload_chat_history()

        if weaviate_stats is not None:
            msg = (
                f"Khôi phục thành công ({weaviate_stats['restored_invoices']} hóa đơn, "
                f"{weaviate_stats['restored_items']} mặt hàng, tài khoản & lịch sử chat)!"
            )
        else:
            msg = "Khôi phục thành công tài khoản, ảnh gốc & lịch sử chat (bản sao lưu cũ chưa có dữ liệu Weaviate)!"

        return {"status": 200, "message": msg}
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi khi khôi phục: {str(e)}")
    finally:
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
