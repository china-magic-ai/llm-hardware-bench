# -*- coding: utf-8 -*-
"""生成报告：读取 data/runs.csv，输出 data/report.html（对比表格 + 生长曲线 + 性价比排行）。
纯标准库生成内联 SVG，不依赖任何第三方库或网络。
"""
import argparse
import html
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

CSS = """
*{box-sizing:border-box}
body{font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif;margin:0;background:#f6f7f9;color:#111827}
.wrap{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:17px;margin:32px 0 12px;padding-left:10px;border-left:4px solid #2563eb}
.sub{color:#6b7280;font-size:13px;margin:0 0 18px}
.cards{display:flex;gap:12px;flex-wrap:wrap}
.card{flex:1 1 170px;background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px}
.card .k{font-size:12px;color:#6b7280}
.card .v{font-size:22px;font-weight:700;margin-top:4px;line-height:1.3}
.card .v small{display:block;font-size:12px;font-weight:400;color:#6b7280;margin-top:2px}
.scroll{overflow-x:auto;background:#fff;border:1px solid #e5e7eb;border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}
th,td{padding:9px 10px;border-bottom:1px solid #eef0f3;text-align:right}
th{background:#f3f4f6;font-weight:600;color:#374151;position:sticky;top:0}
th:first-child,td:first-child,td.l,th.l{text-align:left}
tr:last-child td{border-bottom:none}
tr.new td{background:#eff6ff}
.muted{color:#9ca3af}
.good{color:#059669;font-weight:600}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(520px,1fr));gap:16px}
.chart{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:10px}
.foot{color:#6b7280;font-size:12px;margin-top:26px;line-height:1.8}
.tag{display:inline-block;background:#eef2ff;color:#3730a3;border-radius:4px;padding:1px 6px;font-size:12px}
.topbar{position:sticky;top:0;z-index:60;background:#fff;border-bottom:1px solid #e5e7eb;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.topbar .inner{max-width:1180px;margin:0 auto;padding:9px 20px;display:flex;gap:9px;align-items:center;flex-wrap:wrap}
.topbar .brand{font-weight:700;font-size:14px;margin-right:4px;white-space:nowrap}
.topbar select,.topbar input[type=text]{padding:6px 9px;border:1px solid #d1d5db;border-radius:6px;font-size:13px;font-family:inherit;background:#fff;color:#111827}
.topbar select:disabled{color:#9ca3af;background:#f9fafb}
.topbar #tbModel{max-width:330px}
.topbar #tbTier{max-width:250px}
.topbar #tbLabel{width:130px}
.topbar #tbRun{padding:7px 15px;border-radius:6px;border:1px solid #2563eb;background:#2563eb;color:#fff;font-size:13px;font-weight:600;cursor:pointer;font-family:inherit;white-space:nowrap}
.topbar #tbRun:disabled{opacity:.55;cursor:not-allowed}
.topbar .st{font-size:12px;color:#6b7280;margin-left:auto;text-align:right;white-space:nowrap}
.topbar .st.warn{color:#b45309}
.topbar .st.err{color:#b91c1c}
.topbar .st a{color:#2563eb}
"""

ACC_COLS = [("acc_math", "数学"), ("acc_knowledge", "知识"), ("acc_chinese", "中文"),
            ("acc_logic", "逻辑"), ("acc_code", "代码"), ("acc_instruction", "指令")]

# ---------------------------------------------------------------------------
# 顶部测试条：直接连本机控制台（http://127.0.0.1:8010）选模型/题库并开跑。
# 面板页内嵌本报告时（iframe）自动隐藏，避免按钮重复。
# ---------------------------------------------------------------------------
TOPBAR_HTML = (
    '<div class="topbar" id="topbar">'
    '<div class="inner">'
    '<span class="brand">&#9889; 测试控制台</span>'
    '<select id="tbModel" disabled><option value="">检测控制台 ...</option></select>'
    '<select id="tbTier" disabled></select>'
    '<input type="text" id="tbLabel" placeholder="本次标签（可选）" maxlength="30">'
    '<button id="tbRun" onclick="tbStart()" disabled>开始测试</button>'
    '<span class="st" id="tbStatus">正在检测本地控制台 ...</span>'
    '</div></div>'
)

