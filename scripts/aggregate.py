# -*- coding: utf-8 -*-
"""聚合众包提交 → community/leaderboard.csv / .json + docs/index.html（GitHub Pages 看板）。

数据来源：community/submissions/*.json（三档来源标记 measured / community / estimated）。
纯标准库，无第三方依赖，可在 GitHub Actions 与本地直接运行。
"""
import argparse
import csv
import html
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import validate_submission as vs

ROOT = Path(__file__).resolve().parent.parent
SUB_DIR = ROOT / "community" / "submissions"
OUT_DIR = ROOT / "community"
DOCS_DIR = ROOT / "docs"

TIER_META = {
    "measured": ("实测", "ok", "由本仓库脚本在本机跑出，附 runs/<run_id>.json 证据"),
    "community": ("社区提交", "cm", "外部工具或手动实测，已写明测试方法"),
    "estimated": ("推算", "est", "按规格估算，未实际运行，不参与真实排名"),
}

CSV_COLS = [
    "id", "source_tier", "submitted_by", "submitted_at", "gpu", "vram_gb", "ram_gb", "ram_type",
    "cpu", "os", "driver", "model", "quant", "engine", "runtime", "ctx", "kv_cache", "speculative",
    "tok_s", "pp_tok_s", "ttft_ms", "acc_overall", "n_questions", "bank", "tier",
    "gpu_price_cny", "ram_price_cny", "tok_per_1k_gpu", "tok_per_1k_total",
    "run_id", "method", "note",
]


def _f(v, nd=1):
    if v in ("", None):
        return ""
    try:
        x = float(v)
        return ("%." + str(nd) + "f") % x
    except (TypeError, ValueError):
        return str(v)


def flatten(sub):
    hw = sub.get("hardware") or {}
    md = sub.get("model") or {}
    mt = sub.get("metrics") or {}
    cost = sub.get("cost") or {}
    ev = sub.get("evidence") or {}
    tok = vs._num(mt.get("tok_s"))
    gp = vs._num(cost.get("gpu_price_cny")) or 0
    rp = vs._num(cost.get("ram_price_cny")) or 0
    row = {
        "id": sub.get("id", ""),
        "source_tier": sub.get("source_tier", ""),
        "submitted_by": sub.get("submitted_by") or "匿名",
        "submitted_at": sub.get("submitted_at", ""),
        "gpu": hw.get("gpu", ""),
        "vram_gb": hw.get("vram_gb"),
        "ram_gb": hw.get("ram_gb"),
        "ram_type": hw.get("ram_type", ""),
        "cpu": hw.get("cpu", ""),
        "os": hw.get("os", ""),
        "driver": hw.get("driver", ""),
        "model": md.get("name", ""),
        "quant": md.get("quant", ""),
        "engine": md.get("engine", ""),
        "runtime": md.get("runtime", ""),
        "ctx": md.get("ctx"),
        "kv_cache": md.get("kv_cache", ""),
        "speculative": bool(md.get("speculative")),
        "tok_s": tok,
        "pp_tok_s": vs._num(mt.get("pp_tok_s")),
        "ttft_ms": vs._num(mt.get("ttft_ms")),
        "acc_overall": vs._num(mt.get("acc_overall")),
        "n_questions": mt.get("n_questions"),
        "bank": mt.get("bank", ""),
        "tier": mt.get("tier", ""),
        "gpu_price_cny": cost.get("gpu_price_cny"),
        "ram_price_cny": cost.get("ram_price_cny"),
        "tok_per_1k_gpu": round(tok / (gp / 1000.0), 2) if tok and gp > 0 else None,
        "tok_per_1k_total": round(tok / ((gp + rp) / 1000.0), 2) if tok and (gp + rp) > 0 else None,
        "run_id": ev.get("run_id", ""),
        "method": ev.get("method", ""),
        "note": ev.get("note", ""),
    }
    return row


def collect(sub_dir=SUB_DIR):
    files = sorted(Path(sub_dir).glob("*.json")) if Path(sub_dir).exists() else []
    rows, bad = [], []
    for p in files:
        errs, warns, data = vs.validate_one(p)
        if errs:
            bad.append((p.name, errs))
            continue
        rows.append(flatten(data))
    return rows, bad, len(files)


