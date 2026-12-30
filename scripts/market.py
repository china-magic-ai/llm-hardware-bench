# -*- coding: utf-8 -*-
"""跑分市场：拉取众包榜单、按本机配置计算相似度、给出优化建议、一键上传成绩。

纯标准库，供 panel_server.py 调用，也可单独命令行调试：
  python scripts/market.py --show
  python scripts/market.py --show --no-online
"""
import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
import common
import submit_benchmark

DEFAULT_REPO = "china-magic-ai/llm-hardware-bench"
PAGES_JSON = "https://china-magic-ai.github.io/llm-hardware-bench/leaderboard.json"


def _num(v):
    if v in ("", None):
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else round(f, 2)
    except (TypeError, ValueError):
        return None


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def _gpu_family(s):
    s = str(s or "")
    m = re.search(r"\b(\d{3,4})\s*(ti|super|xt|pro)?\b", s, re.I)
    if not m:
        return ""
    return (m.group(1) + (m.group(2) or "")).lower()


def _gpu_brand(s):
    s = str(s or "").lower()
    if "nvidia" in s or "rtx" in s or "gtx" in s:
        return "nvidia"
    if "radeon" in s or "rx " in s or "amd" in s:
        return "amd"
    if "apple" in s or "m1" in s or "m2" in s or "m3" in s or "m4" in s:
        return "apple"
    return ""


def _cpu_brand(s):
    s = str(s or "").lower()
    for k in ("intel", "amd", "apple", "qualcomm"):
        if k in s:
            return k
    return ""


def _http_get(url, timeout=3):
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "User-Agent": "llm-hardware-bench-market/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def load_board(data_dir=None, online=True, timeout=3):
    """返回 (rows, meta, origin)。在线优先，离线回退本地聚合结果。"""
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    meta = {"origin": "local", "generated_at": "", "total": 0, "counts": {}}
    if online:
        try:
            d = _http_get(PAGES_JSON, timeout=timeout)
            if isinstance(d, dict) and isinstance(d.get("rows"), list):
                meta.update(origin="online", generated_at=d.get("generated_at", ""),
                            total=d.get("total", len(d["rows"])), counts=d.get("counts") or {})
                return d["rows"], meta, "online"
        except Exception:
            pass
    for p in (data_dir / "community" / "leaderboard.json",
              data_dir / "docs" / "leaderboard.json",
              ROOT / "community" / "leaderboard.json"):
        try:
            if p.exists():
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d.get("rows"), list):
                    meta.update(origin="local", generated_at=d.get("generated_at", ""),
                                total=d.get("total", len(d["rows"])), counts=d.get("counts") or {})
                    return d["rows"], meta, "local"
        except Exception:
            continue
    return [], meta, "empty"


def similarity(local_hw, row):
    """返回 (score 0-100, bucket same/near/other, detail_dict)。"""
    lg = str(local_hw.get("gpu") or "")
    rg = str(row.get("gpu") or "")
    lfam, rfam = _gpu_family(lg), _gpu_family(rg)
    lbrand, rbrand = _gpu_brand(lg), _gpu_brand(rg)
    ln, rn = _norm(lg), _norm(rg)
    same_gpu = bool(lfam and rfam and lfam == rfam and (not lbrand or not rbrand or lbrand == rbrand))
    if not same_gpu and ln and rn and (ln in rn or rn in ln):
        same_gpu = True

    lv, rv = _num(local_hw.get("vram_gb")), _num(row.get("vram_gb"))
    lm, rm = _num(local_hw.get("ram_gb")), _num(row.get("ram_gb"))
    vram_diff = abs(lv - rv) if (lv is not None and rv is not None) else None
    ram_diff = abs(lm - rm) if (lm is not None and rm is not None) else None

    if same_gpu and (vram_diff is None or vram_diff <= 1.0) and (ram_diff is None or ram_diff <= 8):
        bucket = "same"
    elif same_gpu or (vram_diff is not None and vram_diff <= 2.0 and
                      (ram_diff is None or ram_diff <= 16)) or (lfam and rfam and lfam == rfam):
        bucket = "near"
    else:
        bucket = "other"

    score = 0.0
    score += 45 if same_gpu else (25 if (lfam and rfam and lfam == rfam) else 0)
    if vram_diff is None:
        score += 10
    else:
        score += max(0.0, 20.0 - vram_diff * 6.0)
    if ram_diff is None:
        score += 7
    else:
        score += max(0.0, 15.0 - ram_diff * 0.4)
    score += 5 if (_cpu_brand(local_hw.get("cpu")) and
                   _cpu_brand(local_hw.get("cpu")) == _cpu_brand(row.get("cpu"))) else 0
    lm_name = str(local_hw.get("model") or "")
    rm_name = str(row.get("model") or "")
    if lm_name and rm_name and (_norm(lm_name) == _norm(rm_name) or _norm(lm_name) in _norm(rm_name)):
        score += 10
    if local_hw.get("quant") and str(local_hw.get("quant")).lower() == str(row.get("quant") or "").lower():
        score += 5
    score = round(max(0.0, min(100.0, score)), 1)
    return score, bucket, {"same_gpu": same_gpu, "vram_diff": vram_diff, "ram_diff": ram_diff}


