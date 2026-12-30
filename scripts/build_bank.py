# -*- coding: utf-8 -*-
"""从 sources/ 下的开源题库抽样、清洗、统一格式，生成 questions.json。

用法：
  python scripts/build_bank.py            # 重新生成 questions.json（固定种子，可复现）
  python scripts/build_bank.py --check    # 只校验现有 questions.json 的结构与统计

题库来源（均为公开评测集，仅本地个人评测使用）：
  CMMLU / C-Eval       中文多学科选择题（CC BY-NC-SA 4.0）
  MMLU-Pro             英文学科选择题，10 选项（MIT）
  GSM8K                英文数学应用题（MIT）
  AGIEval gaokao-math  中国高考数学选择题（MIT）
  BIG-Bench-Hard       逻辑推理（MIT）
  CRUXEval             Python 代码输出预测（MIT）
  IFEval               指令跟随，规则可程序化校验（Apache-2.0）
  legacy_basic.json    原有 48 题基础题库（保留为 basic 层）

只使用标准库；原始数据已在 sources/ 下，无需联网。
"""
import argparse
import csv
import io
import json
import random
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

ROOT = common.DATA_DIR
SOURCES = ROOT / "sources"
OUT_PATH = common.QUESTIONS_PATH

SEED = 20261223
FULL_PER_CAT = 80      # full 层每个维度 80 题（共 480 题）
QUICK_N = 10           # quick 层每个维度 10 题（共 60 题）
CORE_N = 30            # core 层每个维度 30 题（共 180 题）
LETTERS = "ABCDEFGHIJ"

CATEGORIES = [
    {"key": "math", "name": "数学"},
    {"key": "knowledge", "name": "学科知识"},
    {"key": "chinese", "name": "中文"},
    {"key": "logic", "name": "逻辑"},
    {"key": "code", "name": "代码"},
    {"key": "instruction", "name": "指令"},
]

SYSTEM_PROMPT = ("你是一个答题助手。请严格按题目要求只输出最终答案，不要解释，"
                 "不要输出推理过程，不要使用 Markdown 代码块。")

SOURCE_META = [
    {"key": "cmmlu", "name": "CMMLU", "home": "https://github.com/haonan-li/CMMLU",
     "license": "CC BY-NC-SA 4.0", "note": "中文多学科选择题，67 科目，test 集"},
    {"key": "ceval", "name": "C-Eval", "home": "https://github.com/hkust-nlp/ceval",
     "license": "CC BY-NC-SA 4.0", "note": "中文多学科选择题，52 科目，val 集（含答案）"},
    {"key": "mmlupro", "name": "MMLU-Pro", "home": "https://github.com/TIGER-AI-Lab/MMLU-Pro",
     "license": "MIT", "note": "英文学科选择题，14 领域，test 集"},
    {"key": "gsm8k", "name": "GSM8K", "home": "https://github.com/openai/grade-school-math",
     "license": "MIT", "note": "英文小学数学应用题，test 集"},
    {"key": "agieval", "name": "AGIEval (gaokao-mathqa)", "home": "https://github.com/ruixiangcui/AGIEval",
     "license": "MIT", "note": "中国高考数学选择题"},
    {"key": "bbh", "name": "BIG-Bench Hard", "home": "https://github.com/suzgunmirac/BIG-Bench-Hard",
     "license": "MIT", "note": "逻辑推理任务（选取 16 个子任务）"},
    {"key": "cruxeval", "name": "CRUXEval", "home": "https://github.com/facebookresearch/cruxeval",
     "license": "MIT", "note": "Python 代码输出预测（CRUXEval-O）"},
    {"key": "ifeval", "name": "IFEval", "home": "https://github.com/google-research/google-research/tree/master/instruction_following_eval",
     "license": "Apache-2.0", "note": "指令跟随，仅选取可程序化校验的约束子集"},
    {"key": "legacy", "name": "原有 48 题基础题库", "home": "", "license": "本地自编",
     "note": "保留为 basic 层，作为冒烟检查 / 历史对照"},
]

BAD_TEXT_RE = re.compile(r"如图|下图|上图|见图|图示|示意图|图所示|图中所示|如下图|如上图")
_WS_RE = re.compile(r"\s+")

