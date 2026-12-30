# -*- coding: utf-8 -*-
"""下载 Qwen4-35B-A3B 的其它量化版本到 ./models/<量化名>/。

来源：unsloth/Qwen4-35B-A3B-GGUF（经 hf-mirror.com 镜像）。
- 自动从 HF API 读取 <quant>/ 目录下的全部分片与精确字节数
- 每个文件 12 连接分段下载，断点续传（.partN 文件保留已下载字节）
- 全部下载完并校验大小后才把 .gguf 落到目标目录，下载中不会被面板误发现
- 已存在且大小正确的分片自动跳过

用法：
    python scripts/download_models.py                      # 默认下载 UD-IQ3_XXS,UD-Q4_K_M,UD-Q6_K 中缺失的
    python scripts/download_models.py --quants IQ3_XXS,Q4_K_M
    python scripts/download_models.py --list               # 列出仓库里所有量化及大小
    python scripts/download_models.py --dest ./models
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

REPO = "unsloth/Qwen4-35B-A3B-GGUF"
MIRROR = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")
DEFAULT_DEST = r"./models"
DEFAULT_QUANTS = ["UD-IQ3_XXS", "UD-Q4_K_M", "UD-Q6_K"]
WORKERS = 12
UA = {"User-Agent": "Mozilla/5.0 (llm-bench downloader)"}


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def api_json(url, timeout=30, retries=8):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", errors="replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(4 + attempt * 3)
    raise RuntimeError("GET %s failed: %s" % (url, last))


def list_quants():
    """返回 {quant_dir: [(rfilename, size), ...]}，只含带 gguf 的量化目录。"""
    d = api_json("%s/api/models/%s?blobs=true" % (MIRROR, REPO))
    groups = {}
    for s in d.get("siblings") or []:
        rn = s.get("rfilename") or ""
        if not rn.endswith(".gguf") or "/" not in rn:
            continue
        qdir = rn.split("/")[0]
        groups.setdefault(qdir, []).append((rn, int(s.get("size") or 0)))
    return groups


def resolve_url(rfilename):
    return "%s/%s/resolve/main/%s" % (MIRROR, REPO, rfilename)


def file_size(url, timeout=30, retries=5):
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, method="HEAD", headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                n = int(r.headers.get("Content-Length") or 0)
                if n:
                    return n
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return 0


def _grab(url, start, end, part):
    """下载 [start,end] 到 part，已有内容续传。返回 part 最终大小。"""
    want = end - start + 1
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have >= want:
            return have
        headers = dict(UA)
        headers["Range"] = "bytes=%d-%d" % (start + have, end)
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as r, open(part, "ab") as f:
                while True:
                    b = r.read(1024 * 1024)
                    if not b:
                        break
                    f.write(b)
        except Exception:  # noqa: BLE001
            time.sleep(2)


def download_file(url, total, out_path, workers=WORKERS):
    """多线程分段下载一个文件，全部完成后原子落盘到 out_path。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and out_path.stat().st_size == total:
        log("已存在，跳过: %s (%.2f GB)" % (out_path.name, total / 1e9))
        return True

    stage = out_path.with_suffix(out_path.suffix + ".dl")
    stage.mkdir(exist_ok=True)
    # 清理上次遗留的不匹配分片（源文件大小变了才清）
    meta = stage / "meta.json"
    if meta.exists():
        try:
            old = json.loads(meta.read_text(encoding="utf-8"))
            if old.get("total") != total:
                for p in stage.glob("part*"):
                    p.unlink()
        except Exception:  # noqa: BLE001
            pass
    meta.write_text(json.dumps({"total": total, "url": url}), encoding="utf-8")

    n = max(1, workers)
    chunk = (total + n - 1) // n
    ranges = []
    for i in range(n):
        s = i * chunk
        if s >= total:
            break
        e = min(total - 1, s + chunk - 1)
        ranges.append((i, s, e))

    done_bytes = [0]
    lock = threading.Lock()
    errors = []

    def work(rng):
        i, s, e = rng
        part = stage / ("part%02d" % i)
        try:
            got = _grab(url, s, e, part)
            if got < e - s + 1:
                errors.append("part%02d 不完整 %d/%d" % (i, got, e - s + 1))
            with lock:
                done_bytes[0] += min(got, e - s + 1)
        except Exception as exc:  # noqa: BLE001
            errors.append("part%02d: %s" % (i, exc))

    t0 = time.time()
    base = 0
    for p in stage.glob("part*"):
        base += p.stat().st_size
    done_bytes[0] = base

    threads = [threading.Thread(target=work, args=(r,), daemon=True) for r in ranges]
    for t in threads:
        t.start()
    last = time.time()
    while any(t.is_alive() for t in threads):
        time.sleep(5)
        if time.time() - last >= 10:
            last = time.time()
            cur = sum(p.stat().st_size for p in stage.glob("part*"))
            sp = (cur - base) / max(0.1, time.time() - t0)
            log("  %s  %.2f/%.2f GB  %.1f MB/s" % (out_path.name, cur / 1e9, total / 1e9, sp / 1e6))
    for t in threads:
        t.join()

    if errors:
        log("下载失败 %s: %s" % (out_path.name, errors[:3]))
        return False

    cur = sum(p.stat().st_size for p in stage.glob("part*"))
    if cur != total:
        log("大小不符 %s: %d != %d" % (out_path.name, cur, total))
        return False

    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        for i, _, _ in ranges:
            with open(stage / ("part%02d" % i), "rb") as pf:
                while True:
                    b = pf.read(4 * 1024 * 1024)
                    if not b:
                        break
                    f.write(b)
    if tmp.stat().st_size != total:
        log("拼接后大小不符: %d != %d" % (tmp.stat().st_size, total))
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(out_path)
    # 清理临时分片失败不应影响已落盘的模型文件（如被删除守卫拦截）
    try:
        for p in stage.glob("part*"):
            p.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        stage.rmdir()
    except Exception as exc:  # noqa: BLE001
        log("清理临时分片失败（不影响模型文件）: %s" % exc)
    log("完成 %s  %.2f GB  用时 %.1f 分钟" % (out_path.name, total / 1e9, (time.time() - t0) / 60))
    return True


