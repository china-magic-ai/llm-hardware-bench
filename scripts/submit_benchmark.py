# -*- coding: utf-8 -*-
"""生成一条众包提交 JSON（community/submissions/<id>.json）。

三种来源档位（source_tier）：
  measured  = 实测：本仓库脚本在本机跑出，带 runs/<run_id>.json 证据
  community = 社区提交：外部工具/手动填报，需写清测试方法
  estimated = 推算：按规格估算，只作参考，不参与真实榜单排名

用法：
  python scripts/submit_benchmark.py --from-run 20261223-210140 --submit-by dejun.yu
  python scripts/submit_benchmark.py --from-csv --submit-by dejun.yu
  python scripts/submit_benchmark.py --template community
  python scripts/submit_benchmark.py --estimated --gpu "RTX 5060 Ti" --vram 15.9 \
      --ram 16 --model "Qwen4-35B-A3B" --quant UD-IQ2_XXS --tok-s 110 \
      --basis "按 15.9GB 显存 + 同卡实测中位数线性外推"
"""
import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

ROOT = Path(__file__).resolve().parent.parent
SUB_DIR = ROOT / "community" / "submissions"
SCHEMA_VERSION = 1
TIERS = ("measured", "community", "estimated")


def _safe_id(s):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(s or "")).strip("-")
    return s[:60] or "manual"


def _num(v):
    if v in ("", None):
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else round(f, 4)
    except (TypeError, ValueError):
        return None


def _empty_template(tier, submit_by=""):
    return {
        "schema_version": SCHEMA_VERSION,
        "id": "sub-" + datetime.now().strftime("%Y%m%d-%H%M%S"),
        "source_tier": tier,
        "submitted_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "submitted_by": submit_by,
        "hardware": {
            "gpu": "",
            "vram_gb": None,
            "ram_gb": None,
            "ram_type": "",
            "cpu": "",
            "os": "",
            "driver": "",
        },
        "model": {
            "name": "",
            "quant": "",
            "engine": "",
            "runtime": "",
            "ctx": None,
            "kv_cache": "",
            "speculative": False,
        },
        "metrics": {
            "tok_s": None,
            "pp_tok_s": None,
            "ttft_ms": None,
            "prompt_tokens": None,
            "gen_tokens": None,
            "runs": None,
            "vram_peak_gb": None,
            "acc_overall": None,
            "n_questions": None,
            "bank": "",
            "tier": "",
        },
        "cost": {
            "gpu_price_cny": None,
            "ram_price_cny": None,
        },
        "evidence": {
            "run_id": "",
            "run_json": "",
            "method": "",
            "note": "",
        },
        "license_agreement": "DCO",
    }


