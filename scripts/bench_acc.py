# -*- coding: utf-8 -*-
"""准确率测试：把 questions.json 里的题逐题发给模型，按规则自动判分。
支持判分规则：choice / numeric / exact / literal / regex / json / contains / ifeval。
支持题库分层（tier）：basic（旧 48 题）/ quick（60）/ core（180，默认）/ full（480）/ all。
仅依赖标准库。
"""
import argparse
import ast
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import ifeval_rules

_PUNCT_RE = re.compile(r"[\s，。,.!?！？、;；:：\"'“”‘’()（）\[\]【】]+")
TIER_ORDER = {"quick": 0, "core": 1, "full": 2}


def _norm_text(s):
    return _PUNCT_RE.sub("", str(s).lower())


# --------------------------------------------------------------------------
# 各判分规则
# --------------------------------------------------------------------------

def _parse_number(s):
    """解析数字，支持整数/小数/千分位/正负号/分数 a/b/LaTeX \\frac{a}{b}/百分号。"""
    t = str(s or "").strip()
    if not t:
        return None
    t = t.replace(",", "").replace("，", "").replace("$", "").replace("¥", "").replace("￥", "")
    t = re.sub(r"\\(?:left|right|,|;|!)", "", t)
    t = t.strip()
    m = re.fullmatch(r"\\(?:d|t)?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", t)
    if m:
        a, b = _parse_number(m.group(1)), _parse_number(m.group(2))
        if a is not None and b not in (None, 0):
            return a / b
    t2 = t.rstrip("。.\u3002")
    if t2.endswith("%"):
        base = _parse_number(t2[:-1])
        return None if base is None else base / 100.0
    try:
        return float(t2)
    except Exception:
        pass
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)", t2)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        if b != 0:
            return a / b
    return None


def grade_numeric(ans, out):
    exp = _parse_number(ans)
    if exp is None:
        return False, out[:40]
    got = _parse_number(out)
    if got is None:
        nums = re.findall(r"-?\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?", str(out).replace(",", ""))
        for tok in reversed(nums):
            got = _parse_number(tok)
            if got is not None:
                break
    if got is None:
        return False, out[:40]
    ok = abs(got - exp) <= 1e-6 * max(1.0, abs(exp))
    return ok, ("%g" % got)


_CHOICE_ANSWER_RE = re.compile(
    r"(?:正确答案|答案|选项|选择|answer|ans)\s*(?:是|为|is|[:：])?\s*[\(\（]?([A-J])[\)\）]?", re.I)


def extract_choice(out):
    """从模型输出里稳健地提取选项字母（A-J），避免把 'Answer' 的 A 当成答案。"""
    s = str(out or "").strip()
    if not s:
        return ""
    if re.match(r"^[\s\*\"'`（(【\[]*([A-Ja-j])[\s\*\"'`）)】\].。、:：]*$", s):
        return re.match(r"^[\s\*\"'`（(【\[]*([A-Ja-j])", s).group(1).upper()
    m = _CHOICE_ANSWER_RE.search(s)
    if m:
        return m.group(1).upper()
    ms = re.findall(r"[\(\（]\s*([A-J])\s*[\)\）]", s, flags=re.I)
    if ms:
        return ms[-1].upper()
    tokens = re.findall(r"(?<![A-Za-z])([A-J])(?![A-Za-z])", s)
    if tokens:
        return tokens[-1].upper()
    return ""


def _norm_exact(s):
    t = str(s or "").strip().lower()
    t = t.strip("`*\"'“”‘’ ")
    t = t.replace(",", "").replace("，", "")
    t = re.sub(r"\s+", "", t)
    t = t.strip("。.")
    return t


def grade_literal(ans, out):
    s = str(out or "").strip()
    s2 = re.sub(r"^```(?:python)?\s*|\s*```$", "", s, flags=re.I).strip()
    expv = None
    try:
        expv = ast.literal_eval(str(ans))
    except Exception:
        expv = None
    for cand in (s, s2):
        if not cand:
            continue
        try:
            v = ast.literal_eval(cand)
            if expv is not None and v == expv:
                return True, str(v)[:40]
        except Exception:
            continue
    if _norm_exact(ans) == _norm_exact(s2):
        return True, s2[:40]
    return False, s2[:40]


