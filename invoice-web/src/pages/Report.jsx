import { useState, useEffect, useMemo } from 'react';
import { useLocation } from 'react-router-dom';
import {
  createReport,
  getReports,
  getInvoices,
  getChatSessions,
  getChatHistory,
} from '../services/api';
import { formatInvoiceAmountWithVnd } from '../utils/currency';
import {
  Flag,
  Receipt,
  FileText,
  Send,
  HelpCircle,
  CheckCircle2,
  AlertTriangle,
  Clock,
  ShieldCheck,
  MessageSquare,
  ListChecks,
  Search,
  Globe,
  X,
  Check,
  Sparkles,
} from 'lucide-react';

const REASONS_BY_TYPE = {
  invoice: [
    'Sai thông tin cửa hàng / tiêu đề',
    'Sai ngày giờ chứng từ',
    'Sai tổng tiền hoặc đơn vị tiền tệ',
    'Thiếu hoặc sai sản phẩm / trường thông tin',
    'Lỗi nhận diện văn bản OCR',
    'Khác',
  ],
  chat: [
    'AI trả lời sai số liệu / tổng tiền',
    'AI không tìm thấy hóa đơn / sản phẩm có thật',
    'AI hiểu sai câu hỏi hoặc ngữ cảnh',
    'Phản hồi chậm hoặc lỗi kết nối AI',
    'Khác',
  ],
  system: [
    'Lỗi giao diện ứng dụng',
    'Lỗi đăng nhập / tài khoản',
    'Lỗi xuất file Excel / CSV',
    'Đề xuất cải tiến tính năng',
    'Khác',
  ],
};

const FAQ_ITEMS = [
  {
    q: 'Vì sao hóa đơn quét xong bị sai tên mặt hàng hoặc số tiền?',
    a: 'Hoá đơn nhiệt bị mờ, nhăn hoặc chụp thiếu sáng có thể khiến OCR đọc nhầm ký tự. Bạn có thể chỉnh sửa trực tiếp ở Bước 2 sau khi quét hoặc chọn đúng hóa đơn ở biểu mẫu bên cạnh để gửi báo cáo cho Admin.',
  },
  {
    q: 'Làm thế nào để báo lỗi một hóa đơn hoặc cuộc trò chuyện AI?',
    a: 'Bạn không cần nhớ mã kỹ thuật! Chỉ cần chọn thẻ "Hóa đơn / Tài liệu" hoặc "Cuộc trò chuyện AI" ở cột bên trái, tìm theo tên cửa hàng hoặc phiên trò chuyện rồi bấm chọn trực tiếp.',
  },
  {
    q: 'Thời gian phản hồi yêu cầu hỗ trợ là bao lâu?',
    a: 'Mọi báo cáo lỗi được chuyển trực tiếp tới Bảng điều khiển Quản trị viên (Admin Portal) và xử lý trong vòng 24 giờ làm việc.',
  },
];

const STATUS_META = {
  new: { label: 'Mới tiếp nhận', bg: '#FEE2E2', color: '#DC2626' },
  processing: { label: 'Đang xử lý', bg: '#FEF3C7', color: '#D97706' },
  resolved: { label: 'Đã xử lý', bg: '#D1FAE5', color: '#059669' },
};