# CMMLU 科目归类
CMMLU_CHINESE = {"ancient_chinese", "modern_chinese", "chinese_literature", "elementary_chinese"}
CMMLU_MATH = {"high_school_mathematics", "college_mathematics", "elementary_mathematics"}
CMMLU_LOGIC = {"logical"}
# C-Eval 科目归类
CEVAL_CHINESE = {"chinese_language_and_literature", "high_school_chinese"}
CEVAL_LOGIC = {"logic"}

# BBH 选取的子任务：任务名 -> (grading, 附加提示；choice 类为 None)
BBH_TASKS = {
    "boolean_expressions": ("exact", "请只输出 True 或 False。"),
    "multistep_arithmetic_two": ("numeric", "请只输出数字。"),
    "object_counting": ("numeric", "请只输出数字。"),
    "web_of_lies": ("exact", "请只输出 Yes 或 No。"),
    "navigate": ("exact", "请只输出 Yes 或 No。"),
    "dyck_languages": ("exact", "请只输出补全后的括号序列。"),
    "word_sorting": ("exact", "请只输出按字母顺序排列的单词，用空格分隔。"),
    "date_understanding": ("choice", None),
    "logical_deduction_three_objects": ("choice", None),
    "logical_deduction_five_objects": ("choice", None),
    "logical_deduction_seven_objects": ("choice", None),
    "tracking_shuffled_objects_three_objects": ("choice", None),
    "tracking_shuffled_objects_five_objects": ("choice", None),
    "tracking_shuffled_objects_seven_objects": ("choice", None),
    "temporal_sequences": ("choice", None),
    "reasoning_about_colored_objects": ("choice", None),
}

# IFEval 可自动校验的指令集合
IFE_SUPPORTED = {
    "punctuation:no_comma",
    "length_constraints:number_words",
    "keywords:existence",
    "keywords:forbidden_words",
    "keywords:frequency",
    "change_case:english_capital",
    "change_case:english_lowercase",
    "detectable_format:number_highlighted_sections",
    "detectable_format:number_bullet_lists",
    "detectable_format:title",
    "detectable_format:json_format",
    "startend:quotation",
    "startend:end_checker",
    "detectable_content:number_placeholders",
    "detectable_content:postscript",
}


def _s(v):
    return _WS_RE.sub(" ", str(v or "")).strip()


def _ok_text(*parts):
    txt = " ".join(parts)
    if len(txt.strip()) < 4:
        return False
    return not BAD_TEXT_RE.search(txt)


def _shuffle(items, salt):
    items = list(items)
    random.Random("%s:%s" % (SEED, salt)).shuffle(items)
    return items


def _select(groups, n, salt):
    """按分组轮询抽样，保证各科目/子任务覆盖均衡。groups: dict[key] -> list"""
    queues = []
    for key in sorted(groups):
        g = _shuffle(groups[key], "%s:%s" % (salt, key))
        if g:
            queues.append(g)
    if not queues:
        return []
    picked, ptr = [], [0] * len(queues)
    while len(picked) < n:
        progressed = False
        for gi, g in enumerate(queues):
            if len(picked) >= n:
                break
            if ptr[gi] < len(g):
                picked.append(g[ptr[gi]])
                ptr[gi] += 1
                progressed = True
        if not progressed:
            break
    return picked


def _interleave(groups):
    out, ptr = [], [0] * len(groups)
    while True:
        progressed = False
        for gi, g in enumerate(groups):
            if ptr[gi] < len(g):
                out.append(g[ptr[gi]])
                ptr[gi] += 1
                progressed = True
        if not progressed:
            return out


# --------------------------------------------------------------------------
# 原始题库读取：统一返回候选 dict
#   choice 类: {"kind":"choice","qid","source","subject","question","options","answer"}
#   choice_text: {"kind":"choice_text","qid",..., "question"(含选项), "answer", "suffix"}
#   其他: {"kind":"numeric|exact|literal|ifeval", "qid", ..., "prompt", "answer", ...}
# --------------------------------------------------------------------------

