"""Publication-quality chart generators matching Reference Figures 1–4 for the thesis."""

from typing import Dict, List, Sequence
import numpy as np

from evaluation.metrics_utils import configure_vietnamese_matplotlib


def _truncate_question(text: str, max_len: int = 44) -> str:
    s = str(text or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 3].rstrip() + "..."


# ==============================================================================
# FORMAT HÌNH 1: Grouped Bar Comparison (Hình 4.17 WER & Hình 4.18 Accuracy)
# ==============================================================================

def _plot_format_hinh_1(
    groups: Sequence[dict],
    y_label: str,
    metric_mode: str,  # "wer" or "accuracy"
    output_path: str,
) -> str:
    configure_vietnamese_matplotlib()
    import matplotlib.pyplot as plt

    x = np.arange(len(groups)) * 1.15
    width = 0.34

    before_vals = [float(g["before"]) for g in groups]
    after_vals = [float(g["after"]) for g in groups]
    rel_vals = [float(g["rel_change"]) for g in groups]
    x_labels = [g["label"] for g in groups]

    fig, ax = plt.subplots(figsize=(10.5, 6.0), dpi=300)
    ax.set_facecolor("white")

    bars_before = ax.bar(
        x - width / 2 - 0.006,
        before_vals,
        width=width,
        color="#E74C3C",
        edgecolor="white",
        linewidth=0.8,
        label="Trước tiền xử lý",
        zorder=3,
    )
    bars_after = ax.bar(
        x + width / 2 + 0.006,
        after_vals,
        width=width,
        color="#2ECC71",
        edgecolor="white",
        linewidth=0.8,
        label="Sau tiền xử lý",
        zorder=3,
    )

    max_v = max(before_vals + after_vals + [10.0])
    y_top = max(max_v * 1.34, max_v + 12.0)
    if metric_mode == "accuracy":
        y_top = max(min(122.0, max_v + 24.0), max_v * 1.25)

    label_offset = y_top * 0.018

    for idx, (b_rect, a_rect) in enumerate(zip(bars_before, bars_after)):
        bv = before_vals[idx]
        av = after_vals[idx]
        rv = rel_vals[idx]

        bx = b_rect.get_x() + b_rect.get_width() / 2
        ax_pos = a_rect.get_x() + a_rect.get_width() / 2

        ax.text(
            bx,
            bv + label_offset,
            f"{bv:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10.5,
            fontweight="bold",
            color="#C0392B",
            zorder=5,
        )
        ax.text(
            ax_pos,
            av + label_offset,
            f"{av:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10.5,
            fontweight="bold",
            color="#1E8449",
            zorder=5,
        )

        # Draw non-overlapping arrow starting just above the text label on left bar to right bar
        text_clearance = y_top * 0.075
        y_start = bv + text_clearance
        y_end = av + text_clearance
        ax.annotate(
            "",
            xy=(ax_pos - 0.04, y_end),
            xytext=(bx + 0.04, y_start),
            arrowprops=dict(arrowstyle="->", color="#2C3E50", lw=1.05, shrinkA=0, shrinkB=0),
            zorder=4,
        )

        mid_x = (bx + ax_pos) / 2
        rel_y = max(y_start, y_end) + y_top * 0.025
        sign = "+" if rv > 0 else ""
        if metric_mode == "wer":
            rel_color = "#1E8449" if rv <= 0 else "#C0392B"
        else:
            rel_color = "#1E8449" if rv >= 0 else "#C0392B"

        ax.text(
            mid_x,
            rel_y,
            f"{sign}{rv:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10.0,
            fontweight="bold",
            color=rel_color,
            zorder=5,
        )

    ax.set_xticks(x)
    ax.set_xticklabels(x_labels, fontsize=11)
    ax.set_ylabel(y_label, fontsize=11.5)
    ax.set_ylim(0, y_top)
    ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#BDC3C7", zorder=0)
    ax.set_axisbelow(True)

    for spine in ("top", "right", "bottom", "left"):
        ax.spines[spine].set_color("#2C3E50")
        ax.spines[spine].set_linewidth(0.9)

    ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#D0D3D4", fontsize=10.5)

    plt.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_hinh_4_17_wer_summary(agg_metrics: dict, output_path: str) -> str:
    """Render Hình 4.17 (WER before vs after preprocessing) using Reference Hình 1 format."""
    sroie = agg_metrics["sroie"]
    funsd = agg_metrics["funsd"]
    overall = agg_metrics["overall"]
    groups = [
        {
            "label": f"SROIE2019\n({sroie['count']} mẫu)",
            "before": sroie["wer_before_pct"],
            "after": sroie["wer_after_pct"],
            "rel_change": sroie["wer_rel_change_pct"],
        },
        {
            "label": f"FUNSD\n({funsd['count']} mẫu)",
            "before": funsd["wer_before_pct"],
            "after": funsd["wer_after_pct"],
            "rel_change": funsd["wer_rel_change_pct"],
        },
        {
            "label": f"Tổng thể\n({overall['count']} mẫu)",
            "before": overall["wer_before_pct"],
            "after": overall["wer_after_pct"],
            "rel_change": overall["wer_rel_change_pct"],
        },
    ]
    return _plot_format_hinh_1(
        groups=groups,
        y_label="Word Error Rate - WER (%)",
        metric_mode="wer",
        output_path=output_path,
    )