def grade(q, text):
    """返回 (是否正确, 提取到的答案摘要)"""
    g = q.get("grading", "contains")
    ans = q.get("answer")
    out = (text or "").strip()
    if not out:
        return False, ""
    if g == "numeric":
        return grade_numeric(ans, out)
    if g == "choice":
        exp = re.sub(r"[^A-J]", "", str(ans).upper())[:1]
        got = extract_choice(out)
        return bool(exp and got == exp), got or out[:20]
    if g == "exact":
        return _norm_exact(out) == _norm_exact(ans), out[:40]
    if g == "literal":
        return grade_literal(ans, out)
    if g == "regex":
        return re.search(str(ans), out) is not None, out[:40]
    if g == "json":
        s = out
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I).strip()
        try:
            return json.loads(s) == ans, out[:60]
        except Exception:
            return False, out[:60]
    if g == "ifeval":
        rules = (ans or {}).get("rules") if isinstance(ans, dict) else None
        ok, detail = ifeval_rules.check(rules, out)
        return ok, detail
    if g == "contains":
        accepts = ans if isinstance(ans, list) else [ans]
        n = _norm_text(out)
        return any(_norm_text(x) in n for x in accepts), out[:40]
    return False, out[:40]


# --------------------------------------------------------------------------
# 题库分层过滤
# --------------------------------------------------------------------------

def filter_by_tier(questions, tier):
    """tier: basic / quick / core / full / all。quick⊂core⊂full 为嵌套集。
    若自定义题库没有 tier 字段，则不过滤。
    """
    tier = (tier or "all").strip().lower()
    if tier in ("", "all"):
        return questions
    if not any(q.get("tier") for q in questions):
        return questions
    if tier == "basic":
        return [q for q in questions if q.get("tier") == "basic"]
    if tier not in TIER_ORDER:
        raise ValueError("未知 tier: %s（可选 basic / quick / core / full / all）" % tier)
    lim = TIER_ORDER[tier]
    return [q for q in questions if q.get("tier") in TIER_ORDER and TIER_ORDER[q["tier"]] <= lim]