def load_cmmlu():
    out = defaultdict(list)
    z = zipfile.ZipFile(SOURCES / "cmmlu.zip")
    for name in z.namelist():
        if "/data/test/" not in name or not name.endswith(".csv"):
            continue
        subj = Path(name).stem
        text = z.read(name).decode("utf-8")
        for i, r in enumerate(csv.DictReader(io.StringIO(text))):
            q = _s(r.get("Question"))
            opts = [_s(r.get(k)) for k in ("A", "B", "C", "D")]
            ans = (r.get("Answer") or "").strip().upper()
            if not q or ans not in list("ABCD") or any(not o for o in opts):
                continue
            if not _ok_text(q, *opts):
                continue
            if subj in CMMLU_CHINESE:
                cat = "chinese"
            elif subj in CMMLU_MATH:
                cat = "math"
            elif subj in CMMLU_LOGIC:
                cat = "logic"
            else:
                cat = "knowledge"
            out[cat].append({"kind": "choice", "qid": "cmmlu-%s-%d" % (subj, i),
                             "source": "cmmlu", "subject": subj,
                             "question": q, "options": opts, "answer": ans})
    return out


def load_ceval():
    out = defaultdict(list)
    z = zipfile.ZipFile(SOURCES / "ceval-exam.zip")
    for name in z.namelist():
        if not name.startswith("val/") or not name.endswith(".csv"):
            continue
        subj = Path(name).name.replace("_val.csv", "")
        text = z.read(name).decode("utf-8")
        for r in csv.DictReader(io.StringIO(text)):
            q = _s(r.get("question"))
            opts = [_s(r.get(k)) for k in ("A", "B", "C", "D")]
            ans = (r.get("answer") or "").strip().upper()
            if not q or ans not in list("ABCD") or any(not o for o in opts):
                continue
            if not _ok_text(q, *opts):
                continue
            if subj in CEVAL_CHINESE:
                cat = "chinese"
            elif subj in CEVAL_LOGIC:
                cat = "logic"
            else:
                cat = "knowledge"
            out[cat].append({"kind": "choice", "qid": "ceval-%s-%s" % (subj, r.get("id", "0")),
                             "source": "ceval", "subject": subj,
                             "question": q, "options": opts, "answer": ans})
    return out


def load_mmlu_pro():
    out = []
    p = SOURCES / "mmlu_pro_test.jsonl"
    for line in p.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        r = json.loads(line)
        q = _s(r.get("question"))
        opts = [_s(o) for o in (r.get("options") or [])]
        ans = str(r.get("answer") or "").strip().upper()
        if not q or ans not in LETTERS[:len(opts)] or any(not o for o in opts):
            continue
        if not _ok_text(q, *opts):
            continue
        out.append({"kind": "choice", "qid": "mmlupro-%s" % r.get("question_id"),
                    "source": "mmlupro", "subject": r.get("category") or "other",
                    "question": q, "options": opts, "answer": ans})
    return out


def load_gsm8k():
    out = []
    p = SOURCES / "gsm8k_test.jsonl"
    for i, line in enumerate(p.read_text(encoding="utf-8").split("\n")):
        if not line.strip():
            continue
        r = json.loads(line)
        q = _s(r.get("question"))
        raw_ans = str(r.get("answer") or "")
        final = raw_ans.split("####")[-1].strip().replace(",", "")
        try:
            val = float(final)
        except Exception:
            continue
        if val != int(val):
            continue  # 只保留整数答案，避免浮点格式歧义
        if not q or not _ok_text(q):
            continue
        out.append({"kind": "numeric", "qid": "gsm8k-%d" % i, "source": "gsm8k",
                    "subject": "word-problem",
                    "prompt": q + "\n只输出最终数字，不要输出单位、解释或过程。",
                    "answer": str(int(val))})
    return out


def load_agieval():
    out = []
    p = SOURCES / "agieval" / "gaokao-mathqa.jsonl"
    for i, line in enumerate(p.read_text(encoding="utf-8").split("\n")):
        if not line.strip():
            continue
        r = json.loads(line)
        q = _s(r.get("question"))
        opts = [_s(re.sub(r"^\([A-Da-d]\)\s*", "", o)) for o in (r.get("options") or [])]
        ans = str(r.get("label") or "").strip().upper()
        if not q or len(opts) != 4 or ans not in list("ABCD") or any(not o for o in opts):
            continue
        if not _ok_text(q, *opts):
            continue
        out.append({"kind": "choice", "qid": "agieval-math-%d" % i, "source": "agieval",
                    "subject": "gaokao-math", "question": q, "options": opts, "answer": ans})
    return out