def plot_hinh_4_18_accuracy_summary(agg_metrics: dict, output_path: str) -> str:
    """Render Hình 4.18 (OCR Accuracy before vs after preprocessing) using Reference Hình 1 format."""
    sroie = agg_metrics["sroie"]
    funsd = agg_metrics["funsd"]
    overall = agg_metrics["overall"]
    groups = [
        {
            "label": f"SROIE2019\n({sroie['count']} mẫu)",
            "before": sroie["accuracy_before_pct"],
            "after": sroie["accuracy_after_pct"],
            "rel_change": sroie["accuracy_rel_change_pct"],
        },
        {
            "label": f"FUNSD\n({funsd['count']} mẫu)",
            "before": funsd["accuracy_before_pct"],
            "after": funsd["accuracy_after_pct"],
            "rel_change": funsd["accuracy_rel_change_pct"],
        },
        {
            "label": f"Tổng thể\n({overall['count']} mẫu)",
            "before": overall["accuracy_before_pct"],
            "after": overall["accuracy_after_pct"],
            "rel_change": overall["accuracy_rel_change_pct"],
        },
    ]
    return _plot_format_hinh_1(
        groups=groups,
        y_label="Độ chính xác nhận dạng - Accuracy (%)",
        metric_mode="accuracy",
        output_path=output_path,
    )


# ==============================================================================
# FORMAT HÌNH 2: Per-Sample Paired Bars (Hình 4.19 WER & Hình 4.20 Accuracy)
# ==============================================================================

