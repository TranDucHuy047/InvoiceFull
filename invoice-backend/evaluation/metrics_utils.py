"""Pure-Python / NumPy evaluation metrics for OCR (WER, Accuracy), Hybrid Retrieval (P@K, R@K), and QA (EM, Token F1)."""

from collections import Counter
import re
import unicodedata
from typing import Iterable, List, Optional, Sequence, Tuple


def configure_vietnamese_matplotlib() -> None:
    """Configure non-interactive Agg backend and Unicode-capable sans-serif fonts for Vietnamese labels."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI", "Tahoma"]
    plt.rcParams["axes.unicode_minus"] = False


def tokenize_ocr_words(text: str) -> List[str]:
    """Tokenize OCR or ground-truth text into normalized word tokens for Levenshtein WER."""
    if not text:
        return []
    text_nfc = unicodedata.normalize("NFC", str(text)).lower()
    # Separate punctuation glued to tokens (colons, semicolons, brackets, asterisks) while keeping dates/amounts/codes
    text_nfc = re.sub(r"([:;\(\)\[\]\*])", " ", text_nfc)
    raw_tokens = text_nfc.split()
    tokens: List[str] = []
    for tok in raw_tokens:
        # Preserve internal punctuation like dates (07/09/2026), amounts (60,000), and codes (PEGIV-1030531)
        cleaned = re.sub(r"^[^\w]+|[^\w]+$", "", tok, flags=re.UNICODE)
        if cleaned:
            tokens.append(cleaned)
    return tokens


def levenshtein_word_ops(ref_words: Sequence[str], hyp_words: Sequence[str]) -> Tuple[int, int, int, int, int]:
    """Compute optimal word-level Levenshtein alignment counts (S, D, I, C, N)."""
    n = len(ref_words)
    m = len(hyp_words)

    if n == 0:
        return 0, 0, m, 0, 0
    if m == 0:
        return 0, n, 0, 0, n

    # Store (cost, subs, dels, ins, correct) in rolling rows to keep O(m) memory
    prev = [(j, 0, 0, j, 0) for j in range(m + 1)]
    for i in range(1, n + 1):
        curr = [(i, 0, i, 0, 0)] + [(0, 0, 0, 0, 0)] * m
        r_tok = ref_words[i - 1]
        for j in range(1, m + 1):
            h_tok = hyp_words[j - 1]
            # Substitution or Match
            cost_diag, s_d, d_d, i_d, c_d = prev[j - 1]
            if r_tok == h_tok:
                cand_diag = (cost_diag, s_d, d_d, i_d, c_d + 1)
            else:
                cand_diag = (cost_diag + 1, s_d + 1, d_d, i_d, c_d)

            # Deletion from reference
            cost_up, s_u, d_u, i_u, c_u = prev[j]
            cand_up = (cost_up + 1, s_u, d_u + 1, i_u, c_u)

            # Insertion into hypothesis
            cost_left, s_l, d_l, i_l, c_l = curr[j - 1]
            cand_left = (cost_left + 1, s_l, d_l, i_l + 1, c_l)

            best = cand_diag
            if cand_up[0] < best[0]:
                best = cand_up
            if cand_left[0] < best[0]:
                best = cand_left
            curr[j] = best
        prev = curr

    _, subs, dels, ins, corr = prev[m]
    return subs, dels, ins, corr, n


def compute_wer_accuracy(ref_text: str, hyp_text: str) -> dict:
    """Compute word-level WER (%) and OCR Accuracy (%) using Levenshtein S/D/I/C/N counts."""
    ref_words = tokenize_ocr_words(ref_text)
    hyp_words = tokenize_ocr_words(hyp_text)
    subs, dels, ins, corr, n = levenshtein_word_ops(ref_words, hyp_words)

    if n <= 0:
        return {
            "S": subs,
            "D": dels,
            "I": ins,
            "C": corr,
            "N": 0,
            "hyp_len": len(hyp_words),
            "wer_pct": 0.0,
            "accuracy_pct": 100.0 if len(hyp_words) == 0 else 0.0,
            "word_correct_rate_pct": 100.0 if len(hyp_words) == 0 else 0.0,
        }

    wer_ratio = (subs + dels + ins) / float(n)
    wer_pct = wer_ratio * 100.0
    accuracy_pct = max(0.0, (1.0 - wer_ratio) * 100.0)
    wcr_pct = (corr / float(n)) * 100.0

    return {
        "S": subs,
        "D": dels,
        "I": ins,
        "C": corr,
        "N": n,
        "hyp_len": len(hyp_words),
        "wer_pct": round(wer_pct, 4),
        "accuracy_pct": round(accuracy_pct, 4),
        "word_correct_rate_pct": round(wcr_pct, 4),
    }


def _aggregate_group(samples: Sequence[dict]) -> dict:
    """Compute micro (weighted by reference words N) and macro WER/Accuracy before vs after."""
    if not samples:
        return {
            "count": 0,
            "total_ref_words": 0,
            "wer_before_pct": 0.0,
            "wer_after_pct": 0.0,
            "wer_macro_before_pct": 0.0,
            "wer_macro_after_pct": 0.0,
            "wer_rel_change_pct": 0.0,
            "accuracy_before_pct": 0.0,
            "accuracy_after_pct": 0.0,
            "accuracy_macro_before_pct": 0.0,
            "accuracy_macro_after_pct": 0.0,
            "accuracy_rel_change_pct": 0.0,
            "accuracy_diff_pp": 0.0,
        }

    total_n = sum(s["before"]["N"] for s in samples)
    err_before = sum(s["before"]["S"] + s["before"]["D"] + s["before"]["I"] for s in samples)
    err_after = sum(s["after"]["S"] + s["after"]["D"] + s["after"]["I"] for s in samples)

    wer_before = (err_before / float(total_n) * 100.0) if total_n > 0 else 0.0
    wer_after = (err_after / float(total_n) * 100.0) if total_n > 0 else 0.0
    acc_before = max(0.0, 100.0 - wer_before) if total_n > 0 else 0.0
    acc_after = max(0.0, 100.0 - wer_after) if total_n > 0 else 0.0

    wer_macro_before = sum(s["before"]["wer_pct"] for s in samples) / float(len(samples))
    wer_macro_after = sum(s["after"]["wer_pct"] for s in samples) / float(len(samples))
    acc_macro_before = sum(s["before"]["accuracy_pct"] for s in samples) / float(len(samples))
    acc_macro_after = sum(s["after"]["accuracy_pct"] for s in samples) / float(len(samples))

    wer_rel_change = ((wer_after - wer_before) / wer_before * 100.0) if wer_before > 0 else 0.0
    acc_rel_change = ((acc_after - acc_before) / acc_before * 100.0) if acc_before > 0 else 0.0

    return {
        "count": len(samples),
        "total_ref_words": total_n,
        "wer_before_pct": round(wer_before, 2),
        "wer_after_pct": round(wer_after, 2),
        "wer_macro_before_pct": round(wer_macro_before, 2),
        "wer_macro_after_pct": round(wer_macro_after, 2),
        "wer_rel_change_pct": round(wer_rel_change, 2),
        "accuracy_before_pct": round(acc_before, 2),
        "accuracy_after_pct": round(acc_after, 2),
        "accuracy_macro_before_pct": round(acc_macro_before, 2),
        "accuracy_macro_after_pct": round(acc_macro_after, 2),
        "accuracy_rel_change_pct": round(acc_rel_change, 2),
        "accuracy_diff_pp": round(acc_after - acc_before, 2),
    }


def aggregate_ocr_metrics(sample_results: Sequence[dict]) -> dict:
    """Aggregate OCR metrics separately for SROIE2019, FUNSD, and overall combined corpus."""
    sroie_samples = [s for s in sample_results if str(s.get("dataset", "")).upper().startswith("SROIE")]
    funsd_samples = [s for s in sample_results if str(s.get("dataset", "")).upper().startswith("FUNSD")]
    return {
        "sroie": _aggregate_group(sroie_samples),
        "funsd": _aggregate_group(funsd_samples),
        "overall": _aggregate_group(list(sample_results)),
    }


def _strip_vietnamese_diacritics(text: str) -> str:
    s = str(text).replace("đ", "d").replace("Đ", "d")
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")


def _try_parse_canonical_number(norm_text: str) -> Optional[float]:
    """Parse canonical numeric values from Vietnamese/English currency strings (e.g. 60.000đ, 28,464,000, 170.00)."""
    s = norm_text.strip()
    s = re.sub(r"\b(đồng|vnd|vnđ|rm|usd|đ|d)\b", "", s, flags=re.IGNORECASE)
    s = s.replace("đ", "").replace("$", "").strip()
    if not s or not re.fullmatch(r"-?\d[\d.,\s]*", s):
        return None
    s = s.replace(" ", "")

    # Disambiguate thousand separators vs decimals (e.g. 60.000 vs 170.00)
    if re.fullmatch(r"-?\d{1,3}([.,]\d{3})+", s):
        return float(s.replace(".", "").replace(",", ""))
    if re.fullmatch(r"-?\d+[.,]\d{1,2}", s):
        return float(s.replace(",", "."))
    if s.count(".") == 1 and s.count(",") == 0:
        return float(s)
    if s.count(",") == 1 and s.count(".") == 0:
        return float(s.replace(",", "."))
    try:
        return float(s.replace(",", "").replace(".", ""))
    except ValueError:
        return None


def normalize_qa_answer(text: str, strip_diacritics: bool = False) -> str:
    """Normalize predicted or ground-truth answer strings for fair EM & Token F1 scoring."""
    if not text:
        return ""
    s = unicodedata.normalize("NFC", str(text))
    # Remove Markdown decorators
    s = re.sub(r"\*\*|\*|__|`|~~", "", s)
    s = s.strip().lower()
    if strip_diacritics:
        s = _strip_vietnamese_diacritics(s)

    # Remove trailing currency units or punctuation for standalone numeric consistency
    s = re.sub(r"(\d)\s*(?:vnđ|vnd|đồng|đ)\b", r"\1", s)
    s = re.sub(r"(\d)\s*đ(?=$|[\s.,;!?])", r"\1", s)

    # Canonicalize standalone numbers inside text (e.g. 60,000 -> 60000; 170.00 -> 170)
    num_val = _try_parse_canonical_number(s)
    if num_val is not None:
        if abs(num_val - round(num_val)) < 1e-6:
            return str(int(round(num_val)))
        return f"{num_val:g}"

    # Remove outer punctuation and collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(" .,:;\"'()[]{}")
    return re.sub(r"\s+", " ", s).strip()


def _qa_tokens(text: str) -> List[str]:
    norm = normalize_qa_answer(text)
    if not norm:
        return []
    # Keep slash/hyphen/ampersand-joined identifiers readable while splitting spaces & punctuation
    cleaned = re.sub(r"(?<![\w])[^\w]+|[^\w]+(?![\w])", " ", norm, flags=re.UNICODE)
    tokens: List[str] = []
    for t in cleaned.split():
        # Strip thousand separators from numeric tokens inside multi-word answers
        num_val = _try_parse_canonical_number(t)
        if num_val is not None:
            tokens.append(str(int(round(num_val))) if abs(num_val - round(num_val)) < 1e-6 else f"{num_val:g}")
        else:
            tokens.append(t)
    return tokens


def compute_exact_match(prediction: str, ground_truths: Iterable[str]) -> float:
    """Return 1.0 if normalized prediction exactly matches any normalized ground-truth alias, else 0.0."""
    pred_norm = normalize_qa_answer(prediction)
    pred_nodia = normalize_qa_answer(prediction, strip_diacritics=True)
    pred_num = _try_parse_canonical_number(pred_norm)

    for gt in ground_truths:
        gt_norm = normalize_qa_answer(gt)
        gt_nodia = normalize_qa_answer(gt, strip_diacritics=True)
        if pred_norm and pred_norm == gt_norm:
            return 1.0
        if pred_nodia and pred_nodia == gt_nodia:
            return 1.0
        gt_num = _try_parse_canonical_number(gt_norm)
        if pred_num is not None and gt_num is not None and abs(pred_num - gt_num) < 1e-6:
            return 1.0
    return 0.0


def compute_token_f1(prediction: str, ground_truths: Iterable[str]) -> float:
    """Compute SQuAD-style max Token F1-score against ground-truth answer aliases."""
    pred_tokens = _qa_tokens(prediction)
    best_f1 = 0.0
    for gt in ground_truths:
        gt_tokens = _qa_tokens(gt)
        if not pred_tokens and not gt_tokens:
            return 1.0
        if not pred_tokens or not gt_tokens:
            continue
        common = Counter(pred_tokens) & Counter(gt_tokens)
        num_same = sum(common.values())
        if num_same == 0:
            continue
        precision = num_same / float(len(pred_tokens))
        recall = num_same / float(len(gt_tokens))
        f1 = (2.0 * precision * recall) / (precision + recall)
        if f1 > best_f1:
            best_f1 = f1
    return round(best_f1, 4)


def compute_precision_recall_at_k(
    retrieved_doc_ids: Sequence[str],
    target_doc_id: str,
    total_relevant_in_corpus: int,
    ks: Sequence[int] = (1, 2, 3, 4, 5),
) -> dict:
    """Compute Precision@K and Recall@K across K values for a ranked retrieval list."""
    denom_rel = max(1, int(total_relevant_in_corpus))
    precision_at_k = {}
    recall_at_k = {}
    for k in ks:
        top_k = list(retrieved_doc_ids[:k])
        hits = sum(1 for doc_id in top_k if doc_id == target_doc_id)
        precision_at_k[str(k)] = round(hits / float(k), 4)
        recall_at_k[str(k)] = round(hits / float(denom_rel), 4)
    return {
        "precision_at_k": precision_at_k,
        "recall_at_k": recall_at_k,
    }