def from_run(run_id, submit_by="", data_dir=None):
    """从 runs/<run_id>.json + runs.csv 生成一条 measured 提交（自动剔除主机名等隐私字段）。"""
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    run_path = data_dir / "runs" / (str(run_id) + ".json")
    if not run_path.exists():
        raise FileNotFoundError("找不到测试明细: %s" % run_path)
    rec = json.loads(run_path.read_text(encoding="utf-8"))
    row = {}
    csv_path = data_dir / "runs.csv"
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("run_id") == str(run_id):
                    row = r
                    break

    hw = rec.get("hardware") or {}
    gpu = hw.get("gpu") or {}
    ram = hw.get("ram") or {}
    cpu = hw.get("cpu") or {}
    sp = rec.get("speed") or {}
    acc = rec.get("accuracy") or {}
    prices = rec.get("prices") or {}
    bank = acc.get("bank") or {}

    sub = _empty_template("measured", submit_by)
    sub["id"] = "sub-%s" % _safe_id(run_id)
    sub["submitted_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    sub["hardware"] = {
        "gpu": gpu.get("short_name") or gpu.get("name", ""),
        "vram_gb": _num(gpu.get("vram_gb")),
        "ram_gb": _num(ram.get("ram_gb_rounded") or ram.get("ram_gb")),
        "ram_type": ram.get("ram_type", ""),
        "cpu": cpu.get("name", ""),
        "os": (hw.get("os") or {}).get("name", "") if isinstance(hw.get("os"), dict) else str(hw.get("os") or ""),
        "driver": gpu.get("driver", ""),
    }
    runtime = str(sp.get("runtime", "") or "")
    engine = ""
    for name in ("Strata", "Basalt", "llama.cpp", "vLLM", "Ollama", "MLX", "SGLang"):
        if name.lower() in runtime.lower():
            engine = name
            break
    if not engine and re.search(r"\b[0-9a-f]{5,}-[0-9a-f]{5,}\b", runtime):
        engine = "llama.cpp"
    sub["model"] = {
        "name": common.guess_model_name(sp.get("model_path") or sp.get("model", "")),
        "quant": sp.get("quant", "") or row.get("quant", ""),
        "engine": engine,
        "runtime": runtime,
        "ctx": _num(sp.get("ctx")),
        "kv_cache": "",
        "speculative": False,
    }
    sub["metrics"] = {
        "tok_s": _num(sp.get("tok_s_median")),
        "pp_tok_s": _num(sp.get("pp_tok_s_median")),
        "ttft_ms": _num(sp.get("ttft_ms_median")),
        "prompt_tokens": _num(sp.get("prompt_tokens")),
        "gen_tokens": _num(sp.get("completion_tokens")),
        "runs": _num((sp.get("runs") or {}).get("repeat") if isinstance(sp.get("runs"), dict) else sp.get("runs")),
        "vram_peak_gb": None,
        "acc_overall": _num(acc.get("accuracy_pct")),
        "n_questions": _num(acc.get("total")),
        "bank": ("v%s-%s" % (bank.get("version", "?"), bank.get("tier", ""))) if bank else row.get("bank", ""),
        "tier": bank.get("tier", "") if bank else row.get("tier", ""),
    }
    gp = _num(prices.get("gpu_price_cny"))
    rp = _num(prices.get("ram_price_cny"))
    sub["cost"] = {
        "gpu_price_cny": gp if gp and gp > 0 else None,
        "ram_price_cny": rp if rp and rp > 0 else None,
    }
    sub["evidence"] = {
        "run_id": str(run_id),
        "run_json": "runs/%s.json" % run_id,
        "method": "scripts/run_all.py（本机实测，流式 decode 中位数）",
        "note": rec.get("label", ""),
    }
    return sub


def from_csv_last(submit_by="", data_dir=None):
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    csv_path = data_dir / "runs.csv"
    if not csv_path.exists():
        raise FileNotFoundError("找不到 runs.csv: %s" % csv_path)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("runs.csv 为空")
    return from_run(rows[-1]["run_id"], submit_by, data_dir)