def write_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in CSV_COLS})


CSS = """
*{box-sizing:border-box}
body{font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif;margin:0;background:#f6f7f9;color:#111827}
.wrap{max-width:1320px;margin:0 auto;padding:24px 20px 60px}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:17px;margin:28px 0 12px;padding-left:10px;border-left:4px solid #2563eb}
.sub{color:#6b7280;font-size:13px;margin:0 0 18px;line-height:1.7}
.sub a{color:#2563eb}
.cards{display:flex;gap:12px;flex-wrap:wrap}
.card{flex:1 1 150px;background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px}
.card .k{font-size:12px;color:#6b7280}
.card .v{font-size:22px;font-weight:700;margin-top:4px;line-height:1.3}
.card .v small{display:block;font-size:12px;font-weight:400;color:#6b7280;margin-top:2px}
.panel{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;margin:16px 0}
.filters{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.filters label{font-size:12px;color:#6b7280;display:flex;align-items:center;gap:5px}
.filters select,.filters input{padding:6px 9px;border:1px solid #d1d5db;border-radius:6px;font-size:13px;font-family:inherit;background:#fff;color:#111827}
.filters input[type=text]{width:170px}
.filters input[type=checkbox]{width:auto}
.filters .btn{padding:7px 13px;border-radius:6px;border:1px solid #2563eb;background:#2563eb;color:#fff;font-size:13px;cursor:pointer;font-family:inherit}
.filters .btn.ghost{background:#fff;color:#374151;border-color:#d1d5db}
.scroll{overflow-x:auto;background:#fff;border:1px solid #e5e7eb;border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}
th,td{padding:9px 10px;border-bottom:1px solid #eef0f3;text-align:right}
th{background:#f3f4f6;font-weight:600;color:#374151;position:sticky;top:0;cursor:pointer;user-select:none}
th:first-child,td:first-child,td.l,th.l{text-align:left}
tr:last-child td{border-bottom:none}
tr:hover td{background:#f8fafc}
.muted{color:#9ca3af}
.good{color:#059669;font-weight:700}
.badge{display:inline-block;border-radius:4px;padding:2px 7px;font-size:11px;font-weight:600;white-space:nowrap}
.badge.ok{background:#d1fae5;color:#065f46}
.badge.cm{background:#dbeafe;color:#1e40af}
.badge.est{background:#f3f4f6;color:#6b7280;border:1px solid #d1d5db}
.rank{display:inline-block;min-width:22px;text-align:center;border-radius:4px;background:#eff6ff;color:#1e40af;font-size:11px;font-weight:600;padding:1px 5px}
.rank.top{background:#fef3c7;color:#92400e}
.ev{color:#2563eb;text-decoration:none;font-size:12px}
.ev:hover{text-decoration:underline}
.foot{color:#6b7280;font-size:12px;margin-top:24px;line-height:1.9}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#6b7280;margin-top:10px}
.empty{padding:40px;text-align:center;color:#9ca3af;font-size:14px}
code{background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:12px}
"""


