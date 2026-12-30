# -*- coding: utf-8 -*-
"""归档一次测试：把 hw / speed / accuracy 三份结果合成一条记录，
写入 data/runs/<run_id>.json（全量）并追加到 data/runs.csv（汇总表）。仅依赖标准库。
"""
import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

CSV_FIELDS = [
    "run_id", "time", "label", "bank", "tier", "gpu", "gpu_price_cny", "vram_gb", "ram_gb", "ram_type",
    "ram_price_cny", "cpu", "model", "quant", "ctx", "max_input_tokens", "tok_s", "ttft_ms", "pp_tok_s",
    "acc_overall", "acc_math", "acc_knowledge", "acc_chinese", "acc_logic", "acc_code",
    "acc_instruction", "n_questions", "driver", "runtime",
    "tok_per_1k_gpu", "tok_per_1k_total",
]
ACC_CATS = ["math", "knowledge", "chinese", "logic", "code", "instruction"]


def build_record(hw, speed, acc, label="", data_dir=common.DATA_DIR):
    data_dir = Path(data_dir)
    prices = common.load_prices(data_dir)
    gpu = (hw or {}).get("gpu") or {}
    ram = (hw or {}).get("ram") or {}
    cpu = (hw or {}).get("cpu") or {}
    speed = speed or {}
    acc = acc or {}

    gpu_price_row = common.match_gpu_price(prices, gpu.get("name", ""), gpu.get("vram_gb"))
    ram_price_row = common.match_ram_price(prices, ram.get("ram_gb_rounded") or ram.get("ram_gb"),
                                          ram.get("ram_type"))
    gpu_price = common.price_of(gpu_price_row)
    ram_price = common.price_of(ram_price_row)

    tok_s = float(speed.get("tok_s_median") or 0)
    by_cat = acc.get("by_category") or {}
    now = datetime.now()
    ctx = speed.get("ctx", "")
    # 最大输入 = 上下文总长 - 预留输出（准确率测试用的 max_tokens；没跑准确率则用测速的 max_tokens）
    reserve = acc.get("max_tokens") or speed.get("max_tokens") or 0
    try:
        max_input = int(ctx) - int(reserve) if ctx != "" else ""
        if max_input <= 0:
            max_input = ""
    except (TypeError, ValueError):
        max_input = ""
    rec = {
        "run_id": now.strftime("%Y%m%d-%H%M%S"),
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "label": label or "",
        "hardware": hw or {},
        "speed": speed or {},
        "accuracy": acc or {},
        "prices": {
            "gpu_price_cny": gpu_price,
            "gpu_price_key": (gpu_price_row or {}).get("key", ""),
            "gpu_price_date": (gpu_price_row or {}).get("date", ""),
            "ram_price_cny": ram_price,
            "ram_price_key": (ram_price_row or {}).get("key", ""),
            "ram_price_date": (ram_price_row or {}).get("date", ""),
        },
    }
    bank = acc.get("bank") or {}
    bank_tag = ("v%s-%s" % (bank.get("version", "?"), bank.get("tier", ""))) if bank else ""
    row = {
        "run_id": rec["run_id"],
        "time": rec["time"],
        "label": rec["label"],
        "bank": bank_tag,
        "tier": bank.get("tier", "") if bank else "",
        "gpu": gpu.get("short_name") or gpu.get("name", ""),
        "gpu_price_cny": gpu_price or "",
        "vram_gb": gpu.get("vram_gb") or "",
        "ram_gb": ram.get("ram_gb_rounded") or ram.get("ram_gb") or "",
        "ram_type": ram.get("ram_type", ""),
        "ram_price_cny": ram_price or "",
        "cpu": cpu.get("name", ""),
        "model": common.guess_model_name(speed.get("model_path") or speed.get("model", "")),
        "quant": speed.get("quant", ""),
        "ctx": ctx,
        "max_input_tokens": max_input,
        "tok_s": tok_s or "",
        "ttft_ms": speed.get("ttft_ms_median", ""),
        "pp_tok_s": speed.get("pp_tok_s_median", ""),
        "acc_overall": acc.get("accuracy_pct", ""),
        "n_questions": acc.get("total", ""),
        "driver": gpu.get("driver", ""),
        "runtime": speed.get("runtime", ""),
    }
    for cat in ACC_CATS:
        row["acc_" + cat] = round(by_cat.get(cat, {}).get("accuracy", 0) * 100, 1) if by_cat.get(cat, {}).get("total") else ""
    if tok_s and gpu_price > 0:
        row["tok_per_1k_gpu"] = round(tok_s / (gpu_price / 1000.0), 2)
    if tok_s and (gpu_price + ram_price) > 0:
        row["tok_per_1k_total"] = round(tok_s / ((gpu_price + ram_price) / 1000.0), 2)
    return rec, row


def save_record(rec, row, data_dir=common.DATA_DIR):
    data_dir = Path(data_dir)
    runs_dir = data_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    full_path = runs_dir / (rec["run_id"] + ".json")
    full_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = data_dir / "runs.csv"
    if csv_path.exists():
        # 老版本 CSV 列可能不同（例如缺少 bank 列）：先迁移表头，避免追加行错位
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            old_fields = rd.fieldnames or []
            old_rows = list(rd)
        if old_fields != CSV_FIELDS:
            with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
                w.writeheader()
                for r in old_rows:
                    w.writerow({k: r.get(k, "") for k in CSV_FIELDS})
    exists = csv_path.exists()
    with csv_path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        if not exists:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in CSV_FIELDS})
    return str(full_path), str(csv_path)


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="把一次测试结果归档到 runs.csv / runs/<id>.json")
    ap.add_argument("--hw", required=True)
    ap.add_argument("--speed", default="")
    ap.add_argument("--acc", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--data-dir", default=str(common.DATA_DIR))
    args = ap.parse_args()

    def _load(p):
        return json.loads(Path(p).read_text(encoding="utf-8")) if p else {}

    rec, row = build_record(_load(args.hw), _load(args.speed), _load(args.acc), args.label, args.data_dir)
    full_path, csv_path = save_record(rec, row, args.data_dir)
    print("[record] 已归档:", full_path)
    print("[record] 汇总表:", csv_path)
    print("[record] GPU=%s (¥%s) | 内存=%sGB %s (¥%s) | tok/s=%s | 准确率=%s%%" % (
        row["gpu"], row["gpu_price_cny"] or "未维护", row["ram_gb"], row["ram_type"],
        row["ram_price_cny"] or "未维护", row["tok_s"], row["acc_overall"]))


if __name__ == "__main__":
    main()