def annotate(rows, local_hw):
    out = []
    for r in rows:
        x = dict(r)
        score, bucket, detail = similarity(local_hw, r)
        x["_sim"] = score
        x["_bucket"] = bucket
        x["_detail"] = detail
        out.append(x)
    out.sort(key=lambda r: (-r["_sim"], -(r.get("tok_s") or 0)))
    return out


def _median(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    n = len(vals)
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def insights(rows, local_hw):
    """按相似配置给出软件/硬件/量化优化建议。"""
    out = []
    peers = [r for r in rows if r.get("_bucket") in ("same", "near") and r.get("source_tier") != "estimated"]
    if not peers:
        out.append({"type": "empty", "title": "还没有相近配置的成绩",
                    "text": "上传你的成绩或邀请同卡用户提交后，这里会自动对比同配置最高速度并给出优化方向。"})
        return out

    # 1) 同 GPU + 同模型 + 同量化：软件优化空间
    groups = {}
    for r in peers:
        k = (_gpu_family(r.get("gpu")), _norm(r.get("model")), str(r.get("quant") or "").lower(), r.get("ctx"))
        groups.setdefault(k, []).append(r)
    for k, g in groups.items():
        if len(g) < 2:
            continue
        vals = [r.get("tok_s") for r in g if r.get("tok_s")]
        if len(vals) < 2:
            continue
        best, mid = max(vals), _median(vals)
        if mid and best > mid * 1.08:
            top = max(g, key=lambda r: r.get("tok_s") or 0)
            out.append({
                "type": "software", "title": "软件优化空间约 %.0f%%" % ((best / mid - 1) * 100),
                "text": "同卡同模型同量化下，最高 %.1f tok/s（%s，驱动 %s / runtime %s），中位 %.1f tok/s。"
                        "可对照检查 KV Cache 精度、投机解码 MTP、llama.cpp 构建与驱动版本。"
                        % (best, top.get("submitted_by") or "匿名", top.get("driver") or "-",
                           top.get("runtime") or "-", mid),
            })

    # 2) 同模型跨显存/内存：硬件升级收益
    by_model = {}
    for r in peers:
        k = (_norm(r.get("model")), str(r.get("quant") or "").lower())
        by_model.setdefault(k, []).append(r)
    for k, g in by_model.items():
        if len(g) < 2:
            continue
        vals = [r.get("tok_s") for r in g if r.get("tok_s")]
        vrams = [r.get("vram_gb") for r in g if r.get("vram_gb")]
        rams = [r.get("ram_gb") for r in g if r.get("ram_gb")]
        if len(vals) >= 2 and (max(vals) > min(vals) * 1.15):
            hi = max(g, key=lambda r: r.get("tok_s") or 0)
            lo = min(g, key=lambda r: r.get("tok_s") or 0)
            hw_note = []
            if vrams and max(vrams) > min(vrams):
                hw_note.append("显存 %.0f→%.0f GB" % (min(vrams), max(vrams)))
            if rams and max(rams) > min(rams):
                hw_note.append("内存 %.0f→%.0f GB" % (min(rams), max(rams)))
            out.append({
                "type": "hardware", "title": "硬件配置差异明显（%.0f%%）" % ((hi["tok_s"] / max(lo["tok_s"], 0.1) - 1) * 100),
                "text": "相近配置组里 %s 跑 %.1f tok/s，%s 跑 %.1f tok/s；配置差异：%s。"
                        "可据此判断加内存或换大显存显卡的收益。"
                        % (hi.get("gpu") or "?", hi["tok_s"], lo.get("gpu") or "?", lo["tok_s"],
                           " / ".join(hw_note) or "其他软硬件差异"),
            })

    # 3) 同 GPU 跨量化：速度与准确率权衡
    by_gpu = {}
    for r in peers:
        k = _gpu_family(r.get("gpu"))
        by_gpu.setdefault(k, []).append(r)
    for k, g in by_gpu.items():
        quants = {str(r.get("quant") or "") for r in g if r.get("quant")}
        if len(quants) >= 2 and len(g) >= 2:
            top = max(g, key=lambda r: r.get("tok_s") or 0)
            acc_hi = max((r for r in g if r.get("acc_overall")),
                         key=lambda r: r.get("acc_overall") or 0, default=None)
            if acc_hi and acc_hi.get("quant") != top.get("quant"):
                out.append({
                    "type": "quant", "title": "量化权衡参考",
                    "text": "同卡 %s 下，%s 速度最高 %.1f tok/s，%s 准确率最高 %.1f%%（%.1f tok/s），"
                            "可按业务对速度与质量的权重选量化。"
                            % (top.get("gpu") or "?", top.get("quant") or "?", top.get("tok_s") or 0,
                               acc_hi.get("quant") or "?", acc_hi.get("acc_overall") or 0, acc_hi.get("tok_s") or 0),
                })

    if not out:
        best = max(peers, key=lambda r: r.get("tok_s") or 0)
        out.append({
            "type": "baseline", "title": "当前可比最高：%.1f tok/s" % (best.get("tok_s") or 0),
            "text": "%s（%s / %s / %s）由 %s 提交。继续积累同配置样本后会自动生成优化建议。"
                    % (best.get("gpu") or "?", best.get("vram_gb") or "?", best.get("ram_gb") or "?",
                       best.get("quant") or "?", best.get("submitted_by") or "匿名"),
        })
    return out[:6]


def local_runs(data_dir=None, limit=12):
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    p = data_dir / "runs.csv"
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows[-limit:][::-1]:
        out.append({
            "run_id": r.get("run_id", ""),
            "time": r.get("time", ""),
            "label": r.get("label", ""),
            "gpu": r.get("gpu", ""),
            "ram_gb": _num(r.get("ram_gb")),
            "model": r.get("model", ""),
            "quant": r.get("quant", ""),
            "tok_s": _num(r.get("tok_s")),
            "acc_overall": _num(r.get("acc_overall")),
        })
    return out


def build_submission(run_id, submit_by="", note="", data_dir=None):
    sub = submit_benchmark.from_run(run_id, submit_by, data_dir)
    if note:
        sub["evidence"]["note"] = note
    return sub


def _token(tokens_file=None):
    p = Path(tokens_file) if tokens_file else (ROOT / ".secrets" / "github_token")
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8").strip()


def _gh_api(method, path, token, data=None):
    url = "https://api.github.com" + path
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=raw, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "llm-hardware-bench-market/1.0",
    })
    if raw is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read().decode("utf-8", errors="replace")
        return r.status, (json.loads(body) if body.strip() else {})