TOPBAR_JS = r"""<script>
(function(){
  var self = window.self !== window.top;
  if(self){ var tb = document.getElementById('topbar'); if(tb) tb.style.display = 'none'; return; }
  var API = (location.protocol.indexOf('http') === 0 && location.port === '8010') ? '' : 'http://127.0.0.1:8010';
  var connected = false, busy = false, since = 0, timer = null, opts = null;

  function $(id){ return document.getElementById(id); }
  function setSt(text, cls){
    var el = $('tbStatus');
    el.className = 'st' + (cls ? ' ' + cls : '');
    el.textContent = text;
  }
  function api(path, body, timeoutMs){
    var ctl = new AbortController();
    var t = setTimeout(function(){ ctl.abort(); }, timeoutMs || 4000);
    var init = {signal: ctl.signal, cache: 'no-store'};
    if(body){ init.method = 'POST'; init.headers = {'Content-Type': 'application/json'}; init.body = JSON.stringify(body); }
    return fetch(API + path, init).then(function(r){ return r.json(); }).finally(function(){ clearTimeout(t); });
  }
  function fillOptions(o){
    opts = o;
    var ms = $('tbModel'), prev = ms.value;
    ms.innerHTML = '';
    if(!o.models || !o.models.length){
      var op0 = document.createElement('option');
      op0.value = ''; op0.textContent = '未发现 Qwen4 模型';
      ms.appendChild(op0);
    } else {
      o.models.forEach(function(m){
        var op = document.createElement('option');
        op.value = m.id;
        op.textContent = m.display + (m.active ? '  ● 运行中' : '');
        ms.appendChild(op);
      });
      ms.value = (prev && o.models.some(function(m){ return m.id === prev; })) ? prev : (o.active_model_id || o.models[0].id);
    }
    ms.disabled = false;
    var ts = $('tbTier');
    if(!ts.options.length){
      o.tiers.forEach(function(t){
        var op = document.createElement('option');
        op.value = t.key; op.textContent = t.name;
        ts.appendChild(op);
      });
      ts.value = o.default_tier;
    }
    ts.disabled = false;
  }
  function refreshStatus(){
    if(!connected || busy) return;
    api('/api/options', null, 3000).then(function(o){
      fillOptions(o);
      var srv = o.server || {};
      setSt((srv.running ? '服务运行中 · ' + (srv.quant || '') : '服务未启动') + (o.busy ? ' · 有任务在跑' : ' · 点「开始测试」即可'));
      $('tbRun').disabled = !!(o.busy) || !o.models || !o.models.length;
      if(o.busy && !timer){ busy = true; timer = setInterval(poll, 1000); }
    }).catch(function(){});
  }
  function init(){
    api('/api/options', null, 2500).then(function(o){
      connected = true;
      fillOptions(o);
      $('tbRun').disabled = false;
      refreshStatus();
      setInterval(refreshStatus, 8000);
    }).catch(function(){
      connected = false;
      $('tbModel').disabled = true;
      $('tbTier').disabled = true;
      $('tbRun').disabled = false;
      $('tbRun').textContent = '打开控制台 ↗';
      setSt('未检测到本地控制台：请先双击 start_panel.bat，或点右侧按钮打开控制台页', 'warn');
    });
  }
  function poll(){
    api('/api/status?since=' + since, null, 3000).then(function(s){
      since = s.log_total || since;
      var el = s.started_at ? Math.max(0, Math.round((s.finished_at || Date.now() / 1000) - s.started_at)) : 0;
      if(s.state === 'loading' || s.state === 'running'){
        busy = true;
        $('tbRun').disabled = true; $('tbRun').textContent = '测试中 ...';
        setSt((s.step || '运行中') + ' · ' + el + 's');
      } else if(s.state === 'done'){
        busy = false; clearInterval(timer); timer = null;
        $('tbRun').disabled = false; $('tbRun').textContent = '开始测试';
        setSt('测试完成，正在刷新报告 ...', '');
        setTimeout(function(){ location.reload(); }, 1200);
      } else if(s.state === 'error' || s.state === 'cancelled'){
        busy = false; clearInterval(timer); timer = null;
        $('tbRun').disabled = false; $('tbRun').textContent = '开始测试';
        setSt(s.state === 'error' ? ('测试失败：' + (s.step || '请查看控制台日志')) : '已取消测试', 'err');
      } else {
        busy = false; clearInterval(timer); timer = null;
        $('tbRun').disabled = false; $('tbRun').textContent = '开始测试';
      }
    }).catch(function(){});
  }
  window.tbStart = function(){
    if(!connected){ window.open('http://127.0.0.1:8010/', '_blank'); return; }
    if(busy) return;
    var mid = $('tbModel').value;
    if(!mid){ alert('没有可用的 Qwen4 模型'); return; }
    var body = {model_id: mid, tier: $('tbTier').value, label: $('tbLabel').value.trim()};
    api('/api/run', body, 5000).then(function(r){
      if(!r.ok){ alert(r.error || '启动失败'); return; }
      busy = true; since = 0;
      $('tbRun').disabled = true; $('tbRun').textContent = '测试中 ...';
      setSt('准备启动模型服务 ...');
      if(timer) clearInterval(timer);
      timer = setInterval(poll, 1000);
    }).catch(function(e){
      connected = false;
      setSt('连接控制台失败，请确认 start_panel.bat 仍在运行', 'err');
    });
  };
  if(document.readyState === 'loading'){ document.addEventListener('DOMContentLoaded', init); } else { init(); }
})();
</script>"""