def load_bbh():
    out = []
    for task, (grading, suffix) in BBH_TASKS.items():
        p = SOURCES / "bbh" / (task + ".json")
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        for i, ex in enumerate(data.get("examples") or []):
            inp = _s(ex.get("input"))
            tgt = str(ex.get("target") or "").strip()
            if not inp or not tgt:
                continue
            if grading == "choice":
                m = re.search(r"\(([A-J])\)", tgt)
                letter = m.group(1) if m else tgt.strip().upper()
                if letter not in LETTERS:
                    continue
                out.append({"kind": "choice_text", "qid": "bbh-%s-%d" % (task, i),
                            "source": "bbh", "subject": task,
                            "prompt": inp + "\n请只输出选项字母（如 A），不要解释。",
                            "answer": letter})
            else:
                ans = tgt
                if grading == "numeric":
                    try:
                        float(ans.replace(",", ""))
                    except Exception:
                        continue
                out.append({"kind": grading, "qid": "bbh-%s-%d" % (task, i),
                            "source": "bbh", "subject": task,
                            "prompt": inp + "\n" + suffix, "answer": ans})
    return out


def load_cruxeval():
    out = []
    p = SOURCES / "cruxeval.jsonl"
    for line in p.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        r = json.loads(line)
        code = str(r.get("code") or "").strip()
        inp = str(r.get("input") or "")
        ans = str(r.get("output") or "")
        if not code or not inp or not ans:
            continue
        if len(code) > 1200 or len(ans) > 200:
            continue
        if re.search(r"\binput\s*\(|\bopen\s*\(|\bexec\s*\(|\beval\s*\(|\brandom\b|\btime\b|\buuid\b", code):
            continue
        prompt = ("阅读下面的 Python 代码：\n\n" + code + "\n\n"
                  "当调用 f(" + inp + ") 时，返回值是什么？\n"
                  "只输出返回值本身（Python 字面量形式），不要解释，不要代码块。")
        out.append({"kind": "literal", "qid": "cruxeval-%s" % r.get("id", len(out)),
                    "source": "cruxeval", "subject": "output-prediction",
                    "prompt": prompt, "answer": ans})
    return out


def load_ifeval():
    out = []
    p = SOURCES / "ifeval_input_data.jsonl"
    for line in p.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        r = json.loads(line)
        ids = r.get("instruction_id_list") or []
        kws = r.get("kwargs") or []
        if not ids or len(ids) != len(kws):
            continue
        if any(i not in IFE_SUPPORTED for i in ids):
            continue
        skip = False
        for i, kw in zip(ids, kws):
            if i == "length_constraints:number_words":
                if kw.get("relation") == "at least" and (kw.get("num_words") or 0) > 200:
                    skip = True  # 过长的写作题会拖慢测速，且 512 token 内容易截断
        if skip:
            continue
        rules = [{"id": i, "kwargs": kw or {}} for i, kw in zip(ids, kws)]
        out.append({"kind": "ifeval", "qid": "ifeval-%s" % r.get("key"),
                    "source": "ifeval", "subject": sorted(ids)[0],
                    "prompt": r.get("prompt") or "",
                    "answer": {"rules": rules},
                    "system_prompt": "请严格遵循用户指令完成任务，不要输出与任务无关的说明。"})
    return out


def load_legacy():
    p = SOURCES / "legacy_basic.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for q in data.get("questions", []):
        out.append({"kind": "legacy", "qid": q["id"], "source": "legacy",
                    "subject": q.get("category", ""), "category": q.get("category"),
                    "prompt": q["prompt"], "answer": q.get("answer"),
                    "grading": q.get("grading", "contains")})
    return out


# --------------------------------------------------------------------------
# 生成最终题目
# --------------------------------------------------------------------------