export default function Report() {
  const location = useLocation();
  const navState = location.state || {};

  const initialTargetType =
    navState.targetType === 'chat'
      ? 'chat'
      : navState.invoiceId
      ? 'invoice'
      : 'invoice';

  const [targetType, setTargetType] = useState(initialTargetType); // 'invoice' | 'chat' | 'system'
  const [invoices, setInvoices] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [loadingTargets, setLoadingTargets] = useState(true);

  const [selectedInvoiceId, setSelectedInvoiceId] = useState(navState.invoiceId || '');
  const [selectedSessionId, setSelectedSessionId] = useState(navState.sessionId || '');
  const [chatPreviewMessages, setChatPreviewMessages] = useState([]);
  const [searchTerm, setSearchTerm] = useState('');

  const [reason, setReason] = useState(REASONS_BY_TYPE[initialTargetType][0]);
  const [details, setDetails] = useState('');
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState(null);
  const [reports, setReports] = useState([]);

  const fetchMyReports = async () => {
    try {
      const res = await getReports();
      setReports(res.data?.data || []);
    } catch (err) {
      // Ignore silent load error
    }
  };

  useEffect(() => {
    fetchMyReports();
    setLoadingTargets(true);
    Promise.allSettled([getInvoices({ limit: 200 }), getChatSessions()])
      .then(([invRes, sessRes]) => {
        if (invRes.status === 'fulfilled') {
          setInvoices(invRes.value.data?.data || invRes.value.data || []);
        }
        if (sessRes.status === 'fulfilled') {
          setSessions(sessRes.value.data?.data || sessRes.value.data?.sessions || []);
        }
      })
      .finally(() => setLoadingTargets(false));
  }, []);

  // Tải vài tin nhắn gần nhất khi chọn một cuộc trò chuyện AI
  useEffect(() => {
    if (targetType !== 'chat' || !selectedSessionId) {
      setChatPreviewMessages([]);
      return;
    }
    getChatHistory(selectedSessionId)
      .then((res) => {
        const list = res.data?.data || [];
        setChatPreviewMessages(Array.isArray(list) ? list.slice(-4) : []);
      })
      .catch(() => setChatPreviewMessages([]));
  }, [targetType, selectedSessionId]);

  const handleSwitchTargetType = (nextType) => {
    setTargetType(nextType);
    setSearchTerm('');
    setReason(REASONS_BY_TYPE[nextType][0]);
  };

  const selectedInvoiceObj = useMemo(
    () => invoices.find((inv) => inv.invoice_id === selectedInvoiceId) || null,
    [invoices, selectedInvoiceId]
  );

  const selectedSessionObj = useMemo(
    () =>
      sessions.find(
        (s) => (s.session_id || s.scope_key || 'GLOBAL') === selectedSessionId
      ) || null,
    [sessions, selectedSessionId]
  );

  const filteredInvoices = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return invoices;
    return invoices.filter((inv) => {
      const sName = (inv.store_name || '').toLowerCase();
      const sAddr = (inv.store_address || '').toLowerCase();
      const sDate = (inv.date || '').toLowerCase();
      const sId = (inv.invoice_id || '').toLowerCase();
      return sName.includes(q) || sAddr.includes(q) || sDate.includes(q) || sId.includes(q);
    });
  }, [invoices, searchTerm]);

  const filteredSessions = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter((s) => {
      const name = (s.session_name || s.store_name || '').toLowerCase();
      const last = (s.last_message || '').toLowerCase();
      const sid = (s.session_id || '').toLowerCase();
      return name.includes(q) || last.includes(q) || sid.includes(q);
    });
  }, [sessions, searchTerm]);

  const showToast = (msg, type = 'success') => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3200);
  };

  const handleInsertLastAiReply = () => {
    const lastBot = [...chatPreviewMessages].reverse().find((m) => m.role !== 'user');
    const lastUser = [...chatPreviewMessages].reverse().find((m) => m.role === 'user');
    if (!lastBot) return;
    const snippet = [
      lastUser ? `Câu hỏi: "${lastUser.content}"` : null,
      `Phản hồi AI: "${String(lastBot.content || '').slice(0, 300)}"`,
      'Lỗi gặp phải: ',
    ]
      .filter(Boolean)
      .join('\n');
    setDetails((prev) => (prev.trim() ? `${prev.trim()}\n\n${snippet}` : snippet));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (targetType === 'invoice' && !selectedInvoiceId && invoices.length > 0 && !navState.invoiceId) {
      // Cho phép không chọn nếu người dùng thực sự muốn gửi báo cáo hóa đơn chưa lưu, nhưng vẫn gợi ý chọn
    }
    if (targetType === 'chat' && !selectedSessionId && sessions.length > 0) {
      showToast('Vui lòng chọn cuộc trò chuyện AI cần báo lỗi', 'error');
      return;
    }
    if (!details.trim()) {
      showToast('Vui lòng nhập mô tả chi tiết về lỗi gặp phải', 'error');
      return;
    }

    let reportTargetId = 'N/A';
    let reportTargetLabel = 'Hệ thống chung';

    if (targetType === 'invoice') {
      if (selectedInvoiceId) {
        reportTargetId = selectedInvoiceId;
        const name = selectedInvoiceObj?.store_name || navState.storeName || selectedInvoiceId;
        const dt = selectedInvoiceObj?.date ? ` (${selectedInvoiceObj.date})` : '';
        reportTargetLabel = `${name}${dt}`;
      } else {
        reportTargetId = 'N/A';
        reportTargetLabel = 'Hóa đơn chưa chọn cụ thể';
      }
    } else if (targetType === 'chat') {
      const sKey = selectedSessionId || 'GLOBAL';
      reportTargetId = `CHAT:${sKey}`;
      reportTargetLabel =
        selectedSessionObj?.session_name ||
        navState.sessionName ||
        (sKey === 'GLOBAL' ? 'Hỏi đáp Tổng quát' : `Hội thoại: ${sKey}`);
    }

    setLoading(true);
    try {
      await createReport(reportTargetId, reason, details, {
        targetType,
        targetLabel: reportTargetLabel,
      });
      showToast('Đã gửi báo cáo thành công! Cảm ơn phản hồi của bạn.');
      setDetails('');
      fetchMyReports();
    } catch (err) {
      showToast(err.response?.data?.detail || 'Không thể gửi báo cáo', 'error');
    } finally {
      setLoading(false);
    }
  };

  const renderTargetTypeTag = (r) => {
    const tType = r.target_type || (String(r.invoice_id || '').startsWith('CHAT:') ? 'chat' : 'invoice');
    if (tType === 'chat') return 'Cuộc trò chuyện AI';
    if (tType === 'account') return 'Tài khoản';
    if (tType === 'system' || r.invoice_id === 'Hệ thống') return 'Hệ thống';
    return 'Hóa đơn / Tài liệu';
  };

  return (
    <div className="report-page">
      {toast && (
        <div className={`toast ${toast.type}`} style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
          {toast.type === 'success' ? (
            <CheckCircle2 size={16} strokeWidth={1.75} />
          ) : (
            <AlertTriangle size={16} strokeWidth={1.75} />
          )}
          <span>{toast.msg}</span>
        </div>
      )}

      <div style={{ marginBottom: '24px' }}>
        <h2 style={{ fontSize: '24px', fontWeight: 700, marginBottom: '4px' }}>
          Báo cáo lỗi &amp; Hỗ trợ kỹ thuật
        </h2>
        <p style={{ fontSize: '14px', color: 'var(--text-muted)' }}>
          Chọn trực tiếp hóa đơn, tài liệu hoặc cuộc trò chuyện AI cần phản hồi — không cần nhớ mã kỹ thuật
        </p>
      </div>

      {/* 2-Column Layout: Left = Report Form, Right = FAQ & Support Guide */}
      <div className="report-grid-2col">
        {/* LEFT COLUMN: Report Submission Form */}
        <div className="report-card-box">
          <div className="profile-card-section-head">
            <Flag size={18} strokeWidth={1.75} style={{ color: 'var(--primary)' }} />
            <h4>Gửi phiếu báo cáo sự cố</h4>
          </div>

          <form onSubmit={handleSubmit}>
            {/* Chọn loại đối tượng muốn báo cáo */}
            <div className="form-group">
              <label>Bạn muốn báo cáo lỗi cho mục nào? *</label>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                <button
                  type="button"
                  className={`chip ${targetType === 'invoice' ? 'active' : ''}`}
                  onClick={() => handleSwitchTargetType('invoice')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  <Receipt size={14} strokeWidth={1.75} />
                  Hóa đơn / Tài liệu ({invoices.length})
                </button>
                <button
                  type="button"
                  className={`chip ${targetType === 'chat' ? 'active' : ''}`}
                  onClick={() => handleSwitchTargetType('chat')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  <MessageSquare size={14} strokeWidth={1.75} />
                  Cuộc trò chuyện AI ({sessions.length})
                </button>
                <button
                  type="button"
                  className={`chip ${targetType === 'system' ? 'active' : ''}`}
                  onClick={() => handleSwitchTargetType('system')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  <AlertTriangle size={14} strokeWidth={1.75} />
                  Lỗi chung hệ thống
                </button>
              </div>
            </div>

            {/* BỘ CHỌN HÓA ĐƠN / TÀI LIỆU */}
            {targetType === 'invoice' && (
              <div className="form-group">
                <label>Chọn Hóa đơn / Tài liệu gặp lỗi (Tùy chọn)</label>

                {selectedInvoiceId ? (
                  <div className="report-invoice-info" style={{ justifyContent: 'space-between' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '12px', minWidth: 0 }}>
                      <span className="report-inv-icon" style={{ display: 'inline-flex', flexShrink: 0 }}>
                        {selectedInvoiceObj?.invoice_type === 'Document/Form' ? (
                          <FileText size={20} strokeWidth={1.75} />
                        ) : (
                          <Receipt size={20} strokeWidth={1.75} />
                        )}
                      </span>
                      <div style={{ minWidth: 0 }}>
                        <h4 style={{ margin: '0 0 2px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {selectedInvoiceObj?.store_name || navState.storeName || selectedInvoiceId}
                        </h4>
                        <p style={{ margin: 0 }}>
                          {selectedInvoiceObj
                            ? `${selectedInvoiceObj.date || 'Chưa rõ ngày'} • ${
                                selectedInvoiceObj.invoice_type === 'Document/Form'
                                  ? 'Tài liệu / Biểu mẫu'
                                  : formatInvoiceAmountWithVnd(selectedInvoiceObj)
                              }`
                            : `Mã chứng từ: ${selectedInvoiceId}`}
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-outline btn-sm"
                      onClick={() => setSelectedInvoiceId('')}
                      style={{ flexShrink: 0, width: 'auto' }}
                    >
                      <X size={14} strokeWidth={1.75} />
                      Đổi hóa đơn
                    </button>
                  </div>
                ) : (
                  <div
                    style={{
                      border: '1px solid var(--border)',
                      borderRadius: '12px',
                      background: 'var(--bg-main)',
                      padding: '10px',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '8px',
                        padding: '6px 10px',
                        borderRadius: '8px',
                        border: '1px solid var(--border-light)',
                        background: 'var(--bg-card)',
                        marginBottom: '8px',
                      }}
                    >
                      <Search size={15} strokeWidth={1.75} style={{ color: 'var(--text-muted)' }} />
                      <input
                        type="text"
                        placeholder="Tìm theo tên cửa hàng, ngày, địa chỉ..."
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        style={{
                          border: 'none',
                          outline: 'none',
                          background: 'transparent',
                          color: 'var(--text-primary)',
                          fontSize: '13px',
                          width: '100%',
                        }}
                      />
                      {searchTerm && (
                        <button
                          type="button"
                          onClick={() => setSearchTerm('')}
                          style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: 0, width: 'auto' }}
                        >
                          <X size={14} />
                        </button>
                      )}
                    </div>

                    {loadingTargets ? (
                      <div style={{ padding: '18px', textAlign: 'center', fontSize: '13px', color: 'var(--text-muted)' }}>
                        Đang tải danh sách chứng từ...
                      </div>
                    ) : filteredInvoices.length === 0 ? (
                      <div style={{ padding: '18px', textAlign: 'center', fontSize: '13px', color: 'var(--text-muted)' }}>
                        {invoices.length === 0
                          ? 'Bạn chưa có hóa đơn hoặc tài liệu nào.'
                          : 'Không tìm thấy chứng từ khớp từ khóa.'}
                      </div>
                    ) : (
                      <div style={{ maxHeight: '215px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        {filteredInvoices.map((inv) => {
                          const isDoc = inv.invoice_type === 'Document/Form';
                          return (
                            <button
                              type="button"
                              key={inv.invoice_id}
                              onClick={() => setSelectedInvoiceId(inv.invoice_id)}
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'space-between',
                                gap: '10px',
                                padding: '9px 11px',
                                borderRadius: '10px',
                                border: '1px solid var(--border-light)',
                                background: 'var(--bg-card)',
                                cursor: 'pointer',
                                textAlign: 'left',
                                width: '100%',
                                color: 'var(--text-primary)',
                              }}
                            >
                              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0, flex: 1 }}>
                                <span style={{ color: isDoc ? '#a855f7' : 'var(--primary)', display: 'inline-flex', flexShrink: 0 }}>
                                  {isDoc ? <FileText size={17} strokeWidth={1.75} /> : <Receipt size={17} strokeWidth={1.75} />}
                                </span>
                                <div style={{ minWidth: 0 }}>
                                  <div style={{ fontWeight: 600, fontSize: '13px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                    {inv.store_name || (isDoc ? 'Tài liệu chưa có tiêu đề' : 'Cửa hàng chưa xác định')}
                                  </div>
                                  <div style={{ fontSize: '11.5px', color: 'var(--text-muted)' }}>
                                    {inv.date || 'Chưa rõ ngày'} • {isDoc ? 'Tài liệu / Biểu mẫu' : inv.invoice_type || 'Hóa đơn'}
                                  </div>
                                </div>
                              </div>
                              <span style={{ fontWeight: 700, fontSize: '12.5px', color: 'var(--primary)', flexShrink: 0 }}>
                                {isDoc ? `${(inv.items || []).length} trường` : formatInvoiceAmountWithVnd(inv)}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* BỘ CHỌN CUỘC TRÒ CHUYỆN AI */}
            {targetType === 'chat' && (
              <div className="form-group">
                <label>Chọn Cuộc trò chuyện AI cần báo lỗi *</label>

                <div
                  style={{
                    border: '1px solid var(--border)',
                    borderRadius: '12px',
                    background: 'var(--bg-main)',
                    padding: '10px',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '8px',
                      padding: '6px 10px',
                      borderRadius: '8px',
                      border: '1px solid var(--border-light)',
                      background: 'var(--bg-card)',
                      marginBottom: '8px',
                    }}
                  >
                    <Search size={15} strokeWidth={1.75} style={{ color: 'var(--text-muted)' }} />
                    <input
                      type="text"
                      placeholder="Tìm theo tên cửa hàng hoặc nội dung đã hỏi..."
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                      style={{
                        border: 'none',
                        outline: 'none',
                        background: 'transparent',
                        color: 'var(--text-primary)',
                        fontSize: '13px',
                        width: '100%',
                      }}
                    />
                  </div>

                  {loadingTargets ? (
                    <div style={{ padding: '18px', textAlign: 'center', fontSize: '13px', color: 'var(--text-muted)' }}>
                      Đang tải lịch sử cuộc trò chuyện...
                    </div>
                  ) : filteredSessions.length === 0 ? (
                    <div style={{ padding: '18px', textAlign: 'center', fontSize: '13px', color: 'var(--text-muted)' }}>
                      {sessions.length === 0
                        ? 'Bạn chưa có cuộc trò chuyện AI nào.'
                        : 'Không tìm thấy cuộc trò chuyện phù hợp.'}
                    </div>
                  ) : (
                    <div style={{ maxHeight: '190px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                      {filteredSessions.map((sess) => {
                        const sessKey = sess.session_id || sess.scope_key || 'GLOBAL';
                        const isGlobal = sessKey === 'GLOBAL' || sessKey === '__global__';
                        const isSelected = selectedSessionId === sessKey;
                        const sName = sess.session_name || sess.store_name || (isGlobal ? 'Hỏi đáp Tổng quát' : sessKey);
                        return (
                          <button
                            type="button"
                            key={sessKey}
                            onClick={() => setSelectedSessionId(sessKey)}
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'space-between',
                              gap: '10px',
                              padding: '9px 11px',
                              borderRadius: '10px',
                              border: isSelected ? '1.5px solid var(--primary)' : '1px solid var(--border-light)',
                              background: isSelected ? 'var(--primary-bg)' : 'var(--bg-card)',
                              cursor: 'pointer',
                              textAlign: 'left',
                              width: '100%',
                              color: 'var(--text-primary)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0, flex: 1 }}>
                              <span style={{ color: 'var(--primary)', display: 'inline-flex', flexShrink: 0 }}>
                                {isGlobal ? <Globe size={17} strokeWidth={1.75} /> : <MessageSquare size={17} strokeWidth={1.75} />}
                              </span>
                              <div style={{ minWidth: 0 }}>
                                <div style={{ fontWeight: 600, fontSize: '13px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                  {sName}
                                </div>
                                <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                  {sess.last_message || 'Cuộc trò chuyện AI'}
                                </div>
                              </div>
                            </div>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', fontSize: '11.5px', fontWeight: 600, color: 'var(--primary)', flexShrink: 0 }}>
                              {sess.msg_count || 0} tin
                              {isSelected && <Check size={14} strokeWidth={2.2} />}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Xem nhanh đoạn hội thoại vừa chọn */}
                {selectedSessionId && chatPreviewMessages.length > 0 && (
                  <div
                    style={{
                      marginTop: '10px',
                      padding: '10px 12px',
                      borderRadius: '10px',
                      border: '1px solid var(--border-light)',
                      background: 'var(--bg-main)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px', gap: '8px', flexWrap: 'wrap' }}>
                      <span style={{ fontSize: '11.5px', fontWeight: 700, color: 'var(--text-secondary)', display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
                        <Sparkles size={13} style={{ color: 'var(--primary)' }} />
                        Tin nhắn gần nhất trong phiên này
                      </span>
                      <button
                        type="button"
                        onClick={handleInsertLastAiReply}
                        style={{
                          background: 'var(--primary-bg)',
                          color: 'var(--primary)',
                          border: 'none',
                          borderRadius: '6px',
                          padding: '3px 8px',
                          fontSize: '11.5px',
                          fontWeight: 600,
                          cursor: 'pointer',
                          width: 'auto',
                        }}
                      >
                        + Chèn câu trả lời AI vào mô tả
                      </button>
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', maxHeight: '110px', overflowY: 'auto' }}>
                      {chatPreviewMessages.map((m, idx) => (
                        <div key={idx} style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                          <strong style={{ color: m.role === 'user' ? 'var(--text-primary)' : 'var(--primary)' }}>
                            {m.role === 'user' ? 'Bạn:' : 'AI:'}
                          </strong>{' '}
                          {String(m.content || '').slice(0, 140)}
                          {String(m.content || '').length > 140 ? '...' : ''}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            <div className="form-group">
              <label>Phân loại sự cố *</label>
              <select
                className="form-select"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              >
                {(REASONS_BY_TYPE[targetType] || REASONS_BY_TYPE.invoice).map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label>Mô tả chi tiết lỗi gặp phải *</label>
              <textarea
                className="form-textarea"
                placeholder={
                  targetType === 'chat'
                    ? 'Vui lòng mô tả câu hỏi bạn đã hỏi và điểm AI trả lời chưa chính xác...'
                    : targetType === 'system'
                    ? 'Vui lòng mô tả lỗi giao diện, đăng nhập hoặc tính năng cần hỗ trợ...'
                    : 'Vui lòng mô tả chi tiết điểm chưa chính xác (ví dụ: Tổng tiền trên ảnh là 236.700đ nhưng hệ thống nhận diện thiếu dòng sản phẩm...)'
                }
                value={details}
                onChange={(e) => setDetails(e.target.value)}
                rows={5}
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading}
              style={{ padding: '13px' }}
            >
              <Send size={16} strokeWidth={1.75} />
              {loading ? 'Đang gửi báo cáo...' : 'Gửi báo cáo hỗ trợ'}
            </button>
          </form>
        </div>

        {/* RIGHT COLUMN: FAQ & Support SLA Card */}
        <div className="report-right-stack">
          <div className="report-card-box">
            <div className="profile-card-section-head">
              <HelpCircle size={18} strokeWidth={1.75} style={{ color: 'var(--primary)' }} />
              <h4>Hướng dẫn &amp; Câu hỏi thường gặp (FAQ)</h4>
            </div>

            <div className="report-faq-list">
              {FAQ_ITEMS.map((item, idx) => (
                <div key={idx} className="report-faq-item">
                  <h5>{item.q}</h5>
                  <p>{item.a}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="report-card-box report-sla-card">
            <div style={{ display: 'flex', gap: '14px', alignItems: 'flex-start' }}>
              <div className="report-sla-icon">
                <ShieldCheck size={20} strokeWidth={1.75} />
              </div>
              <div>
                <h4 style={{ fontSize: '14.5px', fontWeight: 700, marginBottom: '4px' }}>
                  Cam kết bảo mật &amp; cải thiện chất lượng AI
                </h4>
                <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5, margin: 0 }}>
                  Phản hồi của bạn giúp bộ chuẩn hóa dữ liệu Invoice AI ngày càng chính xác hơn với mọi định dạng hóa đơn bán lẻ trong nước và quốc tế.
                </p>
                <div className="report-sla-badges">
                  <span><Clock size={13} strokeWidth={1.75} /> Phản hồi trong 24h</span>
                  <span><MessageSquare size={13} strokeWidth={1.75} /> Hỗ trợ trực tiếp Admin</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Lịch sử báo cáo đã gửi */}
      <div className="report-card-box" style={{ marginTop: '24px' }}>
        <div className="profile-card-section-head">
          <ListChecks size={18} strokeWidth={1.75} style={{ color: 'var(--primary)' }} />
          <h4>Lịch sử báo cáo của tôi ({reports.length})</h4>
        </div>

        {reports.length === 0 ? (
          <p style={{ fontSize: '13.5px', color: 'var(--text-muted)', margin: 0 }}>
            Bạn chưa gửi báo cáo sự cố nào.
          </p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {reports.map((r) => {
              const st = STATUS_META[r.status] || STATUS_META.new;
              const labelText = r.target_label || r.invoice_id || 'Hệ thống chung';
              return (
                <div
                  key={r.id}
                  style={{
                    padding: '14px 16px',
                    borderRadius: '12px',
                    border: '1px solid var(--border-light)',
                    background: 'var(--bg-main)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'flex-start',
                    gap: '16px',
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ flex: 1, minWidth: '220px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px', flexWrap: 'wrap' }}>
                      <strong style={{ fontSize: '13px', color: 'var(--primary)' }}>ERR-{2400 + r.id}</strong>
                      <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                        • {renderTargetTypeTag(r)}: <strong>{labelText}</strong>
                      </span>
                      {r.created_at && (
                        <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>• {r.created_at}</span>
                      )}
                    </div>
                    <p style={{ margin: 0, fontSize: '13.5px', color: 'var(--text-primary)', lineHeight: 1.5, whiteSpace: 'pre-line' }}>
                      {r.description}
                    </p>
                  </div>
                  <span
                    style={{
                      padding: '4px 10px',
                      borderRadius: '999px',
                      fontSize: '12px',
                      fontWeight: 700,
                      background: st.bg,
                      color: st.color,
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {st.label}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
