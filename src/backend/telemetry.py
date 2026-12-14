import math
import time
from collections import deque
from contextlib import contextmanager

import psutil

from src.backend import config

# Rutele pe care le măsurăm și numele lor în /metrics
TRACKED = {
    ("POST", "/api/v1/documents/upload"): "upload",
    ("POST", "/api/v1/search"): "search",
    ("POST", "/api/v1/qa/ask"): "qa",
}
MAX_SAMPLES = 1000  # păstrăm doar ultimele 1000 de măsurători

_started = time.time()
_process = psutil.Process()
_process.cpu_percent(interval=None)  # prima apelare pornește măsurătoarea
psutil.cpu_percent(interval=None, percpu=True)

_idle_ram_mb = round(_process.memory_info().rss / 1024 / 1024, 1)  # RAM în repaus (la pornire)

_counts = {name: 0 for name in TRACKED.values()}
_samples = {name: deque(maxlen=MAX_SAMPLES) for name in TRACKED.values()}
_peak_ram_mb = {name: 0.0 for name in TRACKED.values()}
_stage_samples = {}
_ingested_kb = 0.0
_ingest_seconds = 0.0


def _ram_mb():
    return _process.memory_info().rss / 1024 / 1024


def resources() -> dict:
    """RAM și CPU în acest moment, în forma cerută de TelemetryMetrics (contract)."""
    return {
        "ram_used_mb": round(_ram_mb(), 1),
        "ram_percent": round(_process.memory_percent(), 1),
        "cpu_percent": min(100.0, _process.cpu_percent(interval=None)),
    }


def _average(samples):
    values = list(samples)
    return round(sum(values) / len(values), 1) if values else None


def summary() -> dict:
    """Cifrele pentru TelemetrySummaryDTO (GET /telemetry/summary).

    Etapa de regăsire se măsoară cu `stage("search")`, iar sinteza cu `stage("synthesis")`
    (când colegii o adaugă); până atunci media sintezei rămâne None.
    """
    toate = [ms for samples in _samples.values() for ms in samples]
    return {
        "recent_operations": len(toate),
        "avg_retrieval_ms": _average(_stage_samples.get("search", [])),
        "avg_synthesis_ms": _average(_stage_samples.get("synthesis", [])),
        "p95_total_ms": _percentile(toate, 95) if toate else None,
        "current_ram_used_mb": round(_ram_mb(), 1),
        "current_cpu_percent": min(100.0, _process.cpu_percent(interval=None)),
    }


def health_numbers() -> dict:
    """Cifrele de sistem cerute de HealthResponseDTO (contract)."""
    return {
        "ram_used_mb": round(_ram_mb(), 1),
        "ram_total_mb": round(psutil.virtual_memory().total / 1024 / 1024, 1),
        "cpu_percent": min(100.0, _process.cpu_percent(interval=None)),
        "uptime_seconds": round(time.time() - _started, 1),
        "index_size_bytes": _dir_size(config.INDEX_DIR),
    }


def record(method: str, path: str, ms: float):
    """Apelată din app.py după fiecare cerere."""
    name = TRACKED.get((method, path))
    if name is None:
        return
    _counts[name] += 1
    _samples[name].append(ms)
    _peak_ram_mb[name] = max(_peak_ram_mb[name], _ram_mb())


def record_ingest(size_bytes: int, ms: float):
    """Apelată la fiecare upload reușit, pentru viteza de ingestie."""
    global _ingested_kb, _ingest_seconds
    _ingested_kb += size_bytes / 1024
    _ingest_seconds += ms / 1000


@contextmanager
def stage(name: str):
    """Măsoară o etapă: `with telemetry.stage("embedding"): ...`"""
    start = time.perf_counter()
    try:
        yield
    finally:
        samples = _stage_samples.setdefault(name, deque(maxlen=MAX_SAMPLES))
        samples.append((time.perf_counter() - start) * 1000)


def _percentile(values, p):
    """Cel mai apropiat rang: valoarea sub care se află p% din măsurători."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(p / 100 * len(ordered)) - 1)
    return round(ordered[index], 1)


def _summary(samples):
    values = list(samples)
    return {
        "avg": round(sum(values) / len(values), 1) if values else 0.0,
        "p50": _percentile(values, 50),
        "p95": _percentile(values, 95),
    }


def _dir_size(path):
    total = 0
    if path.exists():
        for item in path.rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                continue
    return total


def _storage():
    documents = 0
    if config.UPLOAD_DIR.exists():
        for item in config.UPLOAD_DIR.iterdir():
            try:
                if item.is_file() and item.suffix not in (".json", ".tmp"):
                    documents += item.stat().st_size
            except OSError:
                continue
    index = _dir_size(config.INDEX_DIR)
    return {
        "documents_bytes": documents,
        "index_bytes": index,
        "index_to_documents_ratio": round(index / documents, 2) if documents else 0.0,
    }


def snapshot():
    return {
        "uptime_s": round(time.time() - _started),
        "requests": dict(_counts),
        "latency_ms": {name: _summary(samples) for name, samples in _samples.items()},
        "stages_ms": {name: _summary(samples) for name, samples in _stage_samples.items()},
        "ingest": {
            "total_kb": round(_ingested_kb, 1),
            "kb_per_s": round(_ingested_kb / _ingest_seconds, 1) if _ingest_seconds else 0.0,
        },
        "ram_mb": round(_ram_mb(), 1),
        "ram_mb_idle": _idle_ram_mb,
        "ram_mb_peak": {name: round(value, 1) for name, value in _peak_ram_mb.items()},
        "cpu_percent": _process.cpu_percent(interval=None),
        "cpu_percent_per_core": psutil.cpu_percent(interval=None, percpu=True),
        "storage": _storage(),
    }