def build_choice(raw, cat, seed, balance):
    q = raw["question"]
    opts = list(raw["options"])
    ans = raw["answer"].upper()
    if ans not in LETTERS[:len(opts)]:
        return None
    if len(set(o.lower() for o in opts)) < len(opts):
        return None
    n = min(len(opts), len(LETTERS))
    opts = opts[:n]
    idx = LETTERS.index(ans)
    if idx >= n:
        return None
    order = list(range(n))
    random.Random("%s:%s" % (seed, raw["qid"])).shuffle(order)
    shuffled = [opts[i] for i in order]
    ans_idx = order.index(idx)
    # 均衡答案字母分布：若当前字母已偏多，则与作答字母最少的选项交换
    counts = balance[cat]
    cur = LETTERS[ans_idx]
    best = min(range(n), key=lambda j: (counts.get(LETTERS[j], 0), j))
    if counts.get(LETTERS[best], 0) < counts.get(cur, 0):
        shuffled[ans_idx], shuffled[best] = shuffled[best], shuffled[ans_idx]
        ans_idx = best
    counts[LETTERS[ans_idx]] = counts.get(LETTERS[ans_idx], 0) + 1
    prompt = q + "\n\n" + "\n".join("%s. %s" % (LETTERS[i], shuffled[i]) for i in range(n))
    prompt += "\n\n只输出正确选项的字母。"
    return {"id": raw["qid"], "category": cat, "source": raw["source"],
            "subject": raw.get("subject", ""), "prompt": prompt,
            "answer": LETTERS[ans_idx], "grading": "choice"}


def to_question(raw, cat, tier, seed, balance):
    if raw["kind"] == "choice":
        q = build_choice(raw, cat, seed, balance)
        if not q:
            return None
    elif raw["kind"] == "choice_text":
        q = {"id": raw["qid"], "category": cat, "source": raw["source"],
             "subject": raw.get("subject", ""), "prompt": raw["prompt"],
             "answer": raw["answer"], "grading": "choice"}
    elif raw["kind"] == "ifeval":
        q = {"id": raw["qid"], "category": cat, "source": raw["source"],
             "subject": raw.get("subject", ""), "prompt": raw["prompt"],
             "answer": raw["answer"], "grading": "ifeval",
             "system_prompt": raw.get("system_prompt")}
    elif raw["kind"] == "legacy":
        q = {"id": raw["qid"], "category": raw.get("category", cat),
             "source": "legacy", "subject": raw.get("subject", ""),
             "prompt": raw["prompt"], "answer": raw["answer"],
             "grading": raw.get("grading", "contains")}
    else:
        q = {"id": raw["qid"], "category": cat, "source": raw["source"],
             "subject": raw.get("subject", ""), "prompt": raw["prompt"],
             "answer": raw["answer"], "grading": raw["kind"]}
    q["tier"] = tier
    return q


def build():
    if not SOURCES.exists():
        print("[build] 缺少 sources 目录:", SOURCES, file=sys.stderr)
        sys.exit(1)

    cem = load_ceval()
    cmm = load_cmmlu()
    mmlu = load_mmlu_pro()
    gsm = load_gsm8k()
    agi = load_agieval()
    bbh = load_bbh()
    crux = load_cruxeval()
    ife = load_ifeval()

    def grp(items, key="subject"):
        g = defaultdict(list)
        for it in items:
            g[it.get(key, "other")].append(it)
        return g

    selected = {}

    # 数学 80 = GSM8K 44 + AGIEval 高考数学 24 + CMMLU 数学 12
    selected["math"] = [
        _select(grp(gsm), 44, "math-gsm"),
        _select(grp(agi), 24, "math-agi"),
        _select(grp(cmm.get("math", [])), 12, "math-cmmlu"),
    ]
    # 学科知识 80 = C-Eval 24 + CMMLU 32 + MMLU-Pro 24
    selected["knowledge"] = [
        _select(grp(cem.get("knowledge", [])), 24, "know-ceval"),
        _select(grp(cmm.get("knowledge", [])), 32, "know-cmmlu"),
        _select(grp(mmlu), 24, "know-mmlupro"),
    ]
    # 中文 80 = C-Eval 中文 32 + CMMLU 中文 48
    selected["chinese"] = [
        _select(grp(cem.get("chinese", [])), 32, "zh-ceval"),
        _select(grp(cmm.get("chinese", [])), 48, "zh-cmmlu"),
    ]
    # 逻辑 80 = C-Eval 逻辑 16 + CMMLU 逻辑 16 + BBH 48
    selected["logic"] = [
        _select(grp(cem.get("logic", [])), 16, "logic-ceval"),
        _select(grp(cmm.get("logic", [])), 16, "logic-cmmlu"),
        _select(grp(bbh), 48, "logic-bbh"),
    ]
    # 代码 80 = CRUXEval 80
    selected["code"] = [_select(grp(crux), 80, "code-crux")]
    # 指令 80 = IFEval 80
    selected["instruction"] = [_select(grp(ife, "subject"), 80, "inst-ifeval")]

    balance = defaultdict(Counter)
    questions = []
    for cat in [c["key"] for c in CATEGORIES]:
        groups = [g for g in selected[cat] if g]
        ordered = _interleave(groups)
        if len(ordered) < FULL_PER_CAT:
            print("[build] 警告: 维度 %s 仅抽到 %d 题（目标 %d）" % (cat, len(ordered), FULL_PER_CAT),
                  file=sys.stderr)
        for i, raw in enumerate(ordered[:FULL_PER_CAT]):
            tier = "quick" if i < QUICK_N else ("core" if i < CORE_N else "full")
            q = to_question(raw, cat, tier, SEED, balance)
            if q:
                questions.append(q)

    # 基础层（旧 48 题）
    legacy = []
    for raw in load_legacy():
        q = to_question(raw, raw.get("category", "knowledge"), "basic", SEED, balance)
        if q:
            legacy.append(q)

    ids = [q["id"] for q in questions + legacy]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        raise SystemExit("重复 id: %s" % dup[:10])

    bank = {
        "version": 2,
        "name": "本地模型综合能力题库（融合版 v2）",
        "description": "面向本地模型/硬件评测：6 维度 × 分级抽样，来自公开评测集 + 原 48 题基础层",
        "system_prompt": SYSTEM_PROMPT,
        "seed": SEED,
        "tiers": {
            "basic": "原有 48 题基础题库（冒烟检查 / 历史对照）",
            "quick": "每维度 10 题，共 60 题（快速冒烟）",
            "core": "每维度 30 题，共 180 题（默认，常规对比）",
            "full": "每维度 80 题，共 480 题（高精度最终对比）",
        },
        "categories": CATEGORIES,
        "sources": SOURCE_META,
        "questions": questions + legacy,
    }
    return bank


