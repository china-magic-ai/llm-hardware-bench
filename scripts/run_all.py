# -*- coding: utf-8 -*-
"""一键全流程：采集硬件 → 测速 → 题库准确率 → 归档 → 生成报告。

用法（拆装硬件后跑一次即可）：
  python run_all.py --label "换 32G 内存后"
  python run_all.py --label "RTX 5060 Ti 基线"
  python run_all.py --hw-only        # 只看硬件，不连模型
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import hw
import bench_speed
import bench_acc
import record
import report


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="本机硬件评测一键流程（硬件 → 速度 → 准确率 → 归档 → 报告）")
    ap.add_argument("--label", default="", help="这次测试的备注标签，如 '换32G内存后'")
    ap.add_argument("--base-url", default=common.DEFAULT_BASE_URL, help="模型服务地址，默认 http://127.0.0.1:8080/v1")
    ap.add_argument("--model", default="", help="模型名，默认取 /v1/models 的第一个")
    ap.add_argument("--max-tokens", type=int, default=256, help="测速时生成 token 数")
    ap.add_argument("--runs", type=int, default=3, help="测速重复次数（取中位数）")
    ap.add_argument("--warmup", type=int, default=1, help="测速预热次数")
    ap.add_argument("--acc-max-tokens", type=int, default=2048, help="每道题最大生成 token 数")
    ap.add_argument("--tier", default="core", help="题库层级：basic(48题)/quick(60)/core(180，默认)/full(480)/all")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 道题（调试用）")
    ap.add_argument("--categories", default="", help="只测指定维度，逗号分隔")
    ap.add_argument("--quant", default="", help="手动覆盖记录的量化/版本名（如 Strata-Balanced）")
    ap.add_argument("--runtime", default="", help="手动覆盖记录的推理引擎名（如 Strata 0.2.40）")
    ap.add_argument("--questions", default="", help="自定义题库 JSON 路径")
    ap.add_argument("--data-dir", default=str(common.DATA_DIR))
    ap.add_argument("--hw-only", action="store_true", help="只采集硬件信息并打印，不测试模型")
    ap.add_argument("--skip-acc", action="store_true", help="跳过题库准确率测试")
    ap.add_argument("--skip-speed", action="store_true", help="跳过速度测试")
    args = ap.parse_args()

    print("=" * 60)
    print("[1/5] 采集本机硬件信息 ...", flush=True)
    hw_info = hw.collect_all()
    g = hw_info.get("gpu") or {}
    ram = hw_info.get("ram") or {}
    print("  显卡: %s | 显存 %s GB | 驱动 %s" % (g.get("short_name") or g.get("name") or "未检测到",
                                           g.get("vram_gb"), g.get("driver") or "-"))
    print("  CPU : %s (%s 线程)" % ((hw_info.get("cpu") or {}).get("name"), (hw_info.get("cpu") or {}).get("logical_cores")))
    print("  内存: %s GB %s | %s" % (ram.get("ram_gb_rounded"), ram.get("ram_type") or "",
                                     " + ".join("%sG×%s" % (m.get("capacity_gb"), m.get("speed_mts") or "?") for m in ram.get("ram_modules") or []) or "-"))
    print("  主板: %s | BIOS %s" % ((hw_info.get("board") or {}).get("motherboard"), (hw_info.get("board") or {}).get("bios")))
    if args.hw_only:
        import json
        print(json.dumps(hw_info, ensure_ascii=False, indent=2))
        return

    speed_res, acc_res = {}, {}
    if not args.skip_speed:
        print("[2/5] 测速（流式生成 tok/s，%d 次取中位数）..." % args.runs, flush=True)
        try:
            speed_res = bench_speed.run_speed(args.base_url, args.model or None, args.max_tokens,
                                              args.runs, args.warmup)
            if args.quant:
                speed_res["quant"] = args.quant
            if args.runtime:
                speed_res["runtime"] = args.runtime
            print("  → tok/s 中位数 %.2f | TTFT %.0f ms | 量化 %s | 模型 %s" % (
                speed_res.get("tok_s_median", 0), speed_res.get("ttft_ms_median", 0),
                speed_res.get("quant", ""), common.guess_model_name(speed_res.get("model_path") or speed_res.get("model", ""))))
        except Exception as e:
            print("  [失败] %s" % e, file=sys.stderr)
            print("  提示：先手动双击 start_llm.bat 启动模型服务，再重新运行本脚本。", file=sys.stderr)
            sys.exit(2)
    else:
        print("[2/5] 跳过测速")

    qpath = Path(args.questions) if args.questions else common.QUESTIONS_PATH
    if not args.skip_acc and not qpath.exists():
        print("[3/5] 未找到题库 %s，跳过准确率（仅影响准确率，不影响测速与众包提交）" % qpath, flush=True)
        args.skip_acc = True

    if not args.skip_acc:
        print("[3/5] 题库准确率测试（tier=%s）..." % args.tier, flush=True)
        try:
            acc_res = bench_acc.run_accuracy(args.base_url, args.model or None, args.questions or None,
                                             args.acc_max_tokens, args.limit, args.categories,
                                             keep_items=True, tier=args.tier)
            print("  → 总分 %d/%d = %.1f%% | 用时 %.1fs" % (
                acc_res.get("correct", 0), acc_res.get("total", 0), acc_res.get("accuracy_pct", 0), acc_res.get("elapsed_s", 0)))
            for k, v in (acc_res.get("by_category") or {}).items():
                if v.get("total"):
                    print("       %-4s %d/%d = %.1f%%" % (v.get("name"), v["correct"], v["total"], v["accuracy"] * 100))
        except Exception as e:
            print("  [失败] %s" % e, file=sys.stderr)
            sys.exit(2)
    else:
        print("[3/5] 跳过准确率")

    print("[4/5] 归档记录 ...", flush=True)
    rec, row = record.build_record(hw_info, speed_res, acc_res, args.label, args.data_dir)
    full_path, csv_path = record.save_record(rec, row, args.data_dir)
    print("  → %s" % full_path)
    print("  → %s" % csv_path)

    print("[5/5] 生成报告 ...", flush=True)
    rp = report.build_report(args.data_dir)
    print("  → %s" % rp)
    print("=" * 60)
    print("完成。GPU=%s | 内存=%sGB | tok/s=%s | 准确率=%s%%" % (
        row["gpu"], row["ram_gb"], row["tok_s"], row["acc_overall"]))
    print("报告: %s" % rp)


if __name__ == "__main__":
    main()