def _plot_format_hinh_2(
    sample_results: Sequence[dict],
    title: str,
    y_label: str,
    metric_key: str,  # "wer_pct" or "accuracy_pct"
    output_path: str,
) -> str:
    configure_vietnamese_matplotlib()
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    sroie_items = [s for s in sample_results if str(s.get("dataset", "")).upper().startswith("SROIE")]
    funsd_items = [s for s in sample_results if str(s.get("dataset", "")).upper().startswith("FUNSD")]
    ordered = sroie_items + funsd_items

    n_sroie = len(sroie_items)
    n_total = len(ordered)
    x = np.arange(n_total)
    width = 0.37

    before_vals = [float(s["before"][metric_key]) for s in ordered]
    after_vals = [float(s["after"][metric_key]) for s in ordered]
    labels = [s["sample_label"] for s in ordered]

    fig, ax = plt.subplots(figsize=(18.5, 6.4), dpi=300)
    ax.set_facecolor("white")

    colors_before = ["#2E86C1"] * n_sroie + ["#8E44AD"] * (n_total - n_sroie)
    colors_after = ["#85C1E9"] * n_sroie + ["#C39BD3"] * (n_total - n_sroie)

    ax.bar(
        x - width / 2 - 0.01,
        before_vals,
        width=width,
        color=colors_before,
        edgecolor="white",
        linewidth=0.4,
        zorder=3,
    )
    ax.bar(
        x + width / 2 + 0.01,
        after_vals,
        width=width,
        color=colors_after,
        edgecolor="white",
        linewidth=0.4,
        zorder=3,
    )

    max_v = max(before_vals + after_vals + [10.0])
    if metric_key == "accuracy_pct":
        y_top = max(112.0, max_v * 1.16)
    else:
        y_top = max_v * 1.18

    ax.set_ylim(0, y_top)

    if 0 < n_sroie < n_total:
        split_x = n_sroie - 0.5
        ax.axvline(split_x, color="#7F8C8D", linestyle="--", linewidth=1.1, zorder=2)
        ax.text(
            (n_sroie - 1) / 2.0,
            y_top * 0.92,
            f"SROIE2019 ({n_sroie} mẫu)",
            ha="center",
            va="top",
            fontsize=10.5,
            fontweight="bold",
            color="#2E86C1",
        )
        ax.text(
            n_sroie + (n_total - n_sroie - 1) / 2.0,
            y_top * 0.92,
            f"FUNSD Dataset ({n_total - n_sroie} mẫu)",
            ha="center",
            va="top",
            fontsize=10.5,
            fontweight="bold",
            color="#8E44AD",
        )

    ax.set_title(title, fontsize=13.5, fontweight="bold", pad=12, color="#17202A")
    ax.set_ylabel(y_label, fontsize=11)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=68, ha="right", fontsize=8.5)
    ax.set_xlim(-0.7, max(0.5, n_total - 0.3))

    ax.yaxis.grid(True, linestyle="--", alpha=0.4, color="#BDC3C7", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#2C3E50")
    ax.spines["bottom"].set_color("#2C3E50")

    legend_handles = [
        Patch(facecolor="#2E86C1", label="SROIE - Trước TXL"),
        Patch(facecolor="#85C1E9", label="SROIE - Sau TXL"),
        Patch(facecolor="#8E44AD", label="FUNSD - Trước TXL"),
        Patch(facecolor="#C39BD3", label="FUNSD - Sau TXL"),
    ]
    ax.legend(
        handles=legend_handles,
        loc="upper right",
        ncol=2,
        frameon=True,
        facecolor="white",
        edgecolor="#D0D3D4",
        fontsize=9.2,
    )

    plt.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_hinh_4_19_wer_per_sample(sample_results: Sequence[dict], output_path: str) -> str:
    """Render Hình 4.19 (per-sample WER across SROIE + FUNSD) using Reference Hình 2 format."""
    return _plot_format_hinh_2(
        sample_results=sample_results,
        title="Hình 4.19: So sánh tỷ lệ lỗi từ (WER) trên từng mẫu hóa đơn/tài liệu\ntrước và sau tiền xử lý hình ảnh",
        y_label="Word Error Rate - WER (%)",
        metric_key="wer_pct",
        output_path=output_path,
    )


def plot_hinh_4_20_accuracy_per_sample(sample_results: Sequence[dict], output_path: str) -> str:
    """Render Hình 4.20 (per-sample OCR Accuracy across SROIE + FUNSD) using Reference Hình 2 format."""
    return _plot_format_hinh_2(
        sample_results=sample_results,
        title="Hình 4.20: So sánh độ chính xác nhận dạng trên từng mẫu hóa đơn/tài liệu\ntrước và sau tiền xử lý hình ảnh",
        y_label="Độ chính xác nhận dạng - Accuracy (%)",
        metric_key="accuracy_pct",
        output_path=output_path,
    )


# ==============================================================================
# FORMAT HÌNH 3: Hybrid Weaviate Retrieval P@K & R@K (Hình 4.30)
# ==============================================================================

def plot_hinh_4_30_retrieval_pk_rk(retrieval_metrics: dict, output_path: str) -> str:
    """Render Hình 4.30 (2-panel Precision@K & Recall@K + per-doc P@K) matching Reference Hình 3."""
    configure_vietnamese_matplotlib()
    import matplotlib.pyplot as plt

    ks = [int(k) for k in retrieval_metrics.get("ks", [1, 2, 3, 4, 5])]
    avg_p = [float(retrieval_metrics["avg_precision_at_k"][str(k)]) for k in ks]
    avg_r = [float(retrieval_metrics["avg_recall_at_k"][str(k)]) for k in ks]
    per_doc: Dict[str, dict] = retrieval_metrics.get("per_document", {})

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 6.2), dpi=300)
    fig.suptitle(
        "Hình 4.30: Đánh giá hiệu suất truy xuất Hybrid Vector Weaviate\nthông qua Precision@K và Recall@K",
        fontsize=13.5,
        fontweight="bold",
        y=0.98,
        color="#17202A",
    )

    # --- Left Panel: Average Precision@K vs Recall@K ---
    ax1.plot(ks, avg_p, color="#2E86C1", marker="o", linewidth=2.2, markersize=6.5, label="Precision@K", zorder=4)
    ax1.plot(ks, avg_r, color="#E67E22", marker="s", linewidth=2.2, markersize=6.5, label="Recall@K", zorder=4)
    ax1.fill_between(ks, avg_p, avg_r, color="#BDC3C7", alpha=0.20, zorder=1)

    all_left = avg_p + avg_r
    y1_min = max(0.0, min(all_left) - 0.12) if min(all_left) > 0.12 else 0.0
    y1_max = min(1.08, max(all_left) + 0.14)
    span_y1 = max(0.2, y1_max - y1_min)

    for k, pv, rv in zip(ks, avg_p, avg_r):
        if pv >= rv:
            p_offset, r_offset = +0.032 * span_y1, -0.055 * span_y1
        else:
            p_offset, r_offset = -0.055 * span_y1, +0.032 * span_y1
        if abs(pv - rv) < 0.06:
            p_offset = +0.038 * span_y1 if pv >= rv else -0.060 * span_y1
            r_offset = -0.060 * span_y1 if pv >= rv else +0.038 * span_y1

        ax1.text(
            k,
            min(y1_max - 0.02, max(y1_min + 0.015, pv + p_offset)),
            f"{pv:.3f}",
            ha="center",
            va="center",
            fontsize=9.0,
            fontweight="bold",
            color="#2471A3",
            zorder=5,
        )
        ax1.text(
            k,
            min(y1_max - 0.02, max(y1_min + 0.015, rv + r_offset)),
            f"{rv:.3f}",
            ha="center",
            va="center",
            fontsize=9.0,
            fontweight="bold",
            color="#CA6F1E",
            zorder=5,
        )

    n_docs = max(1, len(per_doc))
    ax1.set_title(f"Precision@K và Recall@K\n(Trung bình {n_docs} chứng từ)", fontsize=11.5, fontweight="bold", pad=10)
    ax1.set_xlabel("K (số lượng kết quả truy xuất)", fontsize=10.5)
    ax1.set_ylabel("Điểm đánh giá", fontsize=10.5)
    ax1.set_xticks(ks)
    ax1.set_ylim(y1_min, y1_max)
    ax1.grid(True, linestyle="-", alpha=0.25, color="#BDC3C7", zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="best", frameon=True, facecolor="white", edgecolor="#D0D3D4", fontsize=9.8)

    # --- Right Panel: Precision@K per document ---
    doc_colors = ["#2E86C1", "#E67E22", "#27AE60", "#8E44AD", "#C0392B", "#16A085"]
    all_right: List[float] = []
    for idx, (doc_id, doc_info) in enumerate(per_doc.items()):
        p_vals = [float(doc_info["precision_at_k"][str(k)]) for k in ks]
        all_right.extend(p_vals)
        short_label = doc_info.get("chart_label") or doc_info.get("doc_title") or doc_id
        ax2.plot(
            ks,
            p_vals,
            color=doc_colors[idx % len(doc_colors)],
            linestyle="--",
            marker="o",
            linewidth=1.8,
            markersize=5.5,
            label=short_label,
            zorder=3,
        )

    y2_min = max(0.0, min(all_right) - 0.12) if (all_right and min(all_right) > 0.12) else 0.0
    y2_max = min(1.06, max(all_right + [0.9]) + 0.08)

    ax2.set_title("Precision@K theo từng chứng từ", fontsize=11.5, fontweight="bold", pad=10)
    ax2.set_xlabel("K (số lượng kết quả truy xuất)", fontsize=10.5)
    ax2.set_ylabel("Precision@K", fontsize=10.5)
    ax2.set_xticks(ks)
    ax2.set_ylim(y2_min, y2_max)
    ax2.grid(True, linestyle="-", alpha=0.25, color="#BDC3C7", zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="best", frameon=True, facecolor="white", edgecolor="#D0D3D4", fontsize=9.2)

    plt.tight_layout(rect=[0, 0, 1, 0.91])
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return output_path


