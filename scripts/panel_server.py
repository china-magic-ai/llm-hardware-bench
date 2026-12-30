# -*- coding: utf-8 -*-
"""本机评测控制台：浏览器里选模型量化版本、选题库档位，一键启动 llama-server 并跑 run_all.py。
仅依赖 Python 标准库，默认监听 127.0.0.1:8010，模型服务默认 127.0.0.1:8080。
启动：双击根目录 start_panel.bat，或 python scripts/panel_server.py
"""
import argparse
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
import common
import hw
import market
import report
import submit_benchmark

DATA_DIR = Path(os.environ.get("LLMBENCH_DATA_DIR") or common.DATA_DIR)
LLM_ROOT = Path(os.environ.get("LLM_DIR", str(ROOT / "llm")))
LLAMA_DIR = LLM_ROOT / "llama.cpp"
LLAMA_EXE = LLAMA_DIR / "llama-server.exe"
MODELS_DIR = LLM_ROOT / "models"
PORT = int(os.environ.get("LLM_PORT", "8080"))
BASE_URL = "http://127.0.0.1:%d/v1" % PORT
HEALTH_URL = "http://127.0.0.1:%d/health" % PORT
ALIAS = "local"

# 与 start_llm.bat 保持一致（换模型/显卡参数时两处同步）
CTX = 16384
ACC_MAX_TOKENS = 2048
LLAMA_ARGS = [
    "-ngl", "99",
    "-ncmoe", "0",
    "-ot", "per_layer_token_embd=CPU",
    "-c", str(CTX),
    "-fa", "on",
    "--spec-type", "draft-mtp",
    "--spec-draft-n-max", "2",
    "-ctk", "q8_0", "-ctv", "q8_0",
    "--load-mode", "mmap",
    "--lazy-mode", "on",
    "--jinja",
    "--temp", "0.7", "--top-p", "0.8", "--top-k", "20", "--min-p", "0.0", "--presence-penalty", "1.5",
    "--host", "127.0.0.1", "--port", str(PORT),
]

TIERS = [
    {"key": "core", "name": "core · 标准 180 题（默认，约 10 分钟）"},
    {"key": "quick", "name": "quick · 快速 60 题（约 3 分钟）"},
    {"key": "full", "name": "full · 完整 480 题（约 25-35 分钟）"},
    {"key": "basic", "name": "basic · 基础 48 题（约 30 秒）"},
]

_LOCK = threading.RLock()
_JOB = {"state": "idle", "step": "空闲", "log": [], "started_at": 0.0, "finished_at": 0.0,
        "tier": "", "model": "", "cancel": False, "result": None}
_JOB_PROC = None
_SERVER_PROC = None
_SERVER_LOGF = None
_HW_CACHE = {"ts": 0.0, "data": None}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _http_json(url, timeout=3):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def _health_ok(timeout=2):
    try:
        req = urllib.request.Request(HEALTH_URL)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _normpath(p):
    try:
        return os.path.normcase(os.path.abspath(str(p)))
    except Exception:
        return str(p)


def server_status():
    st = {"running": False, "model_path": "", "quant": "", "alias": "", "ctx": ""}
    if not _health_ok():
        return st
    st["running"] = True
    props = common.get_props(BASE_URL, timeout=3)
    mp = props.get("model_path") or ""
    st["model_path"] = mp
    st["quant"] = common.guess_quant(mp)
    st["alias"] = props.get("model_alias") or props.get("alias") or ""
    gen = props.get("default_generation_settings") or {}
    st["ctx"] = gen.get("n_ctx") or props.get("n_ctx") or ""
    return st


def _model_total_size(path):
    name = path.name
    m = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", name, re.I)
    if m:
        prefix = name[:m.start()]
        total = m.group(2)
        size = 0
        for p in path.parent.glob("%s-*-of-%s.gguf" % (prefix, total)):
            try:
                size += p.stat().st_size
            except OSError:
                pass
        return size or path.stat().st_size
    return path.stat().st_size


def _find_mmproj(model_path):
    cands = sorted(model_path.parent.glob("*mmproj*.gguf"))
    if cands:
        return cands[0]
    cands = sorted(MODELS_DIR.glob("*mmproj*.gguf"))
    if cands:
        for c in cands:
            if "bf16" in c.name.lower():
                return c
        return cands[0]
    return None


def discover_models():
    """扫描 models 目录 下的 Qwen4 系列 GGUF（跳过 mmproj 和分片 00002+）。"""
    out = []
    if not MODELS_DIR.exists():
        return out
    for p in sorted(MODELS_DIR.rglob("*.gguf")):
        low = p.name.lower()
        if "mmproj" in low or "qwen4" not in low:
            continue
        m = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", p.name, re.I)
        if m and m.group(1) != "00001":
            continue
        size = _model_total_size(p)
        mmproj = _find_mmproj(p)
        model_name = common.guess_model_name(p.name)
        quant = common.guess_quant(p.name) or p.parent.name
        out.append({
            "id": str(p.resolve()).replace("\\", "/"),
            "path": str(p),
            "quant": quant,
            "model": model_name,
            "size_gb": round(size / 1024.0 ** 3, 1),
            "display": "%s · %s (%.1f GB)" % (quant, model_name, size / 1024.0 ** 3),
            "mmproj": str(mmproj) if mmproj else "",
        })
    return out


