# -*- coding: utf-8 -*-
"""校验众包提交 JSON（community/submissions/*.json）。供本地与 GitHub Actions 共用。

用法：
  python scripts/validate_submission.py                 # 校验整个 community/submissions/
  python scripts/validate_submission.py path/a.json     # 校验指定文件（可多个）

校验内容：schema、三档来源标记、数值范围、实测证据、隐私字段、重复 ID。
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

ROOT = Path(__file__).resolve().parent.parent
SUB_DIR = ROOT / "community" / "submissions"
RUNS_DIR = ROOT / "runs"
TIERS = ("measured", "community", "estimated")
FORBIDDEN_KEYS = {"hostname", "host_name", "mac_address", "mac", "serial", "serial_number",
                  "api_key", "apikey", "token", "password", "user_path"}
ID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,80}$")


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _check_range(errs, obj, key, lo, hi, label, required=False):
    v = obj.get(key)
    if v in (None, ""):
        if required:
            errs.append("%s 必填" % label)
        return
    f = _num(v)
    if f is None:
        errs.append("%s 必须是数字，实际 %r" % (label, v))
    elif not (lo <= f <= hi):
        errs.append("%s 超出合理范围 [%s, %s]：%s" % (label, lo, hi, f))


def validate_one(path, check_filename=True):
    """返回 (errors, warnings, data)。"""
    errs, warns = [], []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        return ["JSON 解析失败: %s" % e], [], None
    if not isinstance(data, dict):
        return ["根节点必须是 JSON 对象"], [], None

    if data.get("schema_version") != 1:
        errs.append("schema_version 必须是 1")
    sid = str(data.get("id") or "")
    if not ID_RE.match(sid):
        errs.append("id 不合法（只允许字母/数字/_/-，3-80 字符）: %r" % sid)
    if check_filename and Path(path).stem != sid:
        errs.append("文件名 %s 与 id %s 不一致" % (Path(path).name, sid))

    tier = data.get("source_tier")
    if tier not in TIERS:
        errs.append("source_tier 必须是 %s 之一，实际 %r" % ("/".join(TIERS), tier))

    def walk(o, prefix=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if str(k).lower() in FORBIDDEN_KEYS:
                    errs.append("含隐私字段 %s%s" % (prefix, k))
                walk(v, prefix + str(k) + ".")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, prefix + "%d." % i)

    walk(data)

    hw = data.get("hardware") or {}
    md = data.get("model") or {}
    mt = data.get("metrics") or {}
    ev = data.get("evidence") or {}
    cost = data.get("cost") or {}
    if not isinstance(hw, dict) or not isinstance(md, dict) or not isinstance(mt, dict) or not isinstance(ev, dict):
        errs.append("hardware / model / metrics / evidence 必须是对象")
        return errs, warns, data

    if not str(hw.get("gpu") or "").strip():
        errs.append("hardware.gpu 必填")
    _check_range(errs, hw, "vram_gb", 0, 2048, "hardware.vram_gb")
    _check_range(errs, hw, "ram_gb", 0, 8192, "hardware.ram_gb")
    if not str(md.get("name") or "").strip():
        errs.append("model.name 必填")
    if not str(md.get("quant") or "").strip():
        errs.append("model.quant 必填")
    _check_range(errs, md, "ctx", 256, 10_000_000, "model.ctx")
    _check_range(errs, mt, "tok_s", 0.1, 100000, "metrics.tok_s", required=True)
    _check_range(errs, mt, "pp_tok_s", 0, 100000, "metrics.pp_tok_s")
    _check_range(errs, mt, "ttft_ms", 0, 600000, "metrics.ttft_ms")
    _check_range(errs, mt, "runs", 1, 1000, "metrics.runs")
    _check_range(errs, mt, "acc_overall", 0, 100, "metrics.acc_overall")
    _check_range(errs, mt, "n_questions", 1, 100000, "metrics.n_questions")
    _check_range(errs, cost, "gpu_price_cny", 0, 1_000_000, "cost.gpu_price_cny")
    _check_range(errs, cost, "ram_price_cny", 0, 1_000_000, "cost.ram_price_cny")

    method = str(ev.get("method") or "").strip()
    if tier == "measured":
        rid = str(ev.get("run_id") or "").strip()
        if not rid:
            errs.append("measured 档必须填写 evidence.run_id（指向 runs/<run_id>.json）")
        else:
            run_path = RUNS_DIR / (rid + ".json")
            if run_path.exists():
                try:
                    orig = json.loads(run_path.read_text(encoding="utf-8"))
                    orig_tok = _num((orig.get("speed") or {}).get("tok_s_median"))
                    sub_tok = _num(mt.get("tok_s"))
                    if orig_tok and sub_tok and abs(orig_tok - sub_tok) / orig_tok > 0.01:
                        errs.append("measured 的 tok_s=%s 与原始 %s 不一致（%.2f）" % (sub_tok, run_path.name, orig_tok))
                except Exception as e:
                    warns.append("原始运行文件读取失败: %s" % e)
            else:
                errs.append("runs/%s.json 不在仓库中，measured 档必须附带可交叉核验的原始运行证据" % rid)
        if not method:
            warns.append("measured 建议填写 evidence.method 说明测试命令")
    elif tier == "community":
        if len(method) < 8:
            errs.append("community 档必须写清 evidence.method（测试工具/命令/参数，≥8 字）")
    elif tier == "estimated":
        if len(method) < 8:
            errs.append("estimated 档必须写清 evidence.method（推算依据，≥8 字）")

    # 文本隐私提醒：不要出现本机绝对路径
    blob = json.dumps(ev, ensure_ascii=False)
    if re.search(r"([A-Za-z]:\\|/Users/|/home/)", blob):
        warns.append("evidence 中疑似包含本机绝对路径，建议删除后再提交")

    if data.get("license_agreement") != "DCO":
        warns.append("未声明 license_agreement=DCO（贡献许可将不清晰，影响后续商业化/融资）")
    return errs, warns, data


def check_outliers(loaded):
    """同显卡+同模型+同量化+同上下文分组，速度显著高于中位数时告警供人工复核。

    仅提示不阻断 CI：合法的新优化（如换驱动、开 MTP）也可能带来大幅提升。
    """
    groups = {}
    for path, data in loaded:
        if not data or data.get("source_tier") == "estimated":
            continue
        hw, md, mt = data.get("hardware") or {}, data.get("model") or {}, data.get("metrics") or {}
        tok = _num(mt.get("tok_s"))
        if tok is None:
            continue
        key = (
            " ".join(str(hw.get("gpu") or "").lower().split()),
            " ".join(str(md.get("name") or "").lower().split()),
            " ".join(str(md.get("quant") or "").lower().split()),
            str(md.get("ctx") or ""),
        )
        if not all(key[:3]):
            continue
        groups.setdefault(key, []).append((path.name, tok))
    warns = []
    for items in groups.values():
        if len(items) < 3:
            continue
        vals = sorted(v for _, v in items)
        mid = vals[len(vals) // 2]
        if mid <= 0:
            continue
        for name, tok in items:
            if tok > mid * 2.5:
                warns.append("[%s] 离群告警: tok_s=%s 高于同配置组中位数 %s（%.1fx，%d 条样本），请人工复核后再合并"
                             % (name, tok, mid, tok / mid, len(items)))
    return warns


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="校验众包提交 JSON")
    ap.add_argument("files", nargs="*", help="待校验文件；不传则校验 community/submissions/ 下全部")
    args = ap.parse_args()
    files = [Path(p) for p in args.files] if args.files else (
        sorted(SUB_DIR.glob("*.json")) if SUB_DIR.exists() else [])
    if not files:
        print("[validate] 暂无提交文件（%s）" % SUB_DIR)
        return 0

    total_err, total_warn, ids, loaded = 0, 0, {}, []
    for p in files:
        errs, warns, data = validate_one(p)
        loaded.append((p, data))
        if data and data.get("id"):
            sid = data["id"]
            if sid in ids:
                errs.append("重复 id（与 %s 冲突）" % ids[sid])
            else:
                ids[sid] = str(p)
        for w in warns:
            print("  [WARN] %s: %s" % (p.name, w))
        for e in errs:
            print("  [FAIL] %s: %s" % (p.name, e))
        total_err += len(errs)
        total_warn += len(warns)
    for w in check_outliers(loaded):
        print("  [WARN] %s" % w)
        total_warn += 1
    print("[validate] 共 %d 个提交，%d 个错误，%d 个警告" % (len(files), total_err, total_warn))
    return 1 if total_err else 0


if __name__ == "__main__":
    sys.exit(main())
