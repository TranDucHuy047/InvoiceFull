from pydantic import BaseModel
from typing import List, Optional

class InvoiceItem(BaseModel):
    item_name: str
    unit: Optional[str] = ""
    quantity: float = 1
    unit_price: float
    total_price: float

class InvoiceData(BaseModel):
    invoice_id: str
    ocr_confidence: Optional[float] = 0.95
    store_name: Optional[str] = ""
    store_address: Optional[str] = ""
    date: Optional[str] = ""
    invoice_type: Optional[str] = "Other"
    currency: Optional[str] = "VND"
    exchange_rate: Optional[float] = 1.0
    total_amount_vnd: Optional[float] = 0.0
    subtotal: Optional[float] = 0.0
    total_amount: Optional[float] = 0.0
    tax_amount: Optional[float] = 0.0
    items: List[InvoiceItem] = []
    raw_text: Optional[str] = ""
    image_path: Optional[str] = None
    is_submitted: Optional[bool] = False
    delete_reason: Optional[str] = ""

class QA_Request(BaseModel):
    invoice_id: Optional[str] = None
    question: str

class Global_QA_Request(BaseModel):
    question: str

class QA_Data(BaseModel):
    answer: str

class QA_Response(BaseModel):
    status: int
    message: str
    data: Optional[QA_Data] = None

class BatchInvoiceResponse(BaseModel):
    status: int
    message: str
    data: List[InvoiceData]
    errors: List[str]

# --- OTP Schemas ---
class OtpRequest(BaseModel):
    """Nhận email hoặc số điện thoại để gửi mã OTP"""
    contact: str
    username: Optional[str] = None

class UserRegisterWithOtp(BaseModel):
    """Schema đăng ký tích hợp OTP – bắt buộc xác thực trước khi tạo tài khoản"""
    username: str
    full_name: str
    email: str
    password: str
    otp_code: Optional[str] = None

class ChangePassword(BaseModel):
    old_password: str
    new_password: str

class UserProfileUpdate(BaseModel):
    email: str
    full_name: Optional[str] = None

class ToggleLockRequest(BaseModel):
    user_id: int
    lock_status: bool

class ReportCreate(BaseModel):
    description: str
    invoice_id: Optional[str] = None
    target_type: Optional[str] = None   # 'invoice' | 'chat' | 'system' | 'account'
    target_label: Optional[str] = None
