# -*- coding: utf-8 -*-
"""IFEval 指令约束校验（标准库实现）。

只覆盖 build_bank.py 选入题库的可程序化校验子集，逻辑对齐 Google IFEval 官方
instructions.py（Apache-2.0），对官方依赖 langdetect/nltk 的部分做了等价简化：
  - 词数统计：官方用 nltk RegexpTokenizer(r"\\w+")，这里用 re.findall(r"\\w+", text)
  - 英文大小写：官方用 isupper()/islower() + langdetect 判英文，这里用是否含大小写字母判断
"""
import json
import re


def _kw(kwargs, key, default=None):
    return (kwargs or {}).get(key, default)


def _check_one(rule, value):
    rid = (rule or {}).get("id", "")
    kw = (rule or {}).get("kwargs") or {}

    if rid == "punctuation:no_comma":
        return not re.search(r",", value)

    if rid == "length_constraints:number_words":
        n = len(re.findall(r"\w+", value))
        target = _kw(kw, "num_words", 0)
        rel = _kw(kw, "relation", "at least")
        return n < target if rel == "less than" else n >= target

    if rid == "keywords:existence":
        for word in (_kw(kw, "keywords") or []):
            try:
                hit = re.search(word, value, re.IGNORECASE)
            except re.error:
                hit = word.lower() in value.lower()
            if not hit:
                return False
        return True

    if rid == "keywords:forbidden_words":
        for word in (_kw(kw, "forbidden_words") or []):
            try:
                hit = re.search(r"\b" + word + r"\b", value, re.IGNORECASE)
            except re.error:
                hit = word.lower() in value.lower()
            if hit:
                return False
        return True

    if rid == "keywords:frequency":
        word = _kw(kw, "keyword", "")
        target = _kw(kw, "frequency", 0)
        rel = _kw(kw, "relation", "at least")
        try:
            cnt = len(re.findall(word, value, re.IGNORECASE))
        except re.error:
            cnt = value.lower().count(word.lower())
        return cnt < target if rel == "less than" else cnt >= target

    if rid == "change_case:english_capital":
        return (not re.search(r"[a-z]", value)) and bool(re.search(r"[A-Za-z]", value))

    if rid == "change_case:english_lowercase":
        return (not re.search(r"[A-Z]", value)) and bool(re.search(r"[A-Za-z]", value))

    if rid == "detectable_format:number_highlighted_sections":
        num = 0
        for h in re.findall(r"\*[^\n\*]*\*", value):
            if h.strip("*").strip():
                num += 1
        for h in re.findall(r"\*\*[^\n\*]*\*\*", value):
            if h.removeprefix("**").removesuffix("**").strip():
                num += 1
        return num >= _kw(kw, "num_highlights", 0)

    if rid == "detectable_format:number_bullet_lists":
        b1 = re.findall(r"^\s*\*[^\*].*$", value, flags=re.MULTILINE)
        b2 = re.findall(r"^\s*-.*$", value, flags=re.MULTILINE)
        return len(b1) + len(b2) == _kw(kw, "num_bullets", 0)

    if rid == "detectable_format:title":
        for t in re.findall(r"<<[^\n]+>>", value):
            if t.lstrip("<").rstrip(">").strip():
                return True
        return False

    if rid == "detectable_format:json_format":
        v = value.strip()
        for pre in ("```json", "```Json", "```JSON", "```"):
            if v.startswith(pre):
                v = v[len(pre):]
                break
        if v.endswith("```"):
            v = v[:-3]
        try:
            json.loads(v.strip())
        except Exception:
            return False
        return True

    if rid == "startend:quotation":
        v = value.strip()
        return len(v) > 1 and v[0] == '"' and v[-1] == '"'

    if rid == "startend:end_checker":
        phrase = str(_kw(kw, "end_phrase", "")).strip().lower()
        return value.strip().strip('"').lower().endswith(phrase)

    if rid == "detectable_content:number_placeholders":
        return len(re.findall(r"\[.*?\]", value)) >= _kw(kw, "num_placeholders", 0)

    if rid == "detectable_content:postscript":
        marker = str(_kw(kw, "postscript_marker", "")).strip()
        v = value.lower()
        if marker == "P.P.S":
            pat = r"\s*p\.\s?p\.\s?s.*$"
        elif marker == "P.S.":
            pat = r"\s*p\.\s?s\..*$"
        else:
            pat = r"\s*" + re.escape(marker.lower()) + r".*$"
        return bool(re.findall(pat, v, flags=re.MULTILINE))

    if rid == "detectable_format:constrained_response":
        v = value.strip().lower()
        return any(x in v for x in ("my answer is yes.", "my answer is no.", "my answer is maybe."))

    return False  # 未知规则按未通过处理（构建脚本已过滤）


def check(rules, response):
    """rules: [{"id":..., "kwargs":{...}}, ...]；全部通过才算通过。
    返回 (ok: bool, detail: str)
    """
    if not rules:
        return False, "no-rules"
    failed = []
    for rule in rules:
        try:
            ok = bool(_check_one(rule, response or ""))
        except Exception:
            ok = False
        if not ok:
            failed.append(rule.get("id", "?"))
    if failed:
        return False, "fail:" + ",".join(failed)
    return True, "pass:%d" % len(rules)