def ask(base_url, model, messages, max_tokens, temperature=0.0, timeout=600):
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": 1.0,
        "seed": 0,
        "stream": False,
    }
    j = common.http_json(common.norm_base_url(base_url) + "/chat/completions", payload, timeout=timeout)
    ch = (j.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    usage = j.get("usage") or {}
    return content, reasoning, usage


def run_accuracy(base_url, model=None, questions_path=None, max_tokens=2048, limit=0,
                 categories=None, timeout=600, keep_items=True, tier="core"):
    base_url = common.norm_base_url(base_url)
    qp = Path(questions_path) if questions_path else common.QUESTIONS_PATH
    qdata = json.loads(qp.read_text(encoding="utf-8"))
    questions = qdata.get("questions", [])
    questions = filter_by_tier(questions, tier)
    if categories:
        cats = {c.strip() for c in categories.split(",") if c.strip()}
        questions = [q for q in questions if q.get("category") in cats]
    if limit and limit > 0:
        questions = questions[:limit]
    if not questions:
        raise RuntimeError("题库过滤后没有题目（tier=%s, categories=%s）" % (tier, categories))

    try:
        models = common.list_models(base_url)
    except Exception as e:
        raise RuntimeError(
            "无法连接 %s（%s）。请先启动本地模型服务（如运行 start_llm.bat），再重新运行。" % (base_url, e))
    model = model or (models[0] if models else "local")
    props = common.get_props(base_url)
    model_path = props.get("model_path") or ""
    quant = common.guess_quant(model_path) or common.guess_quant(model)
    system_prompt = qdata.get("system_prompt", "")

    cat_names = {c["key"]: c["name"] for c in qdata.get("categories", [])}
    by_cat = {k: {"name": cat_names.get(k, k), "total": 0, "correct": 0} for k in cat_names}
    items, wrong = [], []
    t_all = time.perf_counter()
    for i, q in enumerate(questions, 1):
        messages = []
        sp = q.get("system_prompt") or system_prompt
        if sp:
            messages.append({"role": "system", "content": sp})
        messages.append({"role": "user", "content": q["prompt"]})
        t0 = time.perf_counter()
        try:
            content, reasoning, usage = ask(base_url, model, messages, max_tokens, timeout=timeout)
        except Exception as e:
            content, reasoning, usage = "", "", {}
            print("[acc] 第 %d 题请求失败: %s" % (i, e), flush=True)
        dt = time.perf_counter() - t0
        ok, extracted = grade(q, content)
        cat = q.get("category", "other")
        if cat not in by_cat:
            by_cat[cat] = {"name": cat_names.get(cat, cat), "total": 0, "correct": 0}
        by_cat[cat]["total"] += 1
        if ok:
            by_cat[cat]["correct"] += 1
        else:
            wrong.append({"id": q["id"], "prompt": q["prompt"][:60], "expected": q.get("answer"),
                          "output": (content or "")[:120]})
        item = {"id": q["id"], "category": cat, "source": q.get("source", ""),
                "correct": ok, "extracted": extracted,
                "output": (content or "").strip()[:160], "latency_s": round(dt, 2),
                "completion_tokens": (usage or {}).get("completion_tokens", 0),
                "reasoning_chars": len(reasoning or "")}
        if keep_items:
            items.append(item)
        mark = "✓" if ok else "✗"
        print("[acc] %2d/%d %s %-24s 输出=%-20s 用时%.1fs" % (
            i, len(questions), mark, q["id"], repr((content or "")[:24]), dt), flush=True)

    total = len(questions)
    correct = sum(v["correct"] for v in by_cat.values())
    for v in by_cat.values():
        v["accuracy"] = round(v["correct"] / v["total"], 4) if v["total"] else 0.0
    elapsed = round(time.perf_counter() - t_all, 1)
    return {
        "model": model,
        "base_url": base_url,
        "model_path": model_path,
        "quant": quant,
        "bank": {
            "name": qdata.get("name", ""),
            "version": qdata.get("version", ""),
            "tier": (tier or "all"),
            "seed": qdata.get("seed"),
        },
        "total": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else 0.0,
        "accuracy_pct": round(100.0 * correct / total, 1) if total else 0.0,
        "by_category": by_cat,
        "elapsed_s": elapsed,
        "max_tokens": max_tokens,
        "measured_at": common.now_str(),
        "wrong": wrong,
        "items": items,
    }


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="题库准确率测试")
    ap.add_argument("--base-url", default=common.DEFAULT_BASE_URL)
    ap.add_argument("--model", default="")
    ap.add_argument("--questions", default="", help="题库 JSON 路径（默认根目录 questions.json）")
    ap.add_argument("--tier", default="core", help="题库层级：basic/quick/core/full/all，默认 core")
    ap.add_argument("--max-tokens", type=int, default=2048)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 题（调试用）")
    ap.add_argument("--categories", default="", help="只跑指定维度，逗号分隔，如 math,code")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--out", default="", help="写入 JSON 文件路径")
    ap.add_argument("--no-items", action="store_true", help="不保存逐题明细")
    args = ap.parse_args()
    try:
        res = run_accuracy(args.base_url, args.model or None, args.questions or None,
                           args.max_tokens, args.limit, args.categories, args.timeout,
                           keep_items=not args.no_items, tier=args.tier)
    except Exception as e:
        print("[acc] 失败:", e, file=sys.stderr)
        sys.exit(1)
    print("\n[acc] 题库=%s | 层级=%s | 总分 %d/%d = %.1f%%" % (
        res["bank"]["name"], res["bank"]["tier"], res["correct"], res["total"], res["accuracy_pct"]))
    for k, v in res["by_category"].items():
        if v["total"]:
            print("        %-12s %d/%d = %.1f%%" % (v["name"], v["correct"], v["total"], v["accuracy"] * 100))
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(txt, encoding="utf-8")
        print("[acc] 已写入:", args.out)
    else:
        print(txt)


if __name__ == "__main__":
    main()
