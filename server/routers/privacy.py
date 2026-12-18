"""Router 3: Cross-Domain Privacy Boundary & Subgraph-Only Privacy Audit (/privacy & /api/privacy)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import desc, select

from server.db_models import PrivacyAuditRecord

router = APIRouter(tags=["Privacy Audit"])


@router.get("/api/privacy/audits")
async def get_privacy_audits(request: Request, limit: int = 50):
    st = request.app.state.server_state
    with st.db.session() as s:
        rows = s.scalars(
            select(PrivacyAuditRecord).order_by(desc(PrivacyAuditRecord.id)).limit(limit)
        ).all()
        items = [
            {
                "id": r.id,
                "client_id": r.client_id,
                "domain": r.domain,
                "transfer_type": r.transfer_type,
                "edges_original": r.edges_original,
                "edges_exported": r.edges_exported,
                "edges_pruned_pct": r.edges_pruned_pct,
                "dp_sigma": r.dp_sigma,
                "raw_ips_leaked": r.raw_ips_leaked,
                "payload_bytes_leaked": r.payload_bytes_leaked,
                "notes": r.notes,
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ]
    overview = st.get_overview_state()
    return {
        "summary": overview["privacy_summary"],
        "boundary_policy": {
            "received_by_cloud": [
                "Trọng số mô hình GAT (qua Flower gRPC)",
                "Vectơ đại diện của từng lớp: 128 chiều GAT và 10 chiều hành vi",
                "Đồ thị con của cuộc tấn công, địa chỉ đã băm HMAC-SHA256 và thêm nhiễu σ=0.05",
                "Số liệu tổng hợp của gateway: % kết nối, số lỗi 503/423, số gói bị rớt",
            ],
            "never_leaves_edge": [
                "Gói tin gốc (PCAP) và nội dung gói",
                "Địa chỉ IP thật của nguồn và đích",
                "Khoá bí mật dùng để băm địa chỉ (.hmac_salt)",
                "Đồ thị lưu lượng bình thường của từng miền",
            ],
        },
        "audits": items,
    }