def hardware_summary():
    with _LOCK:
        now = time.time()
        if _HW_CACHE["data"] is not None and now - _HW_CACHE["ts"] < 8:
            return _HW_CACHE["data"]
    try:
        h = hw.collect_all()
        g = h.get("gpu") or {}
        ram = h.get("ram") or {}
        data = {
            "gpu": g.get("short_name") or g.get("name") or "未检测到",
            "vram_gb": g.get("vram_gb") or "",
            "driver": g.get("driver") or "",
            "ram_gb": ram.get("ram_gb_rounded") or ram.get("ram_gb") or "",
            "ram_type": ram.get("ram_type") or "",
            "cpu": (h.get("cpu") or {}).get("name") or "",
        }
    except Exception as e:
        data = {"gpu": "检测失败: %s" % e, "vram_gb": "", "driver": "", "ram_gb": "", "ram_type": "", "cpu": ""}
    with _LOCK:
        _HW_CACHE.update(ts=time.time(), data=data)
    return data


def _report_mtime():
    p = DATA_DIR / "report.html"
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


# ---------------------------------------------------------------------------
# 模型服务管理
# ---------------------------------------------------------------------------

def _log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    with _LOCK:
        _JOB["log"].append(line)
    print(line, flush=True)


def _tail_file(p, limit=1600):
    try:
        data = Path(p).read_bytes()[-limit:]
        return data.decode("utf-8", errors="replace")
    except Exception:
        return ""


def stop_server():
    global _SERVER_PROC, _SERVER_LOGF
    p = _SERVER_PROC
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=6)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    _SERVER_PROC = None
    if _SERVER_LOGF is not None:
        try:
            _SERVER_LOGF.close()
        except Exception:
            pass
        _SERVER_LOGF = None
    if _health_ok():
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            subprocess.run(["taskkill", "/F", "/IM", "llama-server.exe"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=flags, timeout=15)
        except Exception:
            pass
        for _ in range(20):
            if not _health_ok():
                break
            time.sleep(0.25)


def ensure_server(model_path, mmproj):
    """确保 8080 上运行的就是选定模型：相同则复用，不同则切换。"""
    global _SERVER_PROC, _SERVER_LOGF
    st = server_status()
    if st["running"]:
        if _normpath(st["model_path"]) == _normpath(model_path):
            _log("检测到模型服务已加载 %s，直接复用" % Path(model_path).name)
            return
        _log("当前服务加载的是 %s，先停止再切换模型 ..." % (st["model_path"] or "未知模型"))
        stop_server()
    if not LLAMA_EXE.exists():
        raise RuntimeError("未找到 llama-server.exe: %s" % LLAMA_EXE)
    if not Path(model_path).exists():
        raise RuntimeError("模型文件不存在: %s" % model_path)

    cmd = [str(LLAMA_EXE), "-m", str(model_path)]
    if mmproj and Path(mmproj).exists():
        cmd += ["--mmproj", str(mmproj)]
    cmd += ["--alias", ALIAS] + LLAMA_ARGS
    log_dir = DATA_DIR / ".workbuddy"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "panel_llama.log"
    _log("启动 llama-server: %s (ctx=%d, MTP, KV q8_0)" % (Path(model_path).name, CTX))
    _SERVER_LOGF = open(log_path, "ab", buffering=0)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    _SERVER_PROC = subprocess.Popen(cmd, cwd=str(LLAMA_DIR), stdout=_SERVER_LOGF,
                                    stderr=subprocess.STDOUT, creationflags=flags)
    t0 = time.time()
    last_note = 0
    while True:
        rc = _SERVER_PROC.poll()
        if rc is not None:
            tail = _tail_file(log_path)
            raise RuntimeError("llama-server 启动失败（退出码 %s）：\n%s" % (rc, tail))
        if _health_ok(timeout=2):
            _log("模型加载完成，用时 %.0f 秒" % (time.time() - t0))
            return
        el = time.time() - t0
        if el > 420:
            raise RuntimeError("模型加载超时（>420 秒），请查看日志 %s" % log_path)
        if el - last_note >= 15:
            last_note = el
            _log("模型加载中 ... %.0f 秒" % el)
        time.sleep(1.0)


def _calc_elapsed():
    st = _JOB["started_at"]
    if not st:
        return 0
    end = _JOB["finished_at"] or time.time()
    return round(end - st, 1)


# ---------------------------------------------------------------------------
# 测试任务
# ---------------------------------------------------------------------------

def start_job(model, tier, label):
    global _JOB, _JOB_PROC
    with _LOCK:
        if _JOB["state"] in ("loading", "running"):
            raise RuntimeError("已有测试正在运行，请等待完成或先取消")
        _JOB = {"state": "loading", "step": "准备启动模型服务", "log": [], "started_at": time.time(),
                "finished_at": 0.0, "tier": tier, "model": model.get("display", ""),
                "cancel": False, "result": None}
    t = threading.Thread(target=_job_worker, args=(model, tier, label), daemon=True)
    t.start()


def _job_worker(model, tier, label):
    global _JOB_PROC
    rc = None
    try:
        ensure_server(model.get("path", ""), model.get("mmproj", ""))
        if _JOB.get("cancel"):
            raise RuntimeError("用户已取消")
        with _LOCK:
            _JOB["state"] = "running"
            _JOB["step"] = "运行测试（tier=%s）" % tier
        _log("开始 run_all.py：模型=%s | 题库档位=%s | 标签=%s" % (model.get("quant", ""), tier, label or "无"))
        cmd = [sys.executable, str(SCRIPT_DIR / "run_all.py"),
               "--base-url", BASE_URL, "--tier", tier,
               "--acc-max-tokens", str(ACC_MAX_TOKENS),
               "--data-dir", str(DATA_DIR)]
        if label:
            cmd += ["--label", label]
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        p = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", bufsize=1,
                             env=env, creationflags=flags)
        _JOB_PROC = p
        for line in p.stdout:
            line = line.rstrip("\r\n")
            if not line:
                continue
            with _LOCK:
                _JOB["log"].append(line)
                if line.startswith("[2/5]"):
                    _JOB["step"] = "测速中（tok/s）"
                elif line.startswith("[3/5]"):
                    _JOB["step"] = "题库准确率测试"
                elif line.startswith("[4/5]"):
                    _JOB["step"] = "归档记录"
                elif line.startswith("[5/5]"):
                    _JOB["step"] = "生成报告"
        rc = p.wait()
        _JOB_PROC = None
        if _JOB.get("cancel"):
            with _LOCK:
                _JOB["state"] = "cancelled"
                _JOB["step"] = "已取消"
                _JOB["finished_at"] = time.time()
            return
        if rc != 0:
            raise RuntimeError("run_all.py 退出码 %s，请查看上方日志" % rc)
        with _LOCK:
            _JOB["state"] = "done"
            _JOB["step"] = "完成"
            _JOB["finished_at"] = time.time()
            _JOB["result"] = {"ok": True}
        _log("全部完成，报告已更新")
    except Exception as e:
        with _LOCK:
            if _JOB.get("cancel"):
                _JOB["state"] = "cancelled"
                _JOB["step"] = "已取消"
            else:
                _JOB["state"] = "error"
                _JOB["step"] = "失败"
                _JOB["result"] = {"ok": False, "error": str(e)}
            _JOB["finished_at"] = time.time()
        _log("[错误] %s" % e)
        _JOB_PROC = None