def build_html(rows, generated_at):
    counts = Counter(r["source_tier"] for r in rows)
    gpus = len({r["gpu"] for r in rows if r["gpu"]})
    models = len({r["model"] for r in rows if r["model"]})
    real = [r for r in rows if r["source_tier"] != "estimated" and r["tok_s"]]
    best = max(real, key=lambda x: x["tok_s"])["tok_s"] if real else None
    cards = [
        ("总提交", str(len(rows)), "%d 种硬件 · %d 个模型" % (gpus, models)),
        ("实测 measured", str(counts["measured"]), "附 runs/<id>.json 证据"),
        ("社区提交 community", str(counts["community"]), "写明测试方法"),
        ("推算 estimated", str(counts["estimated"]), "默认不参与排名"),
        ("最高实测速度", (_f(best, 1) + " tok/s") if best else "—", "仅实测/社区提交档"),
    ]
    cards_html = "".join(
        '<div class="card"><div class="k">%s</div><div class="v">%s<small>%s</small></div></div>' %
        (html.escape(k), html.escape(v), html.escape(s)) for k, v, s in cards)

    data_json = json.dumps(rows, ensure_ascii=False).replace("</", "<\\/")
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    blob_base = ("https://github.com/%s/blob/main/" % repo) if repo else "../"
    contrib_url = blob_base + "CONTRIBUTING.md"
    issue_url = ("https://github.com/%s/issues/new?template=benchmark-submission.yml" % repo) if repo else "../.github/ISSUE_TEMPLATE/benchmark-submission.yml"
    site_url = ("https://%s.github.io/%s/" % (repo.split("/")[0], repo.split("/")[-1])) if repo else ""
    meta = (
        '<meta name="description" content="Crowdsourced local LLM hardware benchmark leaderboard: '
        'compare measured tok/s, TTFT, accuracy and cost-effectiveness across GPUs, models and quantizations. '
        '本地大模型硬件众包跑分看板，按显卡/模型/量化对比实测 tok/s 与性价比。">\n'
        '<meta name="keywords" content="local LLM benchmark,tok/s,GPU benchmark,llama.cpp,Ollama,Qwen,GGUF,VRAM,本地大模型跑分,显卡天梯">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:title" content="Local LLM Hardware Benchmark Leaderboard · 本地大模型众包跑分看板">\n'
        '<meta property="og:description" content="Compare real local LLM inference speed and cost-effectiveness on your GPU, and submit your own measured results.">\n'
    )
    if site_url:
        meta += '<meta property="og:url" content="%s">\n<link rel="canonical" href="%s">\n' % (site_url, site_url)
    page = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Local LLM Hardware Benchmark Leaderboard · 本地大模型众包跑分看板</title>
