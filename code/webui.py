# -*- coding: utf-8 -*-
r"""本地 WebUI 服务入口
================================================================
一个进程同时提供：静态页面（web\）、JSON API、SSE 事件流，并管理所有子进程。

Windows 启动（开发目录中由 .runtime\win\start.exe 调用）：
    .runtime\win\python\python.exe code\webui.py              # 默认 49134，端口被占用会提示输入
    .runtime\win\python\python.exe code\webui.py --port 8080  # 指定端口
    .runtime\win\python\python.exe code\webui.py --no-browser # 不开浏览器

web/ 管理 HTTP 服务和共享状态，具体页面和工作流放在各自的业务包中。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 启动器开启了安全路径模式。只加入源码根，避免同一模块以两种名字加载两份状态。
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from core import common
from web import webui_main

common.setup_stdio()

if __name__ == "__main__":
    webui_main.main()
