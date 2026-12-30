# -*- coding: utf-8 -*-
"""把 GitHub Issue 表单内容转成 community/submissions/<id>.json。

用法：
  python scripts/issue_to_submission.py --issue-body-file issue.md --issue-number 123
  python scripts/issue_to_submission.py --issue-body-file issue.md --issue-number 123 --out path.json

表单标题与字段的映射见 FIELD_MAP；与 .github/ISSUE_TEMPLATE/benchmark-submission.yml 保持一致。
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import submit_benchmark as sb

FIELD_MAP = {
    "来源档位": ("source_tier", "str"),
    "署名": ("submitted_by", "str"),
    "显卡型号": ("hardware.gpu", "str"),
    "显存 (GB)": ("hardware.vram_gb", "num"),
    "内存 (GB)": ("hardware.ram_gb", "num"),
    "内存代数": ("hardware.ram_type", "str"),
    "CPU 型号": ("hardware.cpu", "str"),
    "显卡驱动版本": ("hardware.driver", "str"),
    "模型名称": ("model.name", "str"),
    "量化精度": ("model.quant", "str"),
    "推理引擎": ("model.engine", "str"),
    "上下文长度 (tokens)": ("model.ctx", "num"),
    "KV Cache 精度": ("model.kv_cache", "str"),
    "投机解码": ("model.speculative", "check"),
    "生成速度 tok/s（必填）": ("metrics.tok_s", "num"),
    "读题速度 PP tok/s": ("metrics.pp_tok_s", "num"),
    "首字延迟 TTFT (ms)": ("metrics.ttft_ms", "num"),
    "题库准确率 (%)": ("metrics.acc_overall", "num"),
    "测试方法 / 推算依据": ("evidence.method", "str"),
    "本仓库 run_id（measured 档必填）": ("evidence.run_id", "str"),
    "备注": ("evidence.note", "str"),
    "贡献许可": ("license_agreement", "dco"),
}


def _set(data, dotted, value):
    parts = dotted.split(".")
    o = data
    for p in parts[:-1]:
        o = o.setdefault(p, {})
    o[parts[-1]] = value


def parse_issue_body(body):
    """按 '### 标题' 切分 GitHub Issue 表单正文，返回 {中文标题: 值}。"""
    blocks = re.split(r"(?m)^###\s+", str(body or ""))
    out = {}
    for b in blocks[1:]:
        lines = b.splitlines()
        title = lines[0].strip()
        val = "\n".join(lines[1:]).strip()
        val = re.sub(r"(?m)^_No response_\s*$", "", val).strip()
        out[title] = val
    return out


def convert(body, issue_number=0):
    raw = parse_issue_body(body)
    tier = raw.get("来源档位", "community").strip()
    if tier not in sb.TIERS:
        tier = "community"
    sub = sb._empty_template(tier, raw.get("署名", "").strip())
    sid = "sub-issue-%s-%s" % (issue_number or datetime.now().strftime("%Y%m%d%H%M%S"),
                               datetime.now().strftime("%Y%m%d"))
    sub["id"] = sb._safe_id(sid)
    sub["submitted_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    for title, (path, kind) in FIELD_MAP.items():
        if title not in raw:
            continue
        val = raw[title]
        if kind == "str":
            v = val.strip()
        elif kind == "num":
            v = sb._num(val.splitlines()[0].strip()) if val else None
        elif kind == "check":
            v = bool(re.search(r"\[[xX]\]", val))
        elif kind == "dco":
            v = "DCO" if "我确认有权分享" in val else ""
        else:
            v = val.strip()
        if v not in ("", None, False):
            _set(sub, path, v)
    sub["source_tier"] = tier
    if sub["evidence"].get("run_id") and not sub["evidence"].get("run_json"):
        sub["evidence"]["run_json"] = "runs/%s.json" % sub["evidence"]["run_id"]
    return sub


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="将 Issue 表单正文转换为众包提交 JSON")
    ap.add_argument("--issue-body-file", required=True)
    ap.add_argument("--issue-number", type=int, default=0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    body = Path(args.issue_body_file).read_text(encoding="utf-8")
    sub = convert(body, args.issue_number)
    p = sb.save(sub, args.out or None)
    print("[issue] 已生成 %s 提交: %s" % (sub["source_tier"], p))


if __name__ == "__main__":
    main()