def _inject_topbar(doc):
    """把顶部测试条插到 <body> 后、脚本插到 </body> 前（避免 % 格式化冲突）。"""
    doc = doc.replace("<body>", "<body>" + TOPBAR_HTML, 1)
    if "</body>" in doc:
        doc = doc.replace("</body>", TOPBAR_JS + "</body>", 1)
    return doc


_TIER_NAMES = {"basic": "基础", "quick": "快速", "core": "标准", "full": "完整"}


def _bank_version(bank):
    """'v2-core' -> 'v2'；无 tier 的旧值原样返回。"""
    s = str(bank or "")
    return s.split("-")[0] if "-" in s else s


def _tier_label(r):
    """显示题库档位，如 'core·标准 180题'。"""
    bank = str(r.get("bank") or "")
    tier = (r.get("tier") or (bank.split("-")[-1] if "-" in bank else "")).strip()
    if not tier:
        return ""
    name = _TIER_NAMES.get(tier, "")
    n = r.get("n_questions") or ""
    s = tier + (("·" + name) if name else "")
    if n not in ("", None):
        s += " " + str(n) + "题"
    return s


def _f(v, nd=1):
    try:
        x = float(v)
        if x == 0:
            return "0"
        return ("%." + str(nd) + "f") % x
    except Exception:
        return ""


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def nice_step(span, target=4):
    if span <= 0:
        return 1
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def line_chart(points, title, unit, color="#2563eb", width=640, height=270):
    """points: [(xlab1, xlab2, value or None)]，返回内联 SVG 字符串。"""
    pad_l, pad_r, pad_t, pad_b = 58, 22, 46, 56
    vals = [p[2] for p in points if p[2] is not None]
    svg = ['<svg viewBox="0 0 %d %d" width="100%%" role="img" xmlns="http://www.w3.org/2000/svg">' % (width, height)]
    svg.append('<text x="%d" y="24" font-size="14" font-weight="700" fill="#111827" '
               'font-family="Microsoft YaHei,sans-serif">%s</text>' % (pad_l - 40, html.escape(title)))
    if not vals:
        svg.append('<text x="%d" y="%d" font-size="13" fill="#9ca3af">暂无数据</text>' % (width // 2 - 30, height // 2))
        svg.append('</svg>')
        return "".join(svg)

    vmin, vmax = min(vals), max(vals)
    if vmax == vmin:
        vmax = vmin + (abs(vmin) * 0.1 or 1)
    ymin = math.floor((vmin - (vmax - vmin) * 0.08) / 1) 
    ymax = math.ceil(vmax + (vmax - vmin) * 0.15)
    if ymax <= ymin:
        ymax = ymin + 1
    step = nice_step(ymax - ymin, 4)
    ymin = math.floor(ymin / step) * step
    ymax = math.ceil(ymax / step) * step
    if ymax == ymin:
        ymax = ymin + step

    def ypos(v):
        return pad_t + (ymax - v) / (ymax - ymin) * (height - pad_t - pad_b)

    # grid + y ticks
    n = int(round((ymax - ymin) / step))
    for i in range(n + 1):
        v = ymin + i * step
        y = ypos(v)
        svg.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e5e7eb" stroke-width="1"/>' % (
            pad_l, y, width - pad_r, y))
        lab = ("%g" % round(v, 2))
        svg.append('<text x="%d" y="%.1f" font-size="11" fill="#6b7280" text-anchor="end">%s</text>' % (
            pad_l - 8, y + 4, lab))
    svg.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#9ca3af" stroke-width="1"/>' % (
        pad_l, pad_t, pad_l, height - pad_b))
    svg.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#9ca3af" stroke-width="1"/>' % (
        pad_l, height - pad_b, width - pad_r, height - pad_b))

    m = max(len(points), 1)
    inner_w = width - pad_l - pad_r
    xs = [pad_l + 24 + (inner_w - 48) * (i / (m - 1) if m > 1 else 0.5) for i in range(m)]

    # line segments (skip None)
    seg = []
    for i, p in enumerate(points):
        v = p[2]
        if v is None:
            if len(seg) >= 2:
                svg.append('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>' % (
                    color, " ".join("%.1f,%.1f" % xy for xy in seg)))
            seg = []
            continue
        seg.append((xs[i], ypos(v)))
    if len(seg) >= 2:
        svg.append('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>' % (
            color, " ".join("%.1f,%.1f" % xy for xy in seg)))

    for i, p in enumerate(points):
        x = xs[i]
        # x labels（两行：第一行标签/序号，第二行日期）
        svg.append('<text x="%.1f" y="%d" font-size="10" fill="#6b7280" text-anchor="middle">%s</text>' % (
            x, height - pad_b + 16, html.escape(str(p[0])[:10])))
        svg.append('<text x="%.1f" y="%d" font-size="10" fill="#9ca3af" text-anchor="middle">%s</text>' % (
            x, height - pad_b + 31, html.escape(str(p[1])[:7])))
        v = p[2]
        if v is None:
            continue
        y = ypos(v)
        svg.append('<circle cx="%.1f" cy="%.1f" r="4.5" fill="#fff" stroke="%s" stroke-width="2.5"/>' % (x, y, color))
        if i == 0 and m > 1:
            anchor, lx = "start", x + 8
        elif i == m - 1 and m > 1:
            anchor, lx = "end", x - 8
        else:
            anchor, lx = "middle", x
        ly = y - 9 if y - 9 >= pad_t + 10 else y + 18
        svg.append('<text x="%.1f" y="%.1f" font-size="11" font-weight="600" fill="#111827" text-anchor="%s">%s%s</text>' % (
            lx, ly, anchor, ("%g" % round(v, 1)), unit))
    svg.append('</svg>')
    return "".join(svg)