def cancel_job():
    global _JOB_PROC
    p = _JOB_PROC
    with _LOCK:
        if _JOB["state"] not in ("loading", "running"):
            return "没有正在运行的测试"
        _JOB["cancel"] = True
        _JOB["step"] = "正在取消 ..."
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    _JOB_PROC = None
    with _LOCK:
        _JOB["state"] = "cancelled"
        _JOB["step"] = "已取消"
        _JOB["finished_at"] = time.time()
    _log("测试已取消")
    return "已取消"


def status_payload(since=0):
    with _LOCK:
        st = dict(_JOB)
        logs = list(_JOB["log"])
        total = len(logs)
        logs = logs[since:] if 0 <= since <= total else logs
    st["log"] = logs
    st["log_total"] = total
    st["elapsed_s"] = _calc_elapsed()
    st["server"] = server_status()
    st["report_mtime"] = _report_mtime()
    return st


def options_payload():
    st = server_status()
    models = discover_models()
    for m in models:
        m["active"] = bool(st["running"] and st["model_path"] and
                           _normpath(st["model_path"]) == _normpath(m["path"]))
    active_id = next((m["id"] for m in models if m["active"]), "")
    job_state = _JOB["state"]
    return {
        "models": models,
        "active_model_id": active_id,
        "tiers": TIERS,
        "default_tier": "core",
        "ctx": CTX,
        "max_input_tokens": CTX - ACC_MAX_TOKENS,
        "acc_max_tokens": ACC_MAX_TOKENS,
        "server": st,
        "hardware": hardware_summary(),
        "busy": job_state in ("loading", "running"),
        "state": job_state,
        "report_mtime": _report_mtime(),
        "data_dir": str(DATA_DIR),
        "models_dir": str(MODELS_DIR),
    }


def market_payload(refresh=False):
    return market.market_payload(data_dir=DATA_DIR, online=True, refresh=refresh,
                                 local_hw=hardware_summary())


def upload_market(run_id, submit_by="", note="", mode="pr"):
    run_id = str(run_id or "").strip()
    if not run_id:
        return {"ok": False, "error": "请选择一条本机测试记录"}
    try:
        sub = submit_benchmark.from_run(run_id, (submit_by or "").strip(), DATA_DIR)
    except Exception as e:
        return {"ok": False, "error": "生成提交失败：%s" % e}
    if (note or "").strip():
        sub["evidence"]["note"] = note.strip()
    out = DATA_DIR / "community" / "submissions" / (sub["id"] + ".json")
    if out.exists():
        return {"ok": False, "error": "该成绩已生成过提交 %s（避免重复上传）" % out.name,
                "submission_id": sub["id"]}
    ev = market.sanitize_run(run_id, DATA_DIR)
    try:
        p = submit_benchmark.save(sub, out)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    try:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "validate_submission.py"), str(p)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30)
        valid = proc.returncode == 0
        vmsg = (proc.stdout + proc.stderr).strip()[-600:]
    except Exception as e:
        valid, vmsg = False, str(e)
    if not valid:
        return {"ok": False, "error": "本地校验未通过：%s" % vmsg, "submission_id": sub["id"]}
    issue_url = "https://github.com/%s/issues/new?template=benchmark-submission.yml" % market.DEFAULT_REPO
    if mode == "local":
        return {"ok": True, "mode": "local", "file": str(p), "submission_id": sub["id"],
                "issue_url": issue_url, "message": "已生成并校验提交文件，可到 GitHub 提 PR 或填 Issue 表单"}
    res = market.upload_pr(sub, extra_files=[ev] if ev else None)
    res["mode"] = "pr"
    res["file"] = str(p)
    res["submission_id"] = sub["id"]
    res["issue_url"] = issue_url
    if not res.get("ok"):
        res["error"] = (res.get("error") or "") + "（本地提交文件已生成并通过校验，也可手动提 PR）"
    return res


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------

