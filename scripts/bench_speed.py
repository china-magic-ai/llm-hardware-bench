# -*- coding: utf-8 -*-
"""测速：对 OpenAI 兼容端点（llama-server / ollama / vLLM 等）做流式生成测速。
输出：tok/s（decode 生成速度）、TTFT、prompt 处理速度，多次取中位数。仅依赖标准库。
"""
import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

SPEED_PROMPT = ("请用不少于 400 字的中文，介绍长江的地理特征、流经省份以及流域经济与历史文化。"
                "直接写正文，不要列提纲。")


def measure_once(base_url, model, messages, max_tokens, temperature=0.0, timeout=600):
    url = common.norm_base_url(base_url) + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": 1.0,
        "seed": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json", "Accept": "text/event-stream"})
    t0 = time.perf_counter()
    t_first = None
    n_chunks = 0
    usage, timings = {}, {}
    sample = []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            raw = resp.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if body == "[DONE]":
                break
            try:
                j = json.loads(body)
            except Exception:
                continue
            if isinstance(j.get("timings"), dict) and j["timings"]:
                timings = j["timings"]
            if isinstance(j.get("usage"), dict) and j["usage"]:
                usage = j["usage"]
            ch = j.get("choices") or []
            if ch:
                delta = ch[0].get("delta") or {}
                # 思考型模型（Qwen3/Qwen4 等）流式先出 reasoning_content，再出 content；两者都算首 token
                c = delta.get("content") or delta.get("reasoning_content") or ""
                if c:
                    if t_first is None:
                        t_first = time.perf_counter()
                    n_chunks += 1
                    if len(sample) < 6:
                        sample.append(c)
    t_end = time.perf_counter()
    total_s = t_end - t0
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    comp_tokens = int(usage.get("completion_tokens") or 0) or n_chunks
    ttft_s = (t_first - t0) if t_first is not None else None

    tok_s = None
    source = ""
    if t_first is not None and comp_tokens > 1 and t_end > t_first:
        tok_s = (comp_tokens - 1) / (t_end - t_first)
        source = "timer"
    elif timings.get("predicted_per_second"):
        tok_s = float(timings["predicted_per_second"])
        source = "timings"

    pp_tok_s = None
    if ttft_s and prompt_tokens and ttft_s > 0:
        pp_tok_s = prompt_tokens / ttft_s
    elif timings.get("prompt_per_second"):
        pp_tok_s = float(timings["prompt_per_second"])

    return {
        "tok_s": round(tok_s, 2) if tok_s else 0.0,
        "ttft_ms": round(ttft_s * 1000, 1) if ttft_s is not None else 0.0,
        "pp_tok_s": round(pp_tok_s, 1) if pp_tok_s else 0.0,
        "total_s": round(total_s, 2),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": comp_tokens,
        "source": source,
        "sample": "".join(sample).replace("\n", " ")[:120],
    }


def run_speed(base_url, model=None, max_tokens=256, runs=3, warmup=1, temperature=0.0, timeout=600):
    base_url = common.norm_base_url(base_url)
    models = []
    try:
        models = common.list_models(base_url)
    except Exception as e:
        raise RuntimeError(
            "无法连接 %s（%s）。请先启动本地模型服务（如双击 start_llm.bat），再重新运行。" % (base_url, e))
    model = model or (models[0] if models else "local")
    props = common.get_props(base_url)
    model_path = props.get("model_path") or ""
    quant = common.guess_quant(model_path) or common.guess_quant(model)
    runtime = str(props.get("build_info") or props.get("build_number") or "")
    gen = props.get("default_generation_settings") or {}
    ctx = gen.get("n_ctx") or props.get("n_ctx") or ""
    if not ctx:
        # 非 llama.cpp 端点（如 Strata / vLLM）没有 /props，从 /v1/models 的 max_model_len 取上下文
        try:
            j = common.http_json(base_url + "/models", timeout=8)
            for m in (j.get("data") or []):
                if isinstance(m, dict):
                    ctx = m.get("max_model_len") or m.get("context_length") or (m.get("meta") or {}).get("n_ctx") or ""
                    if ctx:
                        break
        except Exception:
            pass

    messages = [
        {"role": "system", "content": "你是一个乐于助人的助手。按要求直接输出正文，不要输出多余说明。"},
        {"role": "user", "content": SPEED_PROMPT},
    ]

    for i in range(max(warmup, 0)):
        print("[speed] 预热 %d/%d ..." % (i + 1, warmup), flush=True)
        measure_once(base_url, model, messages, max_tokens, temperature, timeout)

    results = []
    for i in range(runs):
        r = measure_once(base_url, model, messages, max_tokens, temperature, timeout)
        results.append(r)
        print("[speed] 第 %d/%d 次: %.2f tok/s | TTFT %.0f ms | %d tokens | 用时 %.1fs" % (
            i + 1, runs, r["tok_s"], r["ttft_ms"], r["completion_tokens"], r["total_s"]), flush=True)

    valid = [r for r in results if r["tok_s"] > 0]
    out = {
        "base_url": base_url,
        "model": model,
        "model_path": model_path,
        "quant": quant,
        "runtime": runtime,
        "ctx": ctx,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "runs": results,
        "tok_s_median": round(statistics.median([r["tok_s"] for r in valid]), 2) if valid else 0.0,
        "tok_s_min": round(min(r["tok_s"] for r in valid), 2) if valid else 0.0,
        "tok_s_max": round(max(r["tok_s"] for r in valid), 2) if valid else 0.0,
        "ttft_ms_median": round(statistics.median([r["ttft_ms"] for r in results]), 1) if results else 0.0,
        "pp_tok_s_median": round(statistics.median([r["pp_tok_s"] for r in valid]), 1) if valid else 0.0,
        "prompt_tokens": results[0]["prompt_tokens"] if results else 0,
        "completion_tokens": results[0]["completion_tokens"] if results else 0,
        "measured_at": common.now_str(),
    }
    return out


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="测速：tok/s / TTFT / prompt 处理速度")
    ap.add_argument("--base-url", default=common.DEFAULT_BASE_URL)
    ap.add_argument("--model", default="")
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--out", default="", help="写入 JSON 文件路径")
    args = ap.parse_args()
    try:
        res = run_speed(args.base_url, args.model or None, args.max_tokens,
                        args.runs, args.warmup, args.temperature, args.timeout)
    except Exception as e:
        print("[speed] 失败:", e, file=sys.stderr)
        sys.exit(1)
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(txt, encoding="utf-8")
        print("[speed] 已写入:", args.out)
    else:
        print(txt)


if __name__ == "__main__":
    main()
