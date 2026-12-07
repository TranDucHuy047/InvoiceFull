import React, { useState, useEffect } from 'react';
import Header from '../components/Header';
import axiosClient from '../api/axiosClient';
import { Database, RefreshCw, CheckCircle2, AlertTriangle } from 'lucide-react';

export default function BackupRestore() {
  const [backups, setBackups] = useState([]);
  const [isBackingUp, setIsBackingUp] = useState(false);
  const [isRestoring, setIsRestoring] = useState(false);
  const [toast, setToast] = useState(null);

  const showToast = (message, type = 'success') => {
    setToast({ message, type });
    setTimeout(() => {
      setToast(null);
    }, 3500);
  };

  const fetchBackups = () => {
    axiosClient.get('/admin/backups')
      .then(res => {
        if(res.data.status === 200) {
          setBackups(res.data.data || []);
        }
      })
      .catch(err => console.error(err));
  };

  useEffect(() => {
    fetchBackups();
  }, []);

  const handleBackup = () => {
    setIsBackingUp(true);
    axiosClient.post('/admin/backups')
      .then(res => {
        showToast(res.data.message || 'Sao lưu dữ liệu thành công!', 'success');
        fetchBackups();
      })
      .catch(err => {
        showToast('Lỗi sao lưu: ' + (err.response?.data?.detail || err.message), 'error');
      })
      .finally(() => setIsBackingUp(false));
  };

  const handleRestore = (filename) => {
    if(!window.confirm(`Bạn có chắc muốn khôi phục từ bản sao lưu ${filename}? Quá trình này sẽ ghi đè dữ liệu hiện tại.`)) return;
    
    setIsRestoring(true);
    axiosClient.post(`/admin/backups/restore?filename=${filename}`)
      .then(res => {
        showToast(res.data.message || 'Khôi phục dữ liệu thành công!', 'success');
      })
      .catch(err => {
        showToast('Lỗi khôi phục: ' + (err.response?.data?.detail || err.message), 'error');
      })
      .finally(() => setIsRestoring(false));
  };

  return (
    <div className="animate-fade-in" style={{ position: 'relative' }}>
      <Header title="Sao lưu / Khôi phục dữ liệu" subtitle="Quản lý các bản sao lưu hệ thống." />

      {toast && (
        <div style={{
          position: 'fixed',
          top: '24px',
          right: '32px',
          zIndex: 9999,
          padding: '14px 20px',
          borderRadius: '10px',
          color: toast.type === 'error' ? 'var(--danger)' : '#065F46',
          backgroundColor: toast.type === 'error' ? 'var(--danger-bg)' : 'var(--success-bg)',
          boxShadow: '0 10px 15px -3px rgba(0, 0, 0, 0.1), 0 4px 6px -2px rgba(0, 0, 0, 0.05)',
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          fontWeight: '600',
          fontSize: '14px',
          animation: 'fadeIn 0.3s ease'
        }}>
          {toast.type === 'error' ? <AlertTriangle size={18} /> : <CheckCircle2 size={18} />}
          <span>{toast.message}</span>
        </div>
      )}
      
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '24px', marginBottom: '32px' }}>
        <div className="card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '32px 24px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
            <div style={{ width: '48px', height: '48px', borderRadius: '12px', backgroundColor: 'var(--primary-bg)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Database color="var(--primary)" />
            </div>
            <div>
              <div style={{ fontSize: '16px', fontWeight: '700', marginBottom: '4px' }}>Sao lưu dữ liệu</div>
              <div style={{ fontSize: '13px', color: 'var(--text-muted)' }}>Sao lưu tài khoản, dữ liệu hóa đơn (Weaviate), ảnh gốc và lịch sử chat.</div>
            </div>
          </div>
          <button className="btn btn-primary" onClick={handleBackup} disabled={isBackingUp}>
            {isBackingUp ? "Đang sao lưu..." : "Sao lưu ngay"}
          </button>
        </div>

        <div className="card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '32px 24px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
            <div style={{ width: '48px', height: '48px', borderRadius: '12px', backgroundColor: 'var(--secondary)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <RefreshCw color="var(--text-main)" />
            </div>
            <div>
              <div style={{ fontSize: '16px', fontWeight: '700', marginBottom: '4px' }}>Khôi phục dữ liệu</div>
              <div style={{ fontSize: '13px', color: 'var(--text-muted)' }}>Chọn bản sao lưu ở danh sách dưới để khôi phục.</div>
            </div>
          </div>
          <button className="btn btn-outline" disabled={true}>Chọn từ danh sách</button>
        </div>
      </div>

      <div className="card">
        <h3 style={{ fontSize: '16px', fontWeight: '700', marginBottom: '24px' }}>Lịch sử sao lưu / Khôi phục</h3>
        
        <div className="table-container">
          <table>
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Tệp sao lưu</th>
                <th>Kích thước</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {backups.length > 0 ? backups.map(b => (
                <tr key={b.name}>
                  <td>{b.created_at}</td>
                  <td style={{ fontWeight: '600' }}>{b.name}</td>
                  <td>{b.size}</td>
                  <td>
                    <button 
                      className="btn btn-outline" 
                      style={{ padding: '4px 12px', fontSize: '12px' }}
                      onClick={() => handleRestore(b.name)}
                      disabled={isRestoring}
                    >
                      {isRestoring ? "Đang xử lý" : "Khôi phục"}
                    </button>
                  </td>
                </tr>
              )) : (
                <tr>
                  <td colSpan="4" style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '24px' }}>
                    Chưa có bản sao lưu nào.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