PANEL_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>本机 LLM 硬件评测台</title>
<style>
*{box-sizing:border-box}
body{font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif;margin:0;background:#f6f7f9;color:#111827}
.wrap{max-width:1180px;margin:0 auto;padding:26px 20px 60px}
h1{font-size:24px;margin:0 0 6px}
.sub{color:#6b7280;font-size:13px;margin:0 0 18px;line-height:1.7}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.card{flex:1 1 180px;background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 15px}
.card .k{font-size:12px;color:#6b7280}
.card .v{font-size:18px;font-weight:700;margin-top:4px;line-height:1.35}
.card .s{font-size:12px;color:#6b7280;margin-top:2px}
.panel{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:16px 18px;margin-bottom:16px}
.row{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-end}
.field{flex:1 1 220px;min-width:200px}
.field label{display:block;font-size:12px;color:#6b7280;margin-bottom:5px}
select,input[type=text]{width:100%;padding:8px 10px;border:1px solid #d1d5db;border-radius:7px;font-size:13px;font-family:inherit;background:#fff;color:#111827}
select:focus,input:focus{outline:2px solid #bfdbfe;border-color:#2563eb}
.btn{padding:9px 16px;border-radius:7px;border:1px solid #2563eb;background:#2563eb;color:#fff;font-size:13px;font-weight:600;cursor:pointer;font-family:inherit;white-space:nowrap}
.btn:disabled{opacity:.5;cursor:not-allowed}
.btn.ghost{background:#fff;color:#374151;border-color:#d1d5db}
.btn.danger{background:#fff;color:#b91c1c;border-color:#fca5a5}
.hint{font-size:12px;color:#6b7280;margin-top:10px;line-height:1.7}
.hint code{background:#f3f4f6;padding:1px 5px;border-radius:4px}
.statusbar{display:flex;align-items:center;gap:10px;font-size:13px;margin-bottom:10px;flex-wrap:wrap}
.dot{width:9px;height:9px;border-radius:50%;background:#9ca3af}
.dot.run{background:#2563eb;animation:pulse 1.2s infinite}
.dot.ok{background:#059669}
.dot.err{background:#dc2626}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.badge{font-size:12px;border-radius:999px;padding:2px 9px;background:#eef2ff;color:#3730a3}
pre#log{margin:0;background:#0f172a;color:#e2e8f0;border-radius:8px;padding:12px 14px;height:230px;overflow:auto;font-size:12px;line-height:1.65;white-space:pre-wrap;word-break:break-all}
h2{font-size:17px;margin:26px 0 10px;padding-left:10px;border-left:4px solid #2563eb;display:flex;justify-content:space-between;align-items:center}
h2 .tools{font-size:12px;font-weight:400}
h2 a{color:#2563eb;text-decoration:none;margin-left:12px}
iframe#report{width:100%;height:1150px;border:1px solid #e5e7eb;border-radius:10px;background:#fff}
.tabs{display:flex;gap:8px;margin:0 0 18px;border-bottom:1px solid #e5e7eb;padding-bottom:0}
.tab{border:0;background:transparent;padding:10px 18px;font-size:14px;font-weight:600;color:#6b7280;cursor:pointer;border-bottom:3px solid transparent;font-family:inherit}
.tab.active{color:#2563eb;border-bottom-color:#2563eb}
.tab .badge{font-size:11px;margin-left:5px;background:#dbeafe;color:#1d4ed8;padding:1px 7px}
.badge.ok{background:#dcfce7;color:#166534}
.badge.cm{background:#dbeafe;color:#1e40af}
.badge.est{background:#f3f4f6;color:#4b5563}
.badge.same{background:#dcfce7;color:#166534}
.badge.near{background:#fef3c7;color:#92400e}
.badge.other{background:#f3f4f6;color:#4b5563}
table.mkt{width:100%;border-collapse:collapse;font-size:12px}
table.mkt th,table.mkt td{padding:8px 9px;border-bottom:1px solid #eef0f3;text-align:left;white-space:nowrap}
table.mkt th{background:#f9fafb;color:#6b7280;font-weight:600;position:sticky;top:0}
table.mkt tr:hover td{background:#f8fafc}
.mkt-scroll{overflow:auto;max-height:560px;border:1px solid #e5e7eb;border-radius:8px}
.insight{display:flex;gap:10px;padding:10px 12px;border-radius:8px;background:#f8fafc;border:1px solid #e5e7eb;margin-bottom:8px;font-size:12px;line-height:1.6}
.insight b{color:#1f2937}
.insight.software{background:#eff6ff;border-color:#bfdbfe}
.insight.hardware{background:#f0fdf4;border-color:#bbf7d0}
.insight.quant{background:#fffbeb;border-color:#fde68a}
.mkt-msg{font-size:12px;margin-top:10px;line-height:1.7;white-space:pre-wrap}
.mkt-msg.err{color:#b91c1c}
.mkt-msg a{color:#2563eb}
.filterbar{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px}
.filterbar .field{flex:0 1 160px;min-width:120px}
</style>
</head>
<body>
<div class="wrap">
  <h1>本机 LLM 硬件评测台</h1>
  <div class="tabs">
    <button class="tab active" id="tabLocal" onclick="switchTab('local')">本机评测</button>
    <button class="tab" id="tabMarket" onclick="switchTab('market')">跑分市场 <span class="badge">众包</span></button>
  </div>

<div id="viewLocal">
  <p class="sub">换完硬件后：选模型量化版本 → 选题库档位 → 点「开始测试」。面板会自动启动/切换 llama-server、跑测速与题库、归档并刷新下方报告。</p>

  <div class="cards">
    <div class="card"><div class="k">当前显卡</div><div class="v" id="hwGpu">—</div><div class="s" id="hwGpuSub">检测中 ...</div></div>
    <div class="card"><div class="k">当前内存</div><div class="v" id="hwRam">—</div><div class="s" id="hwRamSub"></div></div>
    <div class="card"><div class="k">上下文上限</div><div class="v" id="ctxVal">—</div><div class="s" id="ctxSub"></div></div>
    <div class="card"><div class="k">模型服务 (8080)</div><div class="v" id="srvVal">—</div><div class="s" id="srvSub"></div></div>
  </div>

  <div class="panel">
    <div class="row">
      <div class="field" style="flex:2 1 320px">
        <label>模型（Qwen4 量化版本，自动扫描 models 目录）</label>
        <select id="modelSel"></select>
      </div>
      <div class="field">
        <label>题库档位</label>
        <select id="tierSel"></select>
      </div>
      <div class="field">
        <label>本次标签（可选，方便区分）</label>
        <input type="text" id="labelInput" placeholder="如：换32G内存后 / IQ2复测">
      </div>
    </div>
    <div class="row" style="margin-top:14px">
      <button class="btn" id="runBtn" onclick="startRun()">开始测试</button>
      <button class="btn ghost" id="cancelBtn" onclick="cancelRun()" style="display:none">取消测试</button>
      <button class="btn danger" id="stopBtn" onclick="stopServer()">停止模型服务</button>
    </div>
    <div class="hint">
      固定参数与 <code>start_llm.bat</code> 一致：<code>-c 16384</code>、KV 缓存 <code>q8_0</code>、MTP draft 2、<code>-ngl 99</code>。
      新量化可用 <code>python scripts/download_models.py --quants UD-IQ3_XXS,Q8_0</code> 下载，或手动把 Qwen4 GGUF 放进 <code>models/&lt;任意目录&gt;/</code>（文件名含 <code>Qwen4</code>，分片放齐），刷新后自动出现在下拉框。
      若 8080 上已手动启动同一模型则直接复用；选不同模型会自动停掉旧服务再切换。
    </div>
  </div>

  <div class="panel">
    <div class="statusbar">
      <span class="dot" id="stateDot"></span>
      <strong id="stateText">空闲</strong>
      <span class="badge" id="elapsedBadge" style="display:none">0s</span>
      <span id="serverBadge" class="badge" style="background:#f3f4f6;color:#374151"></span>
    </div>
    <pre id="log">等待操作 ...</pre>
  </div>

  <h2>统计报告 <span class="tools"><a href="/report.html" target="_blank">在新窗口打开 ↗</a><a href="javascript:void(0)" onclick="reloadReport()">刷新 ↻</a></span></h2>
  <iframe id="report" src="/report.html"></iframe>
</div><!-- /viewLocal -->

<div id="viewMarket" style="display:none">
  <p class="sub">查看大家在不同硬件上的真实跑分，默认按与本机配置的相似度排序；一键上传成绩后，对照同配置 / 相近配置找出软件或硬件优化空间。</p>

  <div class="cards">
    <div class="card"><div class="k">本机配置</div><div class="v" id="mkMyGpu">—</div><div class="s" id="mkMyCfg"></div></div>
    <div class="card"><div class="k">榜单成绩</div><div class="v" id="mkTotal">—</div><div class="s" id="mkCounts"></div></div>
    <div class="card"><div class="k">同配置 / 相近配置</div><div class="v" id="mkNear">—</div><div class="s">优先展示，便于对照优化</div></div>
    <div class="card"><div class="k">数据来源</div><div class="v" id="mkOrigin">—</div><div class="s" id="mkUpdated"></div></div>
  </div>

  <div class="panel">
    <div class="row">
      <div class="field" style="flex:2 1 280px"><label>选择要上传的本机测试记录</label><select id="mkRun"></select></div>
      <div class="field"><label>署名（可选）</label><input type="text" id="mkBy" placeholder="GitHub 用户名或昵称"></div>
      <div class="field"><label>备注（可选）</label><input type="text" id="mkNote" placeholder="如：换 64G 内存后"></div>
    </div>
    <div class="row" style="margin-top:12px">
      <button class="btn" id="mkUploadBtn" onclick="uploadRun('pr')">一键上传并开 PR</button>
      <button class="btn ghost" onclick="uploadRun('local')">仅生成提交文件</button>
      <button class="btn ghost" onclick="loadMarket(true)">刷新榜单 ↻</button>
      <a class="btn ghost" id="mkIssueLink" target="_blank" style="text-decoration:none;display:inline-block">手工填 Issue 表单 ↗</a>
    </div>
    <div class="mkt-msg" id="mkMsg"></div>
    <div class="hint">上传自动剔除 <code>hostname</code>、模型绝对路径与逐题输出，附上脱敏运行证据；Actions 校验合入后即更新在线看板。需要本机已配置 <code>.secrets/github_token</code>（已 gitignore）。</div>
  </div>

  <h2>优化空间提示 <span class="tools">基于同配置 / 相近配置对比</span></h2>
  <div id="mkInsights"></div>

  <h2>跑分明细 <span class="tools"><a href="https://china-magic-ai.github.io/llm-hardware-bench/" target="_blank">在线看板 ↗</a><a href="javascript:void(0)" onclick="renderMarket()">重排 ↻</a></span></h2>
  <div class="filterbar">
    <div class="field"><label>视图</label><select id="mkView" onchange="renderMarket()">
      <option value="similar">相似配置优先（默认）</option>
      <option value="same">仅同配置</option>
      <option value="near">同配置 + 相近配置</option>
      <option value="all">全部硬件配置</option>
    </select></div>
    <div class="field"><label>来源档位</label><select id="mkTier" onchange="renderMarket()">
      <option value="">全部</option><option value="measured">实测</option>
      <option value="community">社区提交</option><option value="estimated">推算</option>
    </select></div>
    <div class="field"><label>显卡</label><select id="mkGpu" onchange="renderMarket()"></select></div>
    <div class="field"><label>模型</label><select id="mkModel" onchange="renderMarket()"></select></div>
    <div class="field"><label>量化</label><select id="mkQuant" onchange="renderMarket()"></select></div>
    <div class="field"><label>排序</label><select id="mkSort" onchange="renderMarket()">
      <option value="sim">配置相似度</option><option value="tok_s">生成速度 tok/s</option>
      <option value="acc_overall">准确率</option><option value="ttft_ms">首字延迟（升序）</option>
    </select></div>
  </div>
  <div class="mkt-scroll"><table class="mkt">
    <thead><tr><th>相似度</th><th>配置档</th><th>显卡 / 显存 / 内存</th><th>模型 / 量化</th>
      <th>ctx</th><th>tok/s</th><th>TTFT ms</th><th>准确率%</th><th>来源</th><th>提交人</th><th>证据</th></tr></thead>
    <tbody id="mkBody"><tr><td colspan="11">加载中 ...</td></tr></tbody>
  </table></div>
</div>

<script>
let opts = null;
let logTotal = 0;
let pollTimer = null;
let busy = false;
let startTs = 0;

function $(id){ return document.getElementById(id); }

async function api(path, body){
  const init = body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {};
  const r = await fetch(path, init);
  return await r.json();
}

async function loadOptions(){
  try{
    const o = await api('/api/options');
    opts = o;
    // 模型下拉
    const ms = $('modelSel');
    const prev = ms.value;
    ms.innerHTML = '';
    if(!o.models.length){
      const op = document.createElement('option');
      op.value = ''; op.textContent = '未发现 Qwen4 模型（请放到 ' + o.models_dir + '）';
      ms.appendChild(op);
    } else {
      o.models.forEach(m => {
        const op = document.createElement('option');
        op.value = m.id;
        op.textContent = m.display + (m.active ? '  ● 运行中' : '');
        ms.appendChild(op);
      });
      const keep = prev && o.models.some(m => m.id === prev);
      ms.value = keep ? prev : (o.active_model_id || o.models[0].id);
    }
    // 档位下拉
    const ts = $('tierSel');
    if(!ts.options.length){
      o.tiers.forEach(t => {
        const op = document.createElement('option');
        op.value = t.key; op.textContent = t.name;
        ts.appendChild(op);
      });
      ts.value = o.default_tier;
    }
    // 信息卡片
    const h = o.hardware || {};
    $('hwGpu').textContent = h.gpu || '—';
    $('hwGpuSub').textContent = (h.vram_gb ? '显存 ' + h.vram_gb + ' GB · 驱动 ' + (h.driver || '-') : '');
    $('hwRam').textContent = h.ram_gb ? h.ram_gb + ' GB' : '—';
    $('hwRamSub').textContent = [h.ram_type, h.cpu].filter(Boolean).join(' · ');
    $('ctxVal').textContent = o.ctx + ' tokens';
    $('ctxSub').textContent = '最大输入约 ' + o.max_input_tokens + ' tokens（预留输出 ' + o.acc_max_tokens + '）';
    const srv = o.server || {};
    if(srv.running){
      $('srvVal').textContent = '运行中';
      $('srvSub').textContent = (srv.quant || '?') + ' · ' + (srv.model_path || '').split(/[\\/]/).pop();
      $('serverBadge').textContent = '服务运行中 · ' + (srv.quant || '');
      $('serverBadge').style.background = '#dcfce7'; $('serverBadge').style.color = '#166534';
    } else {
      $('srvVal').textContent = '未启动';
      $('srvSub').textContent = '点开始测试会自动启动';
      $('serverBadge').textContent = '模型服务未启动';
      $('serverBadge').style.background = '#f3f4f6'; $('serverBadge').style.color = '#374151';
    }
    $('stopBtn').disabled = busy || !srv.running;
  }catch(e){
    console.error(e);
  }
}

function setBusy(b){
  busy = b;
  $('runBtn').disabled = b || !opts || !opts.models || !opts.models.length;
  $('cancelBtn').style.display = b ? '' : 'none';
  $('stopBtn').disabled = b || !(opts && opts.server && opts.server.running);
}

function setState(state, step){
  const dot = $('stateDot');
  dot.className = 'dot';
  if(state === 'loading' || state === 'running'){ dot.classList.add('run'); $('stateText').textContent = step || '运行中'; }
  else if(state === 'done'){ dot.classList.add('ok'); $('stateText').textContent = step || '完成'; }
  else if(state === 'error'){ dot.classList.add('err'); $('stateText').textContent = step || '失败'; }
  else { $('stateText').textContent = step || '空闲'; }
}

async function startRun(){
  if(busy) return;
  const mid = $('modelSel').value;
  if(!mid){ alert('没有可用的 Qwen4 模型，请先放到 models 目录 下'); return; }
  const body = {model_id: mid, tier: $('tierSel').value, label: $('labelInput').value.trim()};
  try{
    const r = await api('/api/run', body);
    if(!r.ok){ alert(r.error || '启动失败'); return; }
    logTotal = 0;
    $('log').textContent = '';
    startTs = Date.now();
    $('elapsedBadge').style.display = '';
    $('elapsedBadge').textContent = '0s';
    setBusy(true);
    setState('loading', '准备启动模型服务 ...');
    pollTimer = setInterval(pollStatus, 1000);
  }catch(e){ alert('请求失败: ' + e); }
}

async function pollStatus(){
  try{
    const s = await api('/api/status?since=' + logTotal);
    if(s.log && s.log.length){
      $('log').textContent += (($('log').textContent && !$('log').textContent.startsWith('等待操作')) ? '\n' : '') + s.log.join('\n');
      const box = $('log'); box.scrollTop = box.scrollHeight;
      logTotal = s.log_total;
    }
    setState(s.state, s.step);
    if(s.started_at){
      const el = Math.max(0, Math.round((s.finished_at || (Date.now()/1000)) - s.started_at));
      $('elapsedBadge').textContent = el + 's';
    }
    if(s.state === 'done' || s.state === 'error' || s.state === 'cancelled'){
      clearInterval(pollTimer); pollTimer = null;
      setBusy(false);
      await loadOptions();
      if(s.state === 'done'){ reloadReport(); }
    }
  }catch(e){ console.error(e); }
}

async function cancelRun(){
  if(!busy) return;
  try{ await api('/api/stop', {target:'job'}); }catch(e){ alert('取消失败: ' + e); }
}

async function stopServer(){
  if(busy) return;
  if(!confirm('停止 llama-server？会释放显存，下次测试需要重新加载模型。')) return;
  try{
    const r = await api('/api/stop', {target:'server'});
    $('log').textContent += '\n[面板] ' + (r.message || '模型服务已停止');
    await loadOptions();
  }catch(e){ alert('停止失败: ' + e); }
}

function reloadReport(){
  $('report').src = '/report.html?t=' + Date.now();
}

// ---------------------------------------------------------------------------
// 跑分市场
// ---------------------------------------------------------------------------
let mkt = null;
const TIER_LABEL = {measured:['实测','ok'], community:['社区提交','cm'], estimated:['推算','est']};
const BUCKET_LABEL = {same:['同配置','same'], near:['相近','near'], other:['其他','other']};

function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function switchTab(name){
  const isMkt = name === 'market';
  $('tabLocal').className = 'tab' + (isMkt ? '' : ' active');
  $('tabMarket').className = 'tab' + (isMkt ? ' active' : '');
  $('viewLocal').style.display = isMkt ? 'none' : '';
  $('viewMarket').style.display = isMkt ? '' : 'none';
  if(isMkt && !mkt) loadMarket(false);
  history.replaceState(null, '', isMkt ? '#market' : '#local');
}

function fillSelect(id, values, allLabel){
  const el = $(id), prev = el.value;
  el.innerHTML = '';
  const o0 = document.createElement('option'); o0.value = ''; o0.textContent = allLabel; el.appendChild(o0);
  values.forEach(v => {
    const op = document.createElement('option'); op.value = v; op.textContent = v; el.appendChild(op);
  });
  el.value = values.includes(prev) ? prev : '';
}

async function loadMarket(refresh){
  const msg = $('mkMsg');
  if(refresh) msg.textContent = '正在刷新在线榜单 ...';
  try{
    const d = await api('/api/market' + (refresh ? '?refresh=1' : ''));
    mkt = d;
    const h = d.local_hw || {};
    $('mkMyGpu').textContent = h.gpu || '—';
    $('mkMyCfg').textContent = [h.vram_gb ? '显存 ' + h.vram_gb + ' GB' : '',
      h.ram_gb ? '内存 ' + h.ram_gb + ' GB' : '', h.ram_type].filter(Boolean).join(' · ');
    $('mkTotal').textContent = (d.meta.total || 0) + ' 条';
    const c = d.meta.counts || {};
    $('mkCounts').textContent = '实测 ' + (c.measured||0) + ' · 社区 ' + (c.community||0) + ' · 推算 ' + (c.estimated||0);
    $('mkNear').textContent = (d.counts.same||0) + ' / ' + (d.counts.near||0);
    $('mkOrigin').textContent = d.origin === 'online' ? '在线最新' : (d.origin === 'local' ? '本地榜单' : '暂无数据');
    $('mkUpdated').textContent = d.meta.generated_at ? '更新于 ' + d.meta.generated_at.slice(0,16).replace('T',' ') : '尚未聚合';
    $('mkIssueLink').href = d.issue_url;
    const rs = $('mkRun'), prevRun = rs.value;
    rs.innerHTML = '';
    if(!d.runs.length){
      const op = document.createElement('option'); op.value = ''; op.textContent = '暂无本机测试记录'; rs.appendChild(op);
    } else {
      d.runs.forEach(r => {
        const op = document.createElement('option'); op.value = r.run_id;
        op.textContent = [r.run_id, r.gpu, r.quant, r.tok_s + ' tok/s', r.label].filter(Boolean).join(' · ');
        rs.appendChild(op);
      });
      rs.value = d.runs.some(r => r.run_id === prevRun) ? prevRun : d.runs[0].run_id;
    }
    $('mkInsights').innerHTML = (d.insights || []).map(i =>
      '<div class="insight ' + esc(i.type) + '"><b>' + esc(i.title) + '</b><span>' + esc(i.text) + '</span></div>').join('');
    fillSelect('mkGpu', [...new Set(d.rows.map(r => r.gpu).filter(Boolean))].sort(), '全部显卡');
    fillSelect('mkModel', [...new Set(d.rows.map(r => r.model).filter(Boolean))].sort(), '全部模型');
    fillSelect('mkQuant', [...new Set(d.rows.map(r => r.quant).filter(Boolean))].sort(), '全部量化');
    renderMarket();
  }catch(e){ console.error(e); if(refresh) msg.className = 'mkt-msg err', msg.textContent = '刷新失败: ' + e; }
}

function renderMarket(){
  if(!mkt) return;
  const view = $('mkView').value, tier = $('mkTier').value;
  const gpu = $('mkGpu').value, model = $('mkModel').value, quant = $('mkQuant').value;
  const sort = $('mkSort').value;
  let rows = (mkt.rows || []).filter(r => {
    if(view === 'same' && r._bucket !== 'same') return false;
    if(view === 'near' && r._bucket === 'other') return false;
    if(tier && r.source_tier !== tier) return false;
    if(gpu && r.gpu !== gpu) return false;
    if(model && r.model !== model) return false;
    if(quant && r.quant !== quant) return false;
    return true;
  });
  if(sort === 'tok_s') rows.sort((a,b) => (b.tok_s||0) - (a.tok_s||0));
  else if(sort === 'acc_overall') rows.sort((a,b) => (b.acc_overall||0) - (a.acc_overall||0));
  else if(sort === 'ttft_ms') rows.sort((a,b) => (a.ttft_ms||1e9) - (b.ttft_ms||1e9));
  else rows.sort((a,b) => (b._sim||0) - (a._sim||0) || (b.tok_s||0) - (a.tok_s||0));
  if(!rows.length){
    $('mkBody').innerHTML = '<tr><td colspan="11" style="text-align:center;color:#6b7280;padding:26px">没有符合条件的成绩，换个筛选条件或上传一条</td></tr>';
    return;
  }
  $('mkBody').innerHTML = rows.map(r => {
    const t = TIER_LABEL[r.source_tier] || ['未知','est'];
    const b = BUCKET_LABEL[r._bucket] || ['其他','other'];
    const ev = r.run_id
      ? '<a href="https://github.com/' + esc(mkt.repo) + '/blob/main/runs/' + esc(r.run_id) + '.json" target="_blank">' + esc(r.run_id) + '</a>'
      : esc(r.id || '—');
    return '<tr>' +
      '<td><b>' + esc(r._sim) + '</b></td>' +
      '<td><span class="badge ' + b[1] + '">' + b[0] + '</span></td>' +
      '<td>' + esc(r.gpu) + ' · ' + esc(r.vram_gb ?? '?') + 'G · ' + esc(r.ram_gb ?? '?') + 'G ' + esc(r.ram_type || '') + '</td>' +
      '<td>' + esc(r.model || '') + ' · ' + esc(r.quant || '') + '</td>' +
      '<td>' + esc(r.ctx || '?') + '</td>' +
      '<td><b>' + esc(r.tok_s ?? '—') + '</b></td>' +
      '<td>' + esc(r.ttft_ms ?? '—') + '</td>' +
      '<td>' + esc(r.acc_overall ?? '—') + '</td>' +
      '<td><span class="badge ' + t[1] + '">' + t[0] + '</span></td>' +
      '<td>' + esc(r.submitted_by || '匿名') + '<br><span style="color:#9ca3af">' + esc((r.submitted_at||'').slice(0,10)) + '</span></td>' +
      '<td>' + ev + '</td></tr>';
  }).join('');
}

async function uploadRun(mode){
  const rid = $('mkRun').value;
  if(!rid){ alert('请先选择一条本机测试记录'); return; }
  const msg = $('mkMsg');
  msg.className = 'mkt-msg'; msg.textContent = '正在生成提交、脱敏校验并上传 ...';
  const btn = $('mkUploadBtn'); btn.disabled = true;
  try{
    const r = await api('/api/market/upload', {
      run_id: rid, submit_by: $('mkBy').value.trim(), note: $('mkNote').value.trim(), mode: mode
    });
    if(r.ok){
      let html = '✅ 上传成功：' + esc(r.submission_id);
      if(r.pr_url) html += ' · <a href="' + esc(r.pr_url) + '" target="_blank">查看 PR ↗</a>';
      else if(r.file) html += ' · 已保存 ' + esc(r.file);
      msg.innerHTML = html;
      await loadMarket(true);
    } else {
      msg.className = 'mkt-msg err';
      msg.textContent = '❌ ' + (r.error || '上传失败');
    }
  }catch(e){ msg.className = 'mkt-msg err'; msg.textContent = '请求失败: ' + e; }
  finally{ btn.disabled = false; }
}

// 页面加载
(async function(){
  await loadOptions();
  setState('idle', '空闲');
  setBusy(false);
  // 空闲时每 8 秒刷新一次服务/硬件状态
  setInterval(() => { if(!busy) loadOptions(); }, 8000);
  if(location.hash === '#market') switchTab('market');
})();
</script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "LLMBenchPanel/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 允许 file:// 打开的 report.html 直接调用本机控制台 API
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain; charset=utf-8")

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        path = u.path
        qs = parse_qs(u.query or "")
        if path in ("/", "/index.html"):
            self._send(200, PANEL_HTML, "text/html; charset=utf-8")
            return
        if path == "/api/options":
            self._json(options_payload())
            return
        if path == "/api/status":
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            self._json(status_payload(since))
            return
        if path == "/api/market":
            try:
                self._json(market_payload(refresh=(qs.get("refresh") or ["0"])[0] == "1"))
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/report.html":
            rp = DATA_DIR / "report.html"
            if not rp.exists():
                try:
                    report.build_report(DATA_DIR)
                except Exception:
                    pass
            if rp.exists():
                self._send(200, rp.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, "report.html not found", "text/plain; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        from urllib.parse import urlparse
        path = urlparse(self.path).path
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        if path == "/api/run":
            models = discover_models()
            mid = body.get("model_id") or ""
            model = next((m for m in models if m["id"] == mid), None)
            if model is None:
                self._json({"ok": False, "error": "找不到所选模型，请刷新页面重试"}, 400)
                return
            tier = body.get("tier") or "core"
            if tier not in {t["key"] for t in TIERS}:
                self._json({"ok": False, "error": "未知题库档位: %s" % tier}, 400)
                return
            try:
                start_job(model, tier, (body.get("label") or "").strip())
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 409)
                return
            self._json({"ok": True})
            return
        if path == "/api/market/upload":
            try:
                self._json(upload_market(
                    body.get("run_id") or "", body.get("submit_by") or "",
                    body.get("note") or "", body.get("mode") or "pr"))
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/api/stop":
            target = body.get("target") or "server"
            msg = []
            if target in ("job", "all"):
                msg.append(cancel_job())
            if target in ("server", "all"):
                stop_server()
                msg.append("模型服务已停止")
            self._json({"ok": True, "message": "；".join(msg) or "无需操作"})
            return
        self._json({"ok": False, "error": "not found"}, 404)


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="本机 LLM 硬件评测台（浏览器控制面板）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PANEL_PORT", "8010")))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    httpd = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
    url = "http://%s:%d/" % (args.host, args.port)
    print("=" * 56)
    print("本机 LLM 硬件评测台已启动: %s" % url)
    print("数据目录: %s" % DATA_DIR)
    print("模型目录: %s" % MODELS_DIR)
    print("模型服务: %s" % BASE_URL)
    print("关闭本窗口即可退出面板（若模型是本面板启动的会一并停止）")
    print("=" * 56, flush=True)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cancel_job()
        stop_server()
        httpd.server_close()


if __name__ == "__main__":
    main()