def summarize(bank):
    qs = bank["questions"]

    def cumulative(sub):
        q = sum(1 for x in sub if x.get("tier") == "quick")
        c = sum(1 for x in sub if x.get("tier") in ("quick", "core"))
        f = sum(1 for x in sub if x.get("tier") in ("quick", "core", "full"))
        b = sum(1 for x in sub if x.get("tier") == "basic")
        return b, q, c, f

    all_b, all_q, all_c, all_f = cumulative(qs)
    print("总题量: %d | 各档实际题量: basic=%d quick=%d core=%d full=%d" % (
        len(qs), all_b, all_q, all_c, all_f))
    for cat in bank["categories"]:
        k = cat["key"]
        sub = [q for q in qs if q.get("category") == k]
        b, q, c, f = cumulative(sub)
        c_src = Counter(x["source"] for x in sub if x.get("tier") != "basic")
        print("  %-11s basic=%2d quick=%2d core=%3d full=%3d | %s" % (
            cat["name"], b, q, c, f,
            " ".join("%s=%d" % (s, c_src[s]) for s in sorted(c_src))))
    # 答案字母分布检查
    for cat in bank["categories"]:
        k = cat["key"]
        ans = Counter(q["answer"] for q in qs if q.get("category") == k and q.get("grading") == "choice")
        if ans:
            print("  %-11s 选择题答案分布: %s" % (cat["name"], dict(sorted(ans.items()))))


def check():
    if not OUT_PATH.exists():
        print("[check] questions.json 不存在", file=sys.stderr)
        sys.exit(1)
    bank = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    qs = bank.get("questions") or []
    assert qs, "空题库"
    ids = [q["id"] for q in qs]
    assert len(ids) == len(set(ids)), "存在重复 id"
    cats = {c["key"] for c in bank.get("categories", [])}
    for q in qs:
        assert q.get("category") in cats, "未知维度: %s" % q.get("id")
        assert q.get("grading") == "ifeval" or q.get("answer") not in (None, ""), "缺答案: %s" % q.get("id")
    summarize(bank)
    print("[check] OK")


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="抽样式构建融合题库 questions.json")
    ap.add_argument("--check", action="store_true", help="只校验现有 questions.json")
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()
    if args.check:
        check()
        return
    bank = build()
    out = Path(args.out)
    out.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[build] 已写入:", out)
    summarize(bank)


if __name__ == "__main__":
    main()