def save(sub, out=None):
    out = Path(out) if out else SUB_DIR / (sub["id"] + ".json")
    if out.is_dir():
        out = out / (sub["id"] + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise FileExistsError("提交已存在，不覆盖：%s" % out)
    out.write_text(json.dumps(sub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="生成众包提交 JSON（三档来源标记）")
    ap.add_argument("--from-run", default="", help="从 runs/<run_id>.json 生成 measured 提交")
    ap.add_argument("--from-csv", action="store_true", help="从 runs.csv 最后一行生成 measured 提交")
    ap.add_argument("--template", choices=TIERS, default="", help="生成指定档位的空白填报模板")
    ap.add_argument("--estimated", action="store_true", help="从命令行参数生成 estimated 推算档")
    ap.add_argument("--submit-by", default="", help="署名（可选，默认匿名）")
    ap.add_argument("--out", default="", help="输出路径，默认 community/submissions/<id>.json")
    # community / estimated 填报参数
    ap.add_argument("--id", default="", help="自定义提交 ID（默认自动生成）")
    ap.add_argument("--gpu", default="", help="显卡型号")
    ap.add_argument("--vram", type=float, default=None, help="显存 GB")
    ap.add_argument("--ram", type=float, default=None, help="内存 GB")
    ap.add_argument("--ram-type", default="", help="内存代数，如 DDR5")
    ap.add_argument("--cpu", default="", help="CPU 型号")
    ap.add_argument("--os", default="", help="操作系统")
    ap.add_argument("--driver", default="", help="显卡驱动版本")
    ap.add_argument("--model", default="", help="模型名")
    ap.add_argument("--quant", default="", help="量化，如 UD-Q4_K_M")
    ap.add_argument("--engine", default="", help="推理引擎，如 llama.cpp / Ollama / vLLM")
    ap.add_argument("--runtime", default="", help="引擎版本或 build")
    ap.add_argument("--ctx", type=int, default=None, help="上下文长度")
    ap.add_argument("--kv-cache", default="", help="KV Cache 精度，如 q8_0")
    ap.add_argument("--mtp", action="store_true", help="开启投机解码 / MTP")
    ap.add_argument("--tok-s", type=float, default=None, help="生成速度 tok/s")
    ap.add_argument("--pp-tok-s", type=float, default=None, help="读题速度 tok/s")
    ap.add_argument("--ttft-ms", type=float, default=None, help="首字延迟 ms")
    ap.add_argument("--acc", type=float, default=None, help="题库准确率 %%（可选）")
    ap.add_argument("--n-questions", type=int, default=None, help="题库题数")
    ap.add_argument("--gpu-price", type=float, default=None, help="显卡价格 ¥（可选）")
    ap.add_argument("--ram-price", type=float, default=None, help="内存价格 ¥（可选）")
    ap.add_argument("--method", default="", help="测试方法 / 推算依据（community / estimated 必填）")
    ap.add_argument("--note", default="", help="备注")
    args = ap.parse_args()

    if args.from_run:
        sub = from_run(args.from_run, args.submit_by)
    elif args.from_csv:
        sub = from_csv_last(args.submit_by)
    elif args.template:
        sub = _empty_template(args.template, args.submit_by)
    elif args.estimated:
        sub = _empty_template("estimated", args.submit_by)
    else:
        ap.error("请指定 --from-run / --from-csv / --template / --estimated 之一")

    if args.template or args.estimated:
        if args.id:
            sub["id"] = _safe_id(args.id)
        elif args.template:
            sub["id"] = "sub-%s-%s" % (args.template, datetime.now().strftime("%Y%m%d-%H%M%S"))
        else:
            sub["id"] = "est-%s-%s" % (_safe_id(args.gpu or "gpu"), datetime.now().strftime("%Y%m%d-%H%M%S"))
        for k, v in [
            ("gpu", args.gpu), ("vram_gb", args.vram), ("ram_gb", args.ram),
            ("ram_type", args.ram_type), ("cpu", args.cpu), ("os", args.os), ("driver", args.driver),
        ]:
            sub["hardware"][k] = v
        for k, v in [
            ("name", args.model), ("quant", args.quant), ("engine", args.engine),
            ("runtime", args.runtime), ("ctx", args.ctx), ("kv_cache", args.kv_cache),
        ]:
            sub["model"][k] = v
        sub["model"]["speculative"] = bool(args.mtp)
        for k, v in [
            ("tok_s", args.tok_s), ("pp_tok_s", args.pp_tok_s), ("ttft_ms", args.ttft_ms),
            ("acc_overall", args.acc), ("n_questions", args.n_questions),
        ]:
            sub["metrics"][k] = v
        sub["cost"]["gpu_price_cny"] = args.gpu_price
        sub["cost"]["ram_price_cny"] = args.ram_price
        sub["evidence"]["method"] = args.method
        sub["evidence"]["note"] = args.note

    p = save(sub, args.out or None)
    print("[submit] 已生成 %s 提交: %s" % (sub["source_tier"], p))
    print("[submit] 提交前请跑校验: python scripts/validate_submission.py %s" % p)


if __name__ == "__main__":
    main()
