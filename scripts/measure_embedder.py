"""Measure the real embedder's memory and latency on representative text (no network).

python -m scripts.measure_embedder --models E:/ideaxis-artifacts/models --threads 2
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

SAMPLE = (
    "Show HN: A lightweight tool that turns lecture recordings into searchable notes for students. "
    "It runs locally, supports offline mode and exports flashcards. Built with Python and React. "
)


def rss_bytes() -> int:
    """Resident memory of this process, without a third-party dependency."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(Counters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return int(counters.PeakWorkingSetSize)
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--documents", type=int, default=128)
    args = parser.parse_args()
    baseline = rss_bytes()
    started = time.perf_counter()
    from services.kb.embedding import FastEmbedEmbedder

    embedder = FastEmbedEmbedder(args.models, threads=args.threads, batch_size=args.batch)
    load_seconds = time.perf_counter() - started
    after_load = rss_bytes()
    documents = [f"{SAMPLE} Variant {i}. " * 4 for i in range(args.documents)]
    started = time.perf_counter()
    vectors = embedder.embed_documents(documents)
    doc_seconds = time.perf_counter() - started
    peak = rss_bytes()
    latencies = []
    for i in range(20):
        started = time.perf_counter()
        embedder.embed_query(f"note taking app for students {i}")
        latencies.append((time.perf_counter() - started) * 1000)
    report = {
        "model": embedder.version,
        "dimension": len(vectors[0]),
        "threads": args.threads,
        "batch_size": args.batch,
        "load_seconds": round(load_seconds, 2),
        "rss_mib_before": round(baseline / 2**20, 1),
        "peak_rss_mib_after_load": round(after_load / 2**20, 1),
        "peak_rss_mib_after_documents": round(peak / 2**20, 1),
        "documents": args.documents,
        "documents_per_second": round(args.documents / doc_seconds, 2),
        "query_latency_ms_median": round(statistics.median(latencies), 1),
        "query_latency_ms_p95": round(sorted(latencies)[18], 1),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
