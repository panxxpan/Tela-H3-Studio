# -*- coding: utf-8 -*-
"""
ImageHub 专用 ComfyUI 无窗启动器。

作用：
1. 用 pythonw.exe 启动 ComfyUI 主程序；
2. 给 ComfyUI 及其自定义节点后续创建的子进程统一补 CREATE_NO_WINDOW，
   避免 git/pip/节点工具反复弹出黑色 CMD；
3. 不改变 ComfyUI 自身参数和工作目录。
"""
from __future__ import annotations

import os
import runpy
import subprocess
import sys


def patch_windows_subprocess() -> None:
    if os.name != "nt":
        return

    CREATE_NO_WINDOW = 0x08000000
    CREATE_NEW_CONSOLE = 0x00000010
    STARTF_USESHOWWINDOW = 0x00000001
    SW_HIDE = 0

    original_popen_init = subprocess.Popen.__init__

    def hidden_popen_init(self, args, *positional_args, **kwargs):
        try:
            flags = int(kwargs.get("creationflags", 0) or 0)
            # 只有程序明确要求新控制台时才尊重原参数；其余子进程全部隐藏。
            if not (flags & CREATE_NEW_CONSOLE):
                kwargs["creationflags"] = flags | CREATE_NO_WINDOW

            startupinfo = kwargs.get("startupinfo")
            if startupinfo is None:
                startupinfo = subprocess.STARTUPINFO()
                kwargs["startupinfo"] = startupinfo
            startupinfo.dwFlags |= STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = SW_HIDE
        except Exception:
            # 隐藏窗口是体验增强，不能阻断 ComfyUI 启动。
            pass
        return original_popen_init(self, args, *positional_args, **kwargs)

    subprocess.Popen.__init__ = hidden_popen_init

    try:
        original_system = os.system

        def hidden_system(command):
            try:
                return subprocess.run(
                    command,
                    shell=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                ).returncode
            except Exception:
                return original_system(command)

        os.system = hidden_system
    except Exception:
        pass


patch_windows_subprocess()

if len(sys.argv) < 2:
    raise SystemExit("comfy_hidden_launcher.py: missing ComfyUI main.py path")

comfy_main = os.path.abspath(sys.argv[1])
comfy_dir = os.path.dirname(comfy_main)
# 直接运行 main.py 时 Python 会把 main.py 所在目录放到 sys.path；
# 经启动器 runpy 启动时必须手动补上，否则会报 ModuleNotFoundError: comfy。
if comfy_dir not in sys.path:
    sys.path.insert(0, comfy_dir)
os.chdir(comfy_dir)
sys.argv = [comfy_main] + sys.argv[2:]
runpy.run_path(comfy_main, run_name="__main__")