def sanitize_run(run_id, data_dir=None):
    """生成可公开的运行证据（删除 hostname / 逐题输出，模型路径改文件名）。"""
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    src = data_dir / "runs" / (str(run_id) + ".json")
    if not src.exists():
        return None
    d = json.loads(src.read_text(encoding="utf-8"))
    if (d.get("hardware") or {}).get("hostname"):
        backup = data_dir / ".workbuddy" / "private_runs" / (str(run_id) + ".json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (d.get("hardware") or {}).pop("hostname", None)
    for sec in ("speed", "accuracy"):
        obj = d.get(sec)
        if isinstance(obj, dict):
            if obj.get("model_path"):
                obj["model_path"] = Path(str(obj["model_path"])).name
            if sec == "accuracy":
                obj.pop("items", None)
                obj.pop("wrong", None)
    dst = data_dir / "runs" / (str(run_id) + ".json")
    dst.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dst


def upload_pr(sub, token=None, repo=DEFAULT_REPO, extra_files=None):
    """通过 GitHub API 建分支 + 提交 JSON + 开 PR。返回 {'ok':..., 'pr_url':...}。"""
    token = token or _token()
    if not token:
        return {"ok": False, "error": "未配置 GitHub Token，请把 token 写入仓库 .secrets/github_token（已 gitignore）"}
    try:
        _, repo_info = _gh_api("GET", "/repos/" + repo, token)
        base = repo_info.get("default_branch") or "main"
        _, ref = _gh_api("GET", "/repos/%s/git/ref/heads/%s" % (repo, base), token)
        sha = ref["object"]["sha"]
        branch = "submission/" + re.sub(r"[^a-zA-Z0-9_-]+", "-", sub["id"])[:50]
        try:
            _gh_api("POST", "/repos/%s/git/refs" % repo, token,
                    {"ref": "refs/heads/" + branch, "sha": sha})
        except urllib.error.HTTPError as e:
            if e.code != 422:  # 分支已存在则复用
                raise
        import base64
        path = "community/submissions/%s.json" % sub["id"]
        files = [(path, (json.dumps(sub, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))]
        for ep in (extra_files or []):
            ep = Path(ep)
            if ep.exists():
                rel = "runs/%s" % ep.name
                files.append((rel, ep.read_bytes()))
        for rel, raw in files:
            _gh_api("PUT", "/repos/%s/contents/%s" % (repo, rel), token, {
                "message": "feat: 提交本机跑分 %s" % sub["id"],
                "content": base64.b64encode(raw).decode("ascii"),
                "branch": branch,
            })
        m = sub["metrics"]
        h = sub["hardware"]
        body = ("### 跑分提交\n\n"
                "- 显卡：%s（显存 %s GB） · 内存：%s GB %s\n"
                "- 模型：%s · 量化：%s · 上下文：%s\n"
                "- 速度：**%s tok/s** · TTFT：%s ms · 准确率：%s%%\n"
                "- 证据：`%s`\n\n"
                "- [x] 本人本机实测，已剔除主机名等隐私字段\n"
                "- [x] 同意以 MIT 许可发布（DCO）\n"
                % (h.get("gpu") or "?", h.get("vram_gb") or "?", h.get("ram_gb") or "?", h.get("ram_type") or "",
                   sub["model"].get("name") or "?", sub["model"].get("quant") or "?", sub["model"].get("ctx") or "?",
                   m.get("tok_s") or "?", m.get("ttft_ms") or "?", m.get("acc_overall") or "?",
                   sub["evidence"].get("run_json") or ""))
        _, pr = _gh_api("POST", "/repos/%s/pulls" % repo, token, {
            "title": "跑分提交：%s · %s · %s tok/s" % (
                sub["id"], h.get("gpu") or "?", m.get("tok_s") or "?"),
            "head": branch, "base": base, "body": body,
        })
        return {"ok": True, "pr_url": pr.get("html_url", ""), "branch": branch,
                "file": path, "submission_id": sub["id"]}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        return {"ok": False, "error": "GitHub API HTTP %s: %s" % (e.code, detail)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def market_payload(data_dir=None, online=True, refresh=False, local_hw=None):
    data_dir = Path(data_dir) if data_dir else common.DATA_DIR
    rows, meta, origin = load_board(data_dir, online=online, timeout=2 if not refresh else 6)
    if local_hw is None:
        from panel_server import hardware_summary  # 延迟导入，避免循环依赖
        local_hw = hardware_summary()
    else:
        local_hw = dict(local_hw)
    local_hw["model"] = ""
    local_hw["quant"] = ""
    # 用最近一条本机实测补全模型/量化，便于同模型加权
    runs = local_runs(data_dir)
    if runs:
        local_hw["model"] = runs[0].get("model") or ""
        local_hw["quant"] = runs[0].get("quant") or ""
    annotated = annotate(rows, local_hw)
    counts = {"same": 0, "near": 0, "other": 0}
    for r in annotated:
        counts[r["_bucket"]] += 1
    return {
        "local_hw": local_hw,
        "meta": meta,
        "origin": origin,
        "counts": counts,
        "rows": annotated,
        "insights": insights(annotated, local_hw),
        "runs": runs,
        "token_ready": bool(_token()),
        "repo": DEFAULT_REPO,
        "issue_url": "https://github.com/%s/issues/new?template=benchmark-submission.yml" % DEFAULT_REPO,
    }


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="跑分市场调试")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--no-online", action="store_true")
    args = ap.parse_args()
    p = market_payload(online=not args.no_online)
    print(json.dumps({k: v for k, v in p.items() if k != "rows"}, ensure_ascii=False, indent=2))
    for r in p["rows"][:10]:
        print("  %5.1f %-5s %s | %s | %s tok/s | %s" % (
            r["_sim"], r["_bucket"], r.get("gpu"), r.get("quant"), r.get("tok_s"), r.get("submitted_by")))


if __name__ == "__main__":
    main()
