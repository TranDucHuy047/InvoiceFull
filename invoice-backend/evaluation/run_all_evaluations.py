"""Convenience CLI wrapper to run OCR benchmark (4.17-4.20), Hybrid RAG/QA benchmark (4.30-4.31), or both."""

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Chạy toàn bộ thực nghiệm đánh giá OCR + Hybrid Vector Search Weaviate + Multimodal RAG."
    )
    parser.add_argument(
        "--only",
        choices=("all", "ocr", "rag"),
        default="all",
        help="Chọn chạy 'ocr' (Hình 4.17-4.20), 'rag' (Hình 4.30-4.31), hoặc 'all' (mặc định).",
    )
    parser.add_argument("--sroie-dir", default=r"D:\D\Invoice\Dataset\SROIE2019\test")
    parser.add_argument("--funsd-dir", default=r"D:\D\Invoice\Dataset\FUNSD\testing_data")
    parser.add_argument("--num-samples", type=int, default=20)
    parser.add_argument("--alpha", type=float, default=0.5)
    parser.add_argument("--mode", choices=("concise", "full_chat"), default="concise")
    parser.add_argument("--qa-runs", type=int, default=1)
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()

    py_exe = sys.executable

    if args.only in ("all", "ocr"):
        ocr_cmd = [
            py_exe,
            str(SCRIPT_DIR / "eval_ocr_benchmark.py"),
            "--sroie-dir",
            args.sroie_dir,
            "--funsd-dir",
            args.funsd_dir,
            "--num-samples",
            str(args.num_samples),
        ]
        print(f"[*] Chạy OCR Benchmark: {' '.join(ocr_cmd)}")
        rc = subprocess.call(ocr_cmd)
        if rc != 0:
            return rc

    if args.only in ("all", "rag"):
        rag_cmd = [
            py_exe,
            str(SCRIPT_DIR / "eval_rag_qa_benchmark.py"),
            "--alpha",
            str(args.alpha),
            "--mode",
            args.mode,
            "--qa-runs",
            str(args.qa_runs),
            "--delay",
            str(args.delay),
        ]
        if args.skip_ingest:
            rag_cmd.append("--skip-ingest")
        if args.cleanup:
            rag_cmd.append("--cleanup")
        print(f"[*] Chạy RAG & QA Benchmark: {' '.join(rag_cmd)}")
        rc = subprocess.call(rag_cmd)
        if rc != 0:
            return rc

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
