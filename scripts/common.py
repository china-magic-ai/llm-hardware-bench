# -*- coding: utf-8 -*-
"""公共工具：路径、HTTP、模型信息推断、价格库匹配。仅依赖 Python 标准库。"""
import csv
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent   # 工作区根目录
DATA_DIR = SKILL_DIR                                  # 所有数据（prices.csv / runs.csv / runs/ / report.html）都放根目录
QUESTIONS_PATH = SKILL_DIR / "questions.json"
DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"


def setup_stdout():
    """Windows 控制台默认 GBK，统一改成 utf-8 避免中文输出报错。"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def norm_base_url(url):
    url = (url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not url.endswith("/v1"):
        url = url + "/v1"
    return url


def root_of(base_url):
    b = norm_base_url(base_url)
    return b[:-3]


def http_json(url, payload=None, timeout=60):
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", errors="replace")
    return json.loads(body)


def list_models(base_url, timeout=8):
    j = http_json(norm_base_url(base_url) + "/models", timeout=timeout)
    return [m.get("id") for m in (j.get("data") or []) if isinstance(m, dict) and m.get("id")]


def get_props(base_url, timeout=8):
    for suffix in ("/props", "/v1/props"):
        try:
            j = http_json(root_of(base_url) + suffix, timeout=timeout)
            if isinstance(j, dict):
                return j
        except Exception:
            continue
    return {}


_QUANT_PATTERNS = [
    r"(?:UD-)?IQ\d+_[A-Z0-9]+(?:_[A-Z0-9]+)?",
    r"Q\d+_K_[SML]",
    r"Q\d+_K",
    r"Q\d+_\d+",
    r"BF16|FP16|F16|FP8|MXFP4",
]


def guess_quant(text):
    """从文件名 / 模型名推断量化精度，如 IQ2_XXS / Q4_K_M。"""
    if not text:
        return ""
    t = str(text)
    for pat in _QUANT_PATTERNS:
        m = re.search(pat, t, re.I)
        if m:
            return m.group(0).upper()
    return ""


def guess_model_name(path_or_name):
    if not path_or_name:
        return ""
    s = str(path_or_name).replace("\\", "/").split("/")[-1]
    s = re.sub(r"\.gguf$", "", s, flags=re.I)
    s = re.sub(r"[-_.]?\d{5}-of-\d{5}$", "", s)
    return s


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def load_csv(path):
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_prices(data_dir=DATA_DIR):
    rows = load_csv(Path(data_dir) / "prices.csv")
    out = []
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items() if k}
        if not r.get("type") or not r.get("key"):
            continue
        out.append(r)
    return out


def _price_value(r):
    try:
        return float(str(r.get("price_cny", "")).replace(",", ""))
    except Exception:
        return 0.0


def match_gpu_price(rows, gpu_name, vram_gb=None):
    """按型号核心串 + 显存容量匹配显卡价格；多条取日期最新的。"""
    n = _slug(gpu_name)
    ncap = int(round(float(vram_gb))) if vram_gb else None
    cands = []
    for r in rows:
        if r.get("type", "").lower() not in ("gpu", "显卡"):
            continue
        key = r["key"]
        m = re.search(r"(\d+)\s*G(?:B)?", key, re.I)
        cap = int(m.group(1)) if m else None
        core = _slug(re.sub(r"\d+\s*G(?:B)?", "", key, flags=re.I))
        if core and core in n and (cap is None or ncap is None or cap == ncap):
            cands.append(r)
    if not cands:
        return None
    cands.sort(key=lambda r: r.get("date", ""), reverse=True)
    return cands[0]


def match_ram_price(rows, total_gb, mem_type=None):
    """按总容量匹配内存价格（key 形如 '32GB DDR5 6000'）。"""
    cap = int(round(float(total_gb))) if total_gb else None
    cands = []
    for r in rows:
        if r.get("type", "").lower() not in ("ram", "memory", "内存"):
            continue
        key = r["key"]
        m = re.search(r"(\d+)\s*G", key, re.I)
        if not m or (cap is not None and int(m.group(1)) != cap):
            continue
        if mem_type:
            mt = re.search(r"DDR\d", key, re.I)
            if mt and mt.group(0).upper() != str(mem_type).upper():
                continue
        cands.append(r)
    if not cands:
        return None
    cands.sort(key=lambda r: r.get("date", ""), reverse=True)
    return cands[0]


def price_of(row):
    if not row:
        return 0.0
    v = _price_value(row)
    return v if v > 0 else 0.0


def now_str():
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