__META__
<style>__CSS__</style></head><body><div class="wrap">
<h1>本地大模型众包跑分看板</h1>
<p class="sub">生成时间 __TIME__ · 数据来源 <code>community/submissions/*.json</code> · 由 GitHub Actions 自动聚合 ·
<a href="__CONTRIB__">如何提交成绩</a></p>
<div class="cards">__CARDS__</div>
<div class="panel"><div class="filters">
  <label><input type="checkbox" id="fMeasured" checked> 实测</label>
  <label><input type="checkbox" id="fCommunity" checked> 社区提交</label>
  <label><input type="checkbox" id="fEstimated"> 推算（默认隐藏）</label>
  <label>GPU <input type="text" id="fGpu" placeholder="如 5060 / 4090 / M4"></label>
  <label>模型 <input type="text" id="fModel" placeholder="如 Qwen4"></label>
  <label>量化 <input type="text" id="fQuant" placeholder="如 Q4_K_M"></label>
  <label>排序 <select id="fSort">
    <option value="tok_s">tok/s 降序</option>
    <option value="pp_tok_s">PP tok/s 降序</option>
    <option value="ttft_ms">TTFT 升序</option>
    <option value="acc_overall">准确率降序</option>
    <option value="tok_per_1k_gpu">性价比降序</option>
    <option value="submitted_at">提交时间降序</option>
  </select></label>
  <button class="btn ghost" id="fReset">重置</button>
  <span class="muted" id="fCount" style="margin-left:auto;font-size:12px"></span>
</div>
<div class="legend">
  <span><span class="badge ok">实测</span> 本仓库脚本跑出，可核对原始运行 JSON</span>
  <span><span class="badge cm">社区提交</span> 外部工具/手动实测，附测试方法</span>
  <span><span class="badge est">推算</span> 估算值，不参与真实排名</span>
</div></div>
<div class="scroll"><table><thead><tr>
<th data-k="rank">同配置名次</th><th data-k="source_tier" class="l">来源</th>
<th data-k="gpu" class="l">显卡</th><th data-k="vram_gb">显存(GB)</th>
<th data-k="ram_gb">内存(GB)</th><th data-k="model" class="l">模型</th>
<th data-k="quant" class="l">量化</th><th data-k="engine" class="l">引擎</th>
<th data-k="ctx">上下文</th><th data-k="tok_s">tok/s</th>
<th data-k="pp_tok_s">PP tok/s</th><th data-k="ttft_ms">TTFT(ms)</th>
<th data-k="acc_overall">准确率(%)</th><th data-k="tok_per_1k_gpu">tok/s/千元</th>
<th data-k="submitted_by" class="l">提交者</th><th data-k="method" class="l">证据 / 方法</th>
</tr></thead><tbody id="tb"></tbody></table></div>
<p class="foot">
说明：tok/s 为流式生成 decode 速度；<b>同配置名次</b>按「显卡 + 模型 + 量化 + 上下文」分组内按 tok/s 排序，跨模型/跨量化不可直接比较。
KV Cache 精度、MTP/投机解码、驱动与引擎版本对速度影响极大，详见每条证据/备注。
推算档默认隐藏，勾选后才显示，且不计入最高速度统计。提交数据以 MIT 许可开放，贡献授权见 <a href="__CONTRIB__">CONTRIBUTING.md</a>。
</p>
</div>
<script>
var ROWS = __DATA__;
var BLOB = __BLOB__;
var ISSUE_URL = __ISSUE__;
var CONTRIB_URL = __CONTRIB_JS__;
var META = {"measured":["实测","ok"],"community":["社区提交","cm"],"estimated":["推算","est"]};
function $(id){return document.getElementById(id);}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){
  return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
function fnum(v,nd){if(v==null||v==="")return "—";var x=Number(v);return isFinite(x)?x.toFixed(nd||1):"—";}
function key(r){return [r.gpu||"",r.model||"",r.quant||"",r.ctx||""].join("|");}
function rankMap(list){
  var g={};
  list.forEach(function(r){if(r.source_tier==="estimated"||!r.tok_s)return;var k=key(r);(g[k]=g[k]||[]).push(r);});
  var m={};
  Object.keys(g).forEach(function(k){
    g[k].sort(function(a,b){return (b.tok_s||0)-(a.tok_s||0);});
    g[k].forEach(function(r,i){m[r.id]=i+1;});
  });
  return m;
}
function render(){
  var tiers=[];
  if($("fMeasured").checked)tiers.push("measured");
  if($("fCommunity").checked)tiers.push("community");
  if($("fEstimated").checked)tiers.push("estimated");
  var gq=$("fGpu").value.trim().toLowerCase(),mq=$("fModel").value.trim().toLowerCase(),
      qq=$("fQuant").value.trim().toLowerCase(),sk=$("fSort").value,desc=sk!=="ttft_ms";
  var rows=ROWS.filter(function(r){
    if(tiers.indexOf(r.source_tier)<0)return false;
    if(gq&&!(r.gpu||"").toLowerCase().includes(gq))return false;
    if(mq&&!(r.model||"").toLowerCase().includes(mq))return false;
    if(qq&&!(r.quant||"").toLowerCase().includes(qq))return false;
    return true;
  }).sort(function(a,b){
    var x=a[sk],y=b[sk];
    if(x==null&&y==null)return 0;
    if(x==null)return 1;if(y==null)return -1;
    if(typeof x==="string")return desc?String(y).localeCompare(String(x)):String(x).localeCompare(String(y));
    return desc?y-x:x-y;
  });
  var rk=rankMap(rows);
  $("fCount").textContent="显示 "+rows.length+" / "+ROWS.length+" 条";
  var out=[];
  rows.forEach(function(r){
    var m=META[r.source_tier]||[r.source_tier,"est"];
    var rank=rk[r.id];
    var rkHtml=rank?'<span class="rank'+(rank===1?' top':'')+'">#'+rank+'</span>':'<span class="muted">—</span>';
    var ev=r.run_id?('<a class="ev" href="'+esc(BLOB)+'runs/'+esc(r.run_id)+'.json" target="_blank">'+esc(r.run_id)+'</a>')
      :(r.method?('<span title="'+esc(r.method)+'">'+esc(String(r.method).slice(0,42))+'</span>'):'<span class="muted">—</span>');
    var note=r.note?('<br><span class="muted">'+esc(String(r.note).slice(0,60))+'</span>'):'';
    var tok=r.source_tier==="estimated"?'<span class="muted">~'+fnum(r.tok_s)+'</span>'
      :'<span class="good">'+fnum(r.tok_s)+'</span>';
    out.push("<tr>"+
      "<td>"+rkHtml+"</td>"+
      '<td><span class="badge '+m[1]+'">'+m[0]+"</span></td>"+
      "<td class='l'>"+esc(r.gpu)+"</td><td>"+fnum(r.vram_gb)+"</td><td>"+fnum(r.ram_gb,0)+"</td>"+
      "<td class='l'>"+esc(r.model)+"</td><td class='l'>"+esc(r.quant)+"</td>"+
      "<td class='l'>"+esc(r.engine||r.runtime||"—")+"</td><td>"+fnum(r.ctx,0)+"</td>"+
      "<td>"+tok+"</td><td>"+fnum(r.pp_tok_s)+"</td><td>"+fnum(r.ttft_ms,0)+"</td>"+
      "<td>"+fnum(r.acc_overall)+"</td><td>"+fnum(r.tok_per_1k_gpu,1)+"</td>"+
      "<td class='l'>"+esc(r.submitted_by)+"</td><td class='l'>"+ev+note+"</td></tr>");
  });
  $("tb").innerHTML=out.length?out.join(""):'<tr><td colspan="16" class="empty">没有符合条件的成绩，换个筛选条件或 <a href="'+esc(ISSUE_URL)+'">提交一条</a></td></tr>';
}
["fMeasured","fCommunity","fEstimated","fGpu","fModel","fQuant","fSort"].forEach(function(id){
  $(id).addEventListener("input",render);$(id).addEventListener("change",render);
});
$("fReset").addEventListener("click",function(){
  $("fMeasured").checked=true;$("fCommunity").checked=true;$("fEstimated").checked=false;
  $("fGpu").value="";$("fModel").value="";$("fQuant").value="";$("fSort").value="tok_s";render();
});
render();
</script></body></html>
"""
    return (page.replace("__META__", meta)
                .replace("__CSS__", CSS)
                .replace("__TIME__", html.escape(generated_at))
                .replace("__CARDS__", cards_html)
                .replace("__DATA__", data_json)
                .replace("__BLOB__", json.dumps(blob_base))
                .replace("__ISSUE__", json.dumps(issue_url))
                .replace("__CONTRIB_JS__", json.dumps(contrib_url))
                .replace("__CONTRIB__", html.escape(contrib_url)))


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="聚合众包提交生成 Pages 看板与榜单")
    ap.add_argument("--sub-dir", default=str(SUB_DIR))
    ap.add_argument("--out-csv", default=str(OUT_DIR / "leaderboard.csv"))
    ap.add_argument("--out-json", default=str(OUT_DIR / "leaderboard.json"))
    ap.add_argument("--out-html", default=str(DOCS_DIR / "index.html"))
    ap.add_argument("--out-pages-json", default=str(DOCS_DIR / "leaderboard.json"),
                    help="同步输出给 Pages，供本机软件「跑分市场」在线拉取")
    args = ap.parse_args()

    rows, bad, n_files = collect(args.sub_dir)
    if bad:
        for name, errs in bad:
            print("[aggregate] 跳过无效提交 %s: %s" % (name, "; ".join(errs)), file=sys.stderr)
        return 1
    counts = Counter(r["source_tier"] for r in rows)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    rows.sort(key=lambda r: (r["source_tier"] == "estimated", -(r["tok_s"] or 0)))

    write_csv(rows, args.out_csv)
    board_json = json.dumps({
        "generated_at": now,
        "counts": dict(counts),
        "total": len(rows),
        "rows": rows,
    }, ensure_ascii=False, indent=2) + "\n"
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(board_json, encoding="utf-8")
    if args.out_pages_json:
        pp = Path(args.out_pages_json)
        pp.parent.mkdir(parents=True, exist_ok=True)
        pp.write_text(board_json, encoding="utf-8")
    Path(args.out_html).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_html).write_text(build_html(rows, now), encoding="utf-8")

    print("[aggregate] 读取 %d 个提交，有效 %d 条（实测 %d / 社区 %d / 推算 %d）" % (
        n_files, len(rows), counts["measured"], counts["community"], counts["estimated"]))
    print("[aggregate] 榜单: %s | %s" % (args.out_csv, args.out_json))
    print("[aggregate] 看板: %s" % args.out_html)
    return 0


if __name__ == "__main__":
    sys.exit(main())