# ==============================================================================
# FORMAT HÌNH 4: QA Exact Match & F1-score per Question (Hình 4.31)
# ==============================================================================

def plot_hinh_4_31_qa_em_f1(qa_results: Sequence[dict], output_path: str) -> str:
    """Render Hình 4.31 (2 stacked subplots: grouped bars Q1..Q16 + trend lines) matching Reference Hình 4."""
    configure_vietnamese_matplotlib()
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    n_q = len(qa_results)
    x = np.arange(n_q)
    width = 0.36

    q_codes = [r["question_id"] for r in qa_results]
    em_vals = [float(r["exact_match"]) for r in qa_results]
    f1_vals = [float(r["f1_score"]) for r in qa_results]
    group_ids = [r.get("group_code", r.get("doc_id", "DOC")) for r in qa_results]

    # Group palette matching Hình 4: blue, red, green, purple
    palette_pairs = [
        ("#2980B9", "#85C1E9"),
        ("#E74C3C", "#F1948A"),
        ("#27AE60", "#82E0AA"),
        ("#8E44AD", "#C39BD3"),
    ]
    unique_groups: List[str] = []
    for gid in group_ids:
        if gid not in unique_groups:
            unique_groups.append(gid)
    group_to_palette = {gid: palette_pairs[idx % len(palette_pairs)] for idx, gid in enumerate(unique_groups)}

    em_colors = [group_to_palette[gid][0] for gid in group_ids]
    f1_colors = [group_to_palette[gid][1] for gid in group_ids]

    fig, (ax1, ax2) = plt.subplots(
        2,
        1,
        figsize=(16.0, 11.4),
        dpi=300,
        gridspec_kw={"height_ratios": [1.0, 1.08]},
    )
    fig.suptitle(
        "Hình 4.31: Đánh giá Exact Match và F1-score\ntheo từng câu hỏi kiểm thử",
        fontsize=14,
        fontweight="bold",
        y=0.985,
        color="#17202A",
    )

    # --- Top Subplot: Grouped Bars Q1..Q16 ---
    bars_em = ax1.bar(
        x - width / 2 - 0.008,
        em_vals,
        width=width,
        color=em_colors,
        edgecolor="white",
        linewidth=0.6,
        zorder=3,
    )
    bars_f1 = ax1.bar(
        x + width / 2 + 0.008,
        f1_vals,
        width=width,
        color=f1_colors,
        edgecolor="white",
        linewidth=0.6,
        zorder=3,
    )

    min_score = min(em_vals + f1_vals) if (em_vals or f1_vals) else 0.0
    y1_bottom = 0.50 if min_score >= 0.52 else 0.0
    y1_top = 1.22 if y1_bottom == 0.0 else 1.18

    for idx, (be, bf) in enumerate(zip(bars_em, bars_f1)):
        ev, fv = em_vals[idx], f1_vals[idx]
        ax1.text(
            be.get_x() + be.get_width() / 2,
            ev + 0.015,
            f"{ev:.2f}",
            ha="center",
            va="bottom",
            rotation=90,
            fontsize=8.2,
            color="#2C3E50",
            zorder=5,
        )
        ax1.text(
            bf.get_x() + bf.get_width() / 2,
            fv + 0.015,
            f"{fv:.2f}",
            ha="center",
            va="bottom",
            rotation=90,
            fontsize=8.2,
            color="#2C3E50",
            zorder=5,
        )

    # Group headers placed above contiguous group blocks
    start_idx = 0
    while start_idx < n_q:
        gid = group_ids[start_idx]
        end_idx = start_idx
        while end_idx + 1 < n_q and group_ids[end_idx + 1] == gid:
            end_idx += 1
        center_x = (start_idx + end_idx) / 2.0
        ax1.text(
            center_x,
            1.115,
            gid,
            ha="center",
            va="bottom",
            fontsize=10.0,
            fontweight="bold",
            color=group_to_palette[gid][0],
        )
        start_idx = end_idx + 1

    ax1.set_title("Exact Match và F1-score theo từng câu hỏi kiểm thử", fontsize=11.5, fontweight="bold", pad=14, loc="left")
    ax1.set_ylabel("Điểm", fontsize=10.5)
    ax1.set_xticks(x)
    ax1.set_xticklabels(q_codes, fontsize=9.5)
    ax1.set_ylim(y1_bottom, y1_top)
    ax1.set_xlim(-0.7, max(0.5, n_q - 0.3))
    ax1.grid(True, linestyle="-", alpha=0.25, color="#BDC3C7", zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    legend_handles = [
        Patch(facecolor="#2980B9", label="Exact Match"),
        Patch(facecolor="#85C1E9", label="F1 Score"),
    ]
    ax1.legend(
        handles=legend_handles,
        loc="lower right",
        bbox_to_anchor=(1.0, 1.01),
        ncol=2,
        frameon=True,
        facecolor="white",
        edgecolor="#D0D3D4",
        fontsize=9.5,
    )

    # --- Bottom Subplot: Trend Line Chart with Full Question Text ---
    ax2.plot(x, em_vals, color="#27AE60", linestyle="-", marker="o", linewidth=2.1, markersize=6, label="Exact Match", zorder=4)
    ax2.plot(x, f1_vals, color="#8E44AD", linestyle="--", marker="s", linewidth=2.0, markersize=6, label="F1 Score", zorder=4)
    ax2.fill_between(x, em_vals, f1_vals, color="#BDC3C7", alpha=0.22, zorder=1)

    y2_bottom = 0.52 if min_score >= 0.56 else 0.0
    y2_top = 1.09

    for idx, (ev, fv) in enumerate(zip(em_vals, f1_vals)):
        ax2.text(
            idx,
            min(y2_top - 0.02, ev + 0.022),
            f"{ev:.2f}",
            ha="center",
            va="bottom",
            fontsize=8.2,
            color="#1E8449",
            zorder=5,
        )

    long_xlabels = [f"{r['question_id']}: {_truncate_question(r['question'], 42)}" for r in qa_results]
    ax2.set_title("Biến thiên EM và F1 Score theo câu hỏi (kèm nội dung câu hỏi)", fontsize=11.5, fontweight="bold", pad=10)
    ax2.set_ylabel("Điểm", fontsize=10.5)
    ax2.set_xticks(x)
    ax2.set_xticklabels(long_xlabels, rotation=52, ha="right", fontsize=8.5)
    ax2.set_ylim(y2_bottom, y2_top)
    ax2.set_xlim(-0.5, max(0.5, n_q - 0.5))
    ax2.grid(True, linestyle="-", alpha=0.25, color="#BDC3C7", zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2_legend_loc = "lower left" if (min_score >= 0.72 and y2_bottom <= 0.55) else "upper left"
    if ax2_legend_loc == "upper left":
        ax2.set_ylim(y2_bottom, 1.24)
        ax2.legend(loc="upper left", ncol=2, frameon=True, facecolor="white", edgecolor="#D0D3D4", fontsize=9.5)
    else:
        ax2.legend(loc=ax2_legend_loc, frameon=True, facecolor="white", edgecolor="#D0D3D4", fontsize=9.5)

    plt.tight_layout(rect=[0, 0.02, 1, 0.94])
    plt.subplots_adjust(hspace=0.30)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return output_path


# ==============================================================================
# FORMAT HÌNH 5: Ablation Study Image Only vs Image + PaddleOCR (Hình 4.32)
# ==============================================================================

def plot_hinh_4_32_ablation_gemini_ocr(ablation_metrics: dict, output_path: str) -> str:
    """Render Hình 4.32 comparing Gemini extraction accuracy across 4 modes: Image Only, Raw OCR, Gated OCR, and OpenCV + Gated OCR."""
    configure_vietnamese_matplotlib()
    import matplotlib.pyplot as plt

    agg = ablation_metrics.get("aggregate", {})
    num_samples = ablation_metrics.get("num_samples", 20)
    runs = ablation_metrics.get("runs_per_condition", 2)

    categories = [
        "Tên cửa hàng\n(Store EM)",
        "Ngày xuất\n(Date EM)",
        "Tổng tiền\n(Total EM)",
        "Trung bình\n3 trường",
    ]
    keys = ["store_em_pct", "date_em_pct", "total_em_pct", "field_avg_pct"]

    fig, axes = plt.subplots(1, 2, figsize=(16.6, 6.8), dpi=300)
    fig.suptitle(
        f"Hình 4.32: Đối chứng Gemini Multimodal — Ảnh thô vs OCR thô vs OCR lọc tin cậy vs Ảnh qua OpenCV\n"
        f"(Tập SROIE2019: {num_samples} hóa đơn sạch & {num_samples} hóa đơn suy giảm chất lượng, cố định model, {runs} lượt/điều kiện)",
        fontsize=12.6,
        fontweight="bold",
        y=0.99,
        color="#17202A",
    )

    panels = [
        ("clean", f"Ảnh gốc sạch (Clean Scan — WER OCR: {agg.get('clean', {}).get('ocr_wer_pct', 0):.1f}%)"),
        ("degraded", f"Ảnh suy giảm chất lượng (Nghiêng, tối, mờ, nén JPEG — WER OCR: {agg.get('degraded', {}).get('ocr_wer_pct', 0):.1f}%)"),
    ]

    x = np.arange(len(categories))
    width = 0.19
    step = 0.20

    for ax, (cond_group, panel_title) in zip(axes, panels):
        g_data = agg.get(cond_group, {})
        img_only = g_data.get("image_only", {})
        img_raw = g_data.get("image_plus_ocr", {})
        img_gated = g_data.get("image_plus_gated_ocr", {})
        img_opencv = g_data.get("opencv_plus_gated_ocr", {})

        v_only = [float(img_only.get(k, 0.0)) for k in keys]
        v_raw = [float(img_raw.get(k, 0.0)) for k in keys]
        v_gated = [float(img_gated.get(k, 0.0)) for k in keys] if img_gated else [0.0] * len(keys)
        v_opencv = [float(img_opencv.get(k, 0.0)) for k in keys] if img_opencv else [0.0] * len(keys)

        b1 = ax.bar(
            x - 1.5 * step,
            v_only,
            width=width,
            color="#3498DB",
            edgecolor="white",
            linewidth=0.7,
            label="Chỉ gửi ảnh thô (Image Only)",
            zorder=3,
        )
        b2 = ax.bar(
            x - 0.5 * step,
            v_raw,
            width=width,
            color="#E74C3C",
            edgecolor="white",
            linewidth=0.7,
            label="Ảnh thô + OCR chưa lọc (Raw OCR)",
            zorder=3,
        )
        b3 = ax.bar(
            x + 0.5 * step,
            v_gated,
            width=width,
            color="#27AE60",
            edgecolor="white",
            linewidth=0.7,
            label="Ảnh thô + OCR lọc tin cậy (Gated OCR)",
            zorder=3,
        )
        b4 = ax.bar(
            x + 1.5 * step,
            v_opencv,
            width=width,
            color="#8E44AD",
            edgecolor="white",
            linewidth=0.7,
            label="Ảnh qua OpenCV + OCR lọc tin cậy",
            zorder=3,
        )

        bar_groups = [
            (b1, v_only, "#1F618D"),
            (b2, v_raw, "#B03A2E"),
            (b3, v_gated, "#1E8449"),
            (b4, v_opencv, "#6C3483"),
        ]
        for bars, vals, txt_color in bar_groups:
            for rect, val in zip(bars, vals):
                ax.text(
                    rect.get_x() + rect.get_width() / 2,
                    val + 1.5,
                    f"{val:.1f}%",
                    ha="center",
                    va="bottom",
                    rotation=90,
                    fontsize=8.2,
                    fontweight="bold",
                    color=txt_color,
                    zorder=5,
                )

        for idx in range(len(categories)):
            val1, val2, val3, val4 = v_only[idx], v_raw[idx], v_gated[idx], v_opencv[idx]
            diff_cv_vs_only = val4 - val1
            top_y = min(127.0, max(val1, val2, val3, val4) + 21.5)
            sign = "+" if diff_cv_vs_only > 0 else ""
            d_color = "#1E8449" if diff_cv_vs_only > 0 else ("#C0392B" if diff_cv_vs_only < 0 else "#566573")
            ax.text(
                x[idx],
                top_y,
                f"Δ(OpenCV−Ảnh thô): {sign}{diff_cv_vs_only:.1f}%",
                ha="center",
                va="bottom",
                fontsize=7.8,
                fontweight="bold",
                color=d_color,
                zorder=5,
            )

        ax.set_title(panel_title, fontsize=10.6, fontweight="bold", pad=12, color="#17202A")
        ax.set_ylabel("Tỉ lệ trích xuất chính xác - EM (%)", fontsize=10.5)
        ax.set_xticks(x)
        ax.set_xticklabels(categories, fontsize=9.8)
        ax.set_ylim(0, 136.0)
        ax.set_yticks([0, 20, 40, 60, 80, 100])
        ax.yaxis.grid(True, linestyle="--", alpha=0.4, color="#BDC3C7", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(
            loc="upper center",
            bbox_to_anchor=(0.5, -0.15),
            ncol=2,
            frameon=True,
            facecolor="white",
            edgecolor="#D0D3D4",
            fontsize=8.5,
        )

    plt.tight_layout(rect=[0, 0.02, 1, 0.90])
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return output_path