def build_report(data_dir=common.DATA_DIR):
    data_dir = Path(data_dir)
    rows = common.load_csv(data_dir / "runs.csv")
    if not rows:
        # 还没有任何测试记录：也先在本地生成一个空态页，避免“文件不存在”
        doc = ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
               '<meta name="viewport" content="width=device-width,initial-scale=1">'
               '<title>本机硬件评测报告</title><style>%s</style></head><body><div class="wrap">'
               '<h1>本机硬件评测报告</h1>'
               '<p class="sub">生成时间 %s · 共 0 次记录</p>'
               '<div class="card" style="max-width:760px">还没有测试记录。先双击 <code>start_panel.bat</code> 启动本机控制台，'
               '然后直接用页面顶部的「⚡ 测试控制台」选模型量化版本与题库档位、点「开始测试」即可；'
               '也可以双击 <code>start_llm.bat</code> 后运行 <code>python scripts\\run_all.py --label "基线"</code>。<br><br>'
               '跑完后本页会自动更新为对比表格 + 生长曲线 + 性价比排行。</div>'
               '</div></body></html>') % (CSS, common.now_str())
        doc = _inject_topbar(doc)
        out = data_dir / "report.html"
        out.write_text(doc, encoding="utf-8")
        return out
    for r in rows:
        r["_tok"] = _num(r.get("tok_s"))
        r["_acc"] = _num(r.get("acc_overall"))
        r["_gp"] = _num(r.get("gpu_price_cny"))
        r["_rp"] = _num(r.get("ram_price_cny"))
        r["_tp"] = _num(r.get("tok_per_1k_gpu"))
        r["_tt"] = _num(r.get("tok_per_1k_total"))

    latest = rows[-1]
    cards = [
        ("显卡", html.escape(latest.get("gpu") or "—"), "显存 %s GB" % (latest.get("vram_gb") or "?")),
        ("tok/s（生成速度）", _f(latest.get("tok_s")) or "—", "中位数"),
        ("题库准确率", (_f(latest.get("acc_overall")) + "%") if latest.get("acc_overall") not in ("", None) else "—",
         "%s 题" % latest.get("n_questions", "")),
        ("性价比", _f(latest.get("tok_per_1k_gpu")) or "—", "tok/s 每千元显卡"),
        ("最近一次", html.escape((latest.get("time", "") or "")[5:16]), html.escape(latest.get("label", "") or "")),
    ]
    cards_html = "".join(
        '<div class="card"><div class="k">%s</div><div class="v">%s<small>%s</small></div></div>' % (k, v, s)
        for k, v, s in cards)

    # 明细表（关键指标靠左，维度细分与辅助字段靠右）
    th = ["时间", "标签", "题库", "题库档位", "显卡", "显存(GB)", "显卡价(¥)", "内存(GB)", "内存价(¥)",
          "模型", "量化", "tok/s", "准确率(%)", "TTFT(ms)",
          "数学", "知识", "中文", "逻辑", "代码", "指令",
          "上下文(tokens)", "最大输入(tokens)", "tok/s/千元(显卡)", "tok/s/千元(显卡+内存)"]
    head = "".join("<th>%s</th>" % h for h in th)
    body = []
    for r in reversed(rows):
        cls = ' class="new"' if r is latest else ""
        tds = [
            html.escape(r.get("time", "")[:16]), html.escape(r.get("label", "")) or '<span class="muted">—</span>',
            html.escape(_bank_version(r.get("bank", ""))) or '<span class="muted">—</span>',
            html.escape(_tier_label(r)),
            html.escape(r.get("gpu", "")), _f(r.get("vram_gb")), (_f(r.get("gpu_price_cny"), 0) or '<span class="muted">—</span>'),
            html.escape(str(r.get("ram_gb", ""))),
            (_f(r.get("ram_price_cny"), 0) or '<span class="muted">—</span>'),
            html.escape(r.get("model", "")), html.escape(r.get("quant", "")),
            '<span class="good">%s</span>' % _f(r.get("tok_s")), _f(r.get("acc_overall")),
            _f(r.get("ttft_ms"), 0),
        ]
        for k, _ in ACC_COLS:
            tds.append(_f(r.get(k)))
        tds.append(html.escape(str(r.get("ctx", ""))))
        mi = r.get("max_input_tokens", "")
        if mi in ("", None):
            try:
                mi = int(r.get("ctx")) - 2048 if r.get("ctx") else ""
                if mi <= 0:
                    mi = ""
            except (TypeError, ValueError):
                mi = ""
        tds.append(html.escape(str(mi)) if mi != "" else '<span class="muted">—</span>')
        tds.append(_f(r.get("tok_per_1k_gpu"), 1) or '<span class="muted">—</span>')
        tds.append(_f(r.get("tok_per_1k_total"), 1) or '<span class="muted">—</span>')
        body.append("<tr%s>%s</tr>" % (cls, "".join("<td>%s</td>" % c for c in tds)))
    table_html = '<div class="scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
        head, "".join(body))

    # 曲线：每行一个点
    n = len(rows)
    speed_pts, acc_pts = [], []
    for i, r in enumerate(rows, 1):
        lab1 = (r.get("label") or ("#%d" % i))[:10]
        d = (r.get("time") or "")[5:10]
        speed_pts.append((lab1, d, r["_tok"] if r["_tok"] else None))
        acc_pts.append((lab1, d, r["_acc"] if r["_acc"] is not None else None))
    charts = (
        '<div class="chart">%s</div>' % line_chart(speed_pts, "tok/s 走势（每次测试生成速度中位数）", "", "#2563eb", 640, 270)
        + '<div class="chart">%s</div>' % line_chart(acc_pts, "题库准确率走势（%）", "%", "#059669", 640, 270)
    )

    # 硬件性价比排行：按显卡分组取最新一次
    by_gpu = {}
    for r in rows:
        by_gpu[r.get("gpu", "")] = r
    rank_rows = sorted(by_gpu.values(), key=lambda r: (r["_tp"] if r["_tp"] else -1), reverse=True)
    rank_html_items = []
    for r in rank_rows:
        rank_html_items.append(
            "<tr><td class='l'>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='l'>%s</td></tr>" % (
                html.escape(r.get("gpu", "")), _f(r.get("vram_gb")), _f(r.get("gpu_price_cny"), 0) or "—",
                _f(r.get("ram_gb"), 0), _f(r.get("ram_price_cny"), 0) or "—",
                '<span class="good">%s</span>' % _f(r.get("tok_s")), _f(r.get("acc_overall")),
                _f(r.get("tok_per_1k_gpu")) or "—"))
    rank_html = ('<div class="scroll"><table><thead><tr><th class="l">显卡</th><th>显存(GB)</th><th>显卡价(¥)</th>'
                 '<th>内存(GB)</th><th>内存价(¥)</th><th>tok/s</th><th>准确率(%%)</th><th class="l">tok/s 每千元显卡</th></tr></thead>'
                 '<tbody>%s</tbody></table></div>') % "".join(rank_html_items)

    doc = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>本机硬件评测报告</title><style>%s</style></head><body><div class="wrap">'
        '<h1>本机硬件评测报告</h1>'
        '<p class="sub">生成时间 %s · 共 %d 次记录 · 数据源 runs.csv · 价格来自 prices.csv（手动维护）</p>'
        '<div class="cards">%s</div>'
        '<h2>记录明细（最新在上，蓝底为最新一次）</h2>%s'
        '<h2>生长曲线</h2><div class="charts">%s</div>'
        '<h2>硬件性价比排行（同一显卡取最新一次）</h2>%s'
        '<p class="foot">说明：tok/s 为流式生成 decode 速度中位数（固定 prompt，temperature=0）；准确率为 questions.json 自动判分结果'
        '（题库未随本仓库分发，需按上游许可自行准备 questions.json；basic=旧48题 / quick=60 / core=180 / full=480）；'
        '“—”表示 prices.csv 中尚未维护对应价格。换硬件后先双击 start_panel.bat，再用页面顶部「⚡ 测试控制台」选模型/题库点「开始测试」（也可跑 run_all.py），即可看到曲线生长。</p>'
        '</div></body></html>'
    ) % (CSS, common.now_str(), n, cards_html, table_html, charts, rank_html)
    doc = _inject_topbar(doc)

    out = data_dir / "report.html"
    out.write_text(doc, encoding="utf-8")
    return out


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="生成 report.html（表格 + 曲线）")
    ap.add_argument("--data-dir", default=str(common.DATA_DIR))
    args = ap.parse_args()
    p = build_report(args.data_dir)
    if not (Path(args.data_dir) / "runs.csv").exists():
        print("[report] 尚无测试记录，已生成空态页:", p)
    else:
        print("[report] 已生成:", p)


if __name__ == "__main__":
    main()