def main():
    ap = argparse.ArgumentParser(description="下载 Qwen4 其它量化版本")
    ap.add_argument("--quants", default=",".join(DEFAULT_QUANTS), help="要下载的量化目录名，逗号分隔（如 UD-IQ3_XXS,Q8_0）")
    ap.add_argument("--dest", default=DEFAULT_DEST, help="模型根目录（默认 ./models）")
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--list", action="store_true", help="只列出仓库中所有量化及大小")
    args = ap.parse_args()

    groups = list_quants()
    if args.list:
        for q in sorted(groups, key=lambda k: sum(s for _, s in groups[k])):
            tot = sum(s for _, s in groups[q])
            print("%-14s %7.2f GB  (%d 个文件)" % (q, tot / 1e9, len(groups[q])))
        return 0

    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    wanted = [q.strip() for q in args.quants.split(",") if q.strip()]
    for q in wanted:
        if q not in groups:
            print("[skip] 仓库里没有量化目录: %s（--list 查看可用）" % q, file=sys.stderr)
            continue
        files = sorted(groups[q])
        total_gb = sum(s for _, s in files) / 1e9
        log("=== %s  共 %d 个分片 %.2f GB ===" % (q, len(files), total_gb))
        qdir = dest / q
        ok_all = True
        for rn, size in files:
            name = rn.split("/")[-1]
            url = resolve_url(rn)
            if not size:
                size = file_size(url)
            if not size:
                log("无法获取大小: %s" % rn)
                ok_all = False
                break
            log("> %s (%.2f GB)" % (name, size / 1e9))
            if not download_file(url, size, qdir / name, args.workers):
                ok_all = False
                break
        if ok_all:
            log("=== %s 全部就绪 -> %s ===" % (q, qdir))
        else:
            log("=== %s 未完成，下次重跑续传 ===" % q)
            return 1
    return 0


if __name__ == "__main__":
    common_setup = None
    sys.exit(main())
