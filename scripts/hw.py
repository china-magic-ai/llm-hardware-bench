# -*- coding: utf-8 -*-
"""采集本机硬件信息：GPU（nvidia-smi）、CPU/主板/BIOS（注册表）、内存（Win32 API + CIM）。
仅依赖标准库；任何一项失败都不影响其余项，返回 null 即可。
"""
import argparse
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common


def _run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = p.stdout.decode("utf-8", errors="replace").strip()
        if not out:
            out = p.stdout.decode("gbk", errors="replace").strip()
        return out
    except Exception:
        return ""


def collect_gpu():
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    if not os.path.exists(exe) and not shutil.which("nvidia-smi"):
        return None
    fields_full = ("name,memory.total,memory.used,driver_version,power.limit,power.draw,"
                   "temperature.gpu,clocks.max.graphics,clocks.max.memory,"
                   "pcie.link.gen.max,pcie.link.width.max")
    out = _run([exe, "--query-gpu=" + fields_full, "--format=csv,noheader,nounits"])
    full = True
    if not out:
        out = _run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
        full = False
    if not out:
        return None
    vals = [x.strip() for x in out.splitlines()[0].split(",")]

    def _f(i):
        if i >= len(vals):
            return None
        try:
            return float(vals[i].replace("MiB", "").strip())
        except Exception:
            return None

    name = vals[0] if vals else ""
    short = re.sub(r"^NVIDIA\s+", "", name)
    short = re.sub(r"^GeForce\s+", "", short).strip() or name
    mem_mib = _f(1)
    g = {
        "name": name,
        "short_name": short,
        "vram_mib": mem_mib,
        "vram_gb": round(mem_mib / 1024.0, 1) if mem_mib else None,
        "driver": vals[3] if (full and len(vals) > 3) else (vals[2] if len(vals) > 2 else ""),
    }
    if full:
        g.update({
            "vram_used_mib": _f(2),
            "power_limit_w": _f(4),
            "power_draw_w": _f(5),
            "temp_c": _f(6),
            "clock_max_graphics_mhz": _f(7),
            "clock_max_memory_mhz": _f(8),
            "pcie_gen": vals[9] if len(vals) > 9 else "",
            "pcie_width": vals[10] if len(vals) > 10 else "",
        })
    return g


def _reg_value(subkey, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as k:
            v, _ = winreg.QueryValueEx(k, name)
            return str(v).strip()
    except Exception:
        return ""


def collect_cpu():
    name = _reg_value(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    return {
        "name": name or platform.processor() or "unknown",
        "logical_cores": os.cpu_count(),
    }


def collect_motherboard():
    bios = _reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BIOSVersion")
    board = _reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardProduct")
    vendor = _reg_value(r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardManufacturer")
    return {"motherboard": (vendor + " " + board).strip() or board, "bios": bios}


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def collect_ram():
    st = _MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    total_gb = round(st.ullTotalPhys / (1024 ** 3), 1) if ok else None
    res = {"ram_gb": total_gb, "ram_gb_rounded": int(round(total_gb)) if total_gb else None,
           "ram_type": "", "ram_modules": []}
    # 内存条明细（条数/频率/代际）走 PowerShell CIM，失败忽略
    ps = ("Get-CimInstance Win32_PhysicalMemory | "
          "Select-Object Capacity,Speed,ConfiguredClockSpeed,PartNumber,SMBIOSMemoryType | "
          "ConvertTo-Json -Compress")
    out = _run(["powershell", "-NoProfile", "-Command", ps], timeout=15)
    if out:
        try:
            mods = json.loads(out)
            if isinstance(mods, dict):
                mods = [mods]
            smbios_map = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5"}
            parsed, types = [], []
            for m in mods:
                cap = m.get("Capacity") or 0
                t = smbios_map.get(m.get("SMBIOSMemoryType"))
                if t:
                    types.append(t)
                parsed.append({
                    "capacity_gb": round(float(cap) / (1024 ** 3), 0) if cap else None,
                    "speed_mts": m.get("Speed") or m.get("ConfiguredClockSpeed") or None,
                    "part_number": (m.get("PartNumber") or "").strip(),
                    "type": t or "",
                })
            res["ram_modules"] = parsed
            if types:
                res["ram_type"] = max(set(types), key=types.count)
        except Exception:
            pass
    return res


def collect_all():
    return {
        "collected_at": common.now_str(),
        "hostname": platform.node(),
        "os": platform.platform(),
        "gpu": collect_gpu(),
        "cpu": collect_cpu(),
        "ram": collect_ram(),
        "board": collect_motherboard(),
    }


def main():
    common.setup_stdout()
    ap = argparse.ArgumentParser(description="采集本机硬件信息")
    ap.add_argument("--out", default="", help="写入 JSON 文件路径（不传则打印到标准输出）")
    args = ap.parse_args()
    hw = collect_all()
    txt = json.dumps(hw, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(txt, encoding="utf-8")
        print("[hw] 已写入:", args.out)
    else:
        print(txt)


if __name__ == "__main__":
    main()
