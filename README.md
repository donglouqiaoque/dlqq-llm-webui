# dlqq-llm-webui · 综合性本地 AI 工程

**中文** ｜ [English](README.en.md)

## 🎬 Agent 演示视频

<video src="https://www.donglouqiaoque.com/git_res/dlqq-llm-agent.mp4" controls></video>

[▶ 点击播放 Agent 演示视频（MP4，27 秒）](https://www.donglouqiaoque.com/git_res/dlqq-llm-agent.mp4)

本项目训练出的权重 ｜ [ModelScope 模型仓库](https://www.modelscope.cn/donglouqiaoque/dlqq-llm-model)

**dlqq-llm-webui** 是一套本地运行的综合性 AI 工程：从字符级 GPT-2 的语料训练与对话，到带工具体系的 Agent、QQ 官方机器人、OpenAI 兼容 API/CLI、本地桥接服务、MCP/RAGFlow、环境安装、权重签名和发行打包。

核心能力：

- **本地模型**支持字符级 GPT-2 从零训练、对话与采样。独立的「微调」页可对本机 HF 与 Ollama / GGUF 文本底座执行全量或 LoRA 微调。
- **Agent / QQ**：Agent 支持内置工具、MCP 工具和 RAGFlow 知识库检索；QQ 官方机器人支持群聊/私聊、图片、引用、回复策略和指令键盘。
- **外部模型**：接入 OpenAI 兼容 API、Ollama 和 Codex CLI；提供 OpenAI 兼容桥接服务，可接 DSH 等客户端。
- **工程能力**：WebUI 十六个标签页、项目内置 Python、环境检测与安装、MCP/RAG 配置、权重 SHA-256 签名和发行包构建。

**项目沿革**：本项目由 `dlqq-llm` 仓库迁移至此，随后更名为 **`dlqq-llm-train`**；旧仓库已删除并重建，当前仓库为新仓库，提交历史从零开始；开源许可证由 Apache 2.0 调整为 MIT。项目现已扩展为综合性本地 AI 工程，并进一步更名为 **`dlqq-llm-webui`**。

```
语料目录 → 按样本留出验证集 → 从训练集建字符表 → 随机初始化 GPT-2 → AdamW 更新 → 验证与生成
```

「训练」页只用本次训练集统计的字符表和随机初始化的 `GPT2LMHeadModel(GPT2Config(...))`。
`chat_demo` 用于检查训练、保存和生成流程。`dlqq_llm` 用同一个模型学习正文和回答。

> 旧版手写 GPT 的 `.pt` 与 GPT-2 参数名不同，**不能直接加载**；切换后需要重新训练。

---

## 目录

- [快速开始](#快速开始)
- [环境准备](#环境准备)
- [训练模型](#训练模型)
- [跟模型对话](#跟模型对话)
- [用自己的语料](#用自己的语料)
- [参数与档位](#参数与档位)
- [运行模式与显存](#运行模式与显存)
- [缓存管理](#缓存管理)
- [目录结构](#目录结构)
- [常见问题](#常见问题)
- [把模型接进 DSH](#把模型接进-dsh)

---

## 快速开始

项目按平台存放运行时。Windows 使用 `.runtime/win/`，Linux 使用 `.runtime/linux/`，macOS 预留
`.runtime/mac/`。Windows 安装包和 Linux Debian 包各自附带对应平台的运行时。
从源码运行 Linux 版前请参阅 [Linux 运行时核对](#linux-运行时核对)。

Windows 源码包首次使用时运行 `script\compile_start\compile_start_exe.bat`（自动模式加 `-ai`），
然后双击 `.runtime\win\start.exe`。发行包直接双击根目录的 `start.exe`。
启动器会先独占绑定 `127.0.0.1:49134`。
如果端口已被占用或系统不允许使用，会弹出置顶窗口，显示当前 EXE 路径和冲突端口。
请输入 1 到 65535 之间的空闲端口，点击「启动」。端口无效或仍被占用时，窗口会保留并提示重输。
点击「取消」、关闭窗口或留空回车即可退出。**只有端口绑定成功后，启动器才会启动 Python 后端并打开浏览器。**

再次双击同一个 EXE 会打开该实例正在使用的地址。不同的 EXE 文件即使版本相同也能分别运行，
每个实例使用独立的端口。将鼠标停在托盘图标上可以查看端口和启动器路径。
同一项目目录下的多份 EXE 仍会共享项目数据，需要隔离数据时请使用不同的项目目录。

**Linux Debian 安装包**。用系统的软件包安装器打开与系统架构和依赖版本匹配的 `.deb`。
安装后从应用菜单打开「鸫楼桥鹊AI大模型WebUI」。程序在系统托盘中运行并打开默认浏览器，全程无需终端。
关闭浏览器标签后任务继续运行。再次点击应用图标或选择托盘里的「打开 WebUI」即可回到当前实例。
托盘也可以「打开日志」「打开目录」或「退出」。退出会停止 WebUI 及其子进程。
安装版的「打开目录」指向个人目录，源码版指向工程根目录。启动日志位于其中的 `.cache/logs/launcher/`。
完整包启用内置 STDIO MCP 时，支持系统托盘的服务器还会显示自己的图标，可从那里打开 MCP 控制台。
`dlw --check` 只初始化个人目录并显示路径，不启动服务。

程序位于 `/opt/dlw`。个人目录默认为 `~/.local/share/dlw`，设置了绝对路径的 `XDG_DATA_HOME` 时
使用 `$XDG_DATA_HOME/dlw`。个人目录内保留 `.cache/`、`properties/`、`model/`、`res/` 和
`.runtime/linux/` 的相对位置。默认 Agent 和 QQ 工作区分别在后者的 `default_workspace/` 和 `qqbot/`。
首次使用时只补齐缺失的配置目录、示例模型和语料目录。升级和卸载保留个人数据，不自动搬移源码工程里的文件。

**Linux 源码启动**。首次使用或更新启动模板和图标后，在项目根目录运行生成脚本。

```bash
bash script/compile_start/compile_start.sh
```

生成器把可执行的 `start.sh`、`logo.ico` 和 `logo.png` 放到 `.runtime/linux/`，不安装依赖。
`.runtime/` 和 `.runtime/linux/` 需要是实际目录。可以在其他位置创建指向 `start.sh` 的软链接。
加 `--check` 可只读核对脚本和图标的内容，以及脚本和项目 Python 的执行权限。此检查不验证 Python 包，也不启动服务。
项目 Python 具备 `script/make_runtime/requirements.txt` 中的 WebUI 依赖后，在项目根目录运行
`./.runtime/linux/start.sh`。与安装版一样，默认启动托盘并脱离终端。
默认地址为 `127.0.0.1:49134`。从托盘退出后可以立即用原端口重开。若端口被其他程序占用，
可在弹窗中输入可用端口或取消启动，程序不会自行换端口。
需要前台调试或在无桌面环境中运行时，可在 `dlw` 或 `start.sh` 后加 `--foreground`，按 `Ctrl+C` 退出。

Linux 桌面模式使用系统 GTK 3、GIO 和 Ayatana AppIndicator（Debian 系统包 `libayatana-appindicator3-1`）。
托盘图标和菜单跟随桌面面板的大小与字体。Linux 浏览器中的 WebUI 按可用窗口宽度调整页签间距、
侧栏和表单布局，沿用系统与浏览器的缩放设置。Windows 保留原有布局和比例。

页面共有十六个标签页。

| 标签 | 用途 |
|---|---|
| 训练 | 编辑和另存训练配置，预检语料与断点，从零训练或续训字符级 GPT，查看进度、损失曲线和日志 |
| 微调 | 选择本地 HF 或 Ollama / GGUF 底座和语料，预检、微调并保存独立结果，查看损失和日志 |
| 对话 | 选配置，直接打字；回复逐字出现，思考显示为与 Agent 相同的可折叠时间线并随会话保存，可随时【停止】 |
| Agent | 选择支持工具调用的 API 模型；可带 MCP 工具和内置 RAGFlow 知识库检索工具，也可不选工具直接对话 |
| QQ | 启动 QQ 官方机器人服务；QQ 消息交给本机 Agent 处理，可调用本机内置工具和 MCP 工具，页面实时显示对话与运行日志 |
| API | 接入任意 OpenAI 兼容服务，只保存 API Key 的环境变量名 |
| CLI | 查看 Codex 登录状态、模型目录和调用日志，点击模型行编辑设置 |
| 服务 | 起一个 OpenAI 兼容的本地桥接服务，页面上能实时看到每次问答 |
| 环境 | 检测项目 Python 和加速器，安装训练依赖与可选微调扩展，查看最近一次 RAGFlow 检测状态 |
| 配置 | 按「训练」和「微调」分别编辑 `properties/train/` 与 `properties/finetune/` 中的配置，保留注释与键顺序 |
| 缓存管理 | 按类别查看空间占用，预览清理范围，管理训练缓存、日志、临时文件和检测结果 |
| 数据迁移 | 从当前布局或 0.1.0 系列工程复制或移动数据，分项选择覆盖、跳过及源文件保留规则，执行前预览 |
| 签名 | 给 `model\<名字>\` 下的标准权重文件计算或校验 SHA-256 |
| MCP | 按服务器启用或禁用连接，配置 STDIO / HTTP 并查看工具列表 |
| RAG | 配置 RAGFlow 地址、端口和 API Key 环境变量名，测试连接、拉取知识库；工作流控制检索步骤，日志查看每次检索流程 |
| 版权鸣谢 | 在 WebUI 和 MCP 两个选项卡中分别查看项目许可证、第三方版权声明、依赖版本和许可文件。WebUI 中另列设计和协议参考 |

> **右键 `start.exe` 托盘图标 → 退出 = 结束程序**：训练、桥接服务、签名任务都会一起结束。
> 关掉浏览器标签**不算**退出，训练照跑，重新访问控制台地址即可。
> 托盘菜单还可以重新打开 WebUI、打开本实例的启动日志和安装目录。启动日志按 EXE 分开存放在 `.cache\logs\launcher\`。
> 每个模型目录里的权重文件带同名 `.sha256`，可在「签名」页核对后再加载。

`--config` 和 `--parent-pid` 等参数只用于 WebUI 与子进程之间的内部调用。

## 环境准备

Windows 的 WebUI、训练、对话、桥接服务和签名统一使用项目内置解释器。

```text
.runtime\win\python\python.exe
```

| 项 | 说明 |
|---|---|
| WebUI | 不需要系统 Python；`start.exe` 直接用项目运行时启动 |
| 训练 / 对话 / 服务 | 也使用同一个项目 Python，不再读取用户自己的 Python |
| 构建期 | 运行 `script\compile_start\compile_start_exe.bat` 编译入口；重建运行时用 `script\make_runtime\make_runtime_env.ps1` |
| torch | 2.x；在 WebUI「环境」页安装，可选 PyPI / CUDA / ROCm / XPU |
| transformers | 5.x；在 WebUI「环境」页和 torch、numpy 一起安装 |
| 加速器 | NVIDIA CUDA、AMD ROCm、Apple MPS、Intel XPU、Ascend NPU、Habana HPU、XLA/TPU、MTIA（需要对应 torch 后端）；没有可用加速器时回退 CPU |

### 第一次安装训练依赖

1. 按[快速开始](#快速开始)中的平台说明打开 WebUI。
2. 切到「环境」页；
3. 点项目 Python 旁边的【检测环境】：检测芯片类型和已安装 torch 暴露的加速器（NVIDIA CUDA、AMD ROCm、Apple MPS、Intel XPU、Ascend NPU、Habana HPU、XLA/TPU、MTIA），读取当前已安装的 Torch / Numpy / transformers 版本；如果 torch 已安装，CUDA 输入框填入安装包自带的 `+cuXXX` 版本（例如已安装 `2.11.0+cu128` 就填 12.8），ROCm 填入安装包自带的 `+rocmX.Y`；未安装时才按实际驱动/系统检测处理；
4. 安装表单按行填写：
   - **PyTorch**：芯片类型下拉框选硬件后端；驱动版本输入框填数字版本（如 CUDA `12.6`）；
     Torch 库版本可留空 = 最新，也可以手动指定；
   - **Numpy**：留空 = 最新版，也可以填 `2.5.4`；
   - **transformers**：留空 = 最新版，也可以填 `5.22.2`；
5. 点【安装 / 更新训练依赖】，等待 pip 日志结束；已安装且版本相同的库会自动跳过；
6. 再点一次【检测环境】，确认芯片类型/驱动版本和已安装版本。

检测环境只负责芯片类型/加速器版本和读取当前已安装版本；NVIDIA 使用 `nvidia-smi`，AMD 优先使用 ROCm/torch 信息，Apple 使用 macOS/MPS 信息，Intel XPU/NPU 使用系统视频控制器/PnP，其它后端以已安装 torch 的后端探测为准。已安装 torch 时 CUDA 输入框填入安装包自带的 `+cuXXX` 版本（安装 12.8 就填 12.8），不再被驱动 CUDA 覆盖；ROCm 填入 `+rocmX.Y`；只有未安装 PyTorch 时才按实际检测规则处理：
`nvidia-smi` 报告的 CUDA 低于 12.6 时显示“未安装-未找到可用的PyTorch版本”并禁止安装；
12.6～13.4 之间按实际版本填入对应通道（如 12.8 → `cu128`、13.2 → `cu132`）；
高于 13.4 时按最高支持的 `cu134` 填入。不会只映射两个固定版本。版本输入框默认留空即安装最新版，也可以手动指定。`2.14.1` 只是示例。
PyTorch、NumPy 和 transformers 由用户按训练需要安装。发行脚本按随包依赖清单构建独立环境，跳过本地训练包，保留 WebUI 也需要的共用依赖。
PyTorch 的 CUDA 包很大，下载时 pip 的原生进度条会直接显示在环境页下方的终端日志里；按钮旁同时显示“安装中…”，需要中断时点【停止安装】。日志区使用 xterm 自己的滚动视口，上下拖动都有效。
安装日志同时落盘到 `.cache\logs\env\install-*.log`，刷新浏览器后会自动回填，不会因为断 SSE 而丢失；实时安装保留 pip 原生进度条，历史回填会清理进度中间帧和 ANSI，避免窄窗口重放留下残影。

Ollama 不再在环境页单独检测，而是作为一条 OpenAI 兼容 API 配置放在「API」页；WebUI 启动时
和 Python / MCP / 其他 API 一起检测，之后训练、对话、服务启动前不会重复自动检测。

「环境」页将训练依赖安装到当前平台的项目 Python。Windows 使用 `.runtime/win/python/Lib/site-packages`，
Linux 上的 CPython 3.14 使用 `.runtime/linux/python/lib/python3.14/site-packages`。训练进程负责加载 torch，WebUI 在安装时仍可使用。
安装器按 `packaging.tags` 选择适配当前解释器和平台的 wheel，并遵守随包依赖的版本约束。

`script\make_runtime\requirements.txt` 指定运行依赖，`constraints.txt` 锁定版本并记录许可证。
随包运行时包含蓝牙后端所需的 bleak 和 Windows 组件，以及 LangChain、LangGraph、Pydantic、Tenacity、Pillow 和 websockets。
`langgraph-prebuilt` 提供工具节点，`langgraph-checkpoint` 提供检查点接口。构建时递归核对实际安装的包、许可证、版权声明和内嵌组件。

### 重建项目 Python

运行时缺失或损坏时，在 PowerShell 里运行：

```text
script\make_runtime\make_runtime_env.ps1
```

默认从只读的 `.env\bin\python` 创建临时环境，安装随包依赖，执行 `pip check`、许可证校验、导入测试和离线工作流测试。
脚本在切换前将 pip 等命令行入口指向正式路径 `.runtime\win\python\python.exe`，并同步更新安装清单 `RECORD` 中的哈希和文件大小。
验证通过后才切换到 `.runtime\win\python`。新路径复检失败会恢复原环境。成功后只清理本次生成的 `python.old-…`，清理失败会报告残留路径。

从旧版平铺目录升级时，先退出程序，将 Windows 运行时、工具链、图标和 MCP 许可材料一起移到
`.runtime\win\`，再运行启动器编译脚本。旧 `start.exe` 内嵌了原解释器路径，单独移动它无法生效。
如需继续使用 `python\Scripts` 中的命令行入口，用同版 Python 样本和 `-PreserveInstalled` 重建运行时。
WebUI 安装依赖使用项目解释器调用 `-m pip`。已有的自定义工作区保持原路径。
若当前平台还没有对应目录，原有的 `.runtime/default_workspace` 和 `.runtime/qqbot` 可继续使用。

- **保留训练环境**时加 `-PreserveInstalled`，要求原环境与样本的 Python 版本一致。脚本保留 `Lib\site-packages`、`Scripts` 和 `share`，再应用随包版本约束。默认重建后需要重新安装训练依赖。
- `-Source <目录>` 可指定 CPython 样本。`-Packages` 可追加本地依赖。自动化运行时加 `-NoPause` 或 `-Ai`。
- `-Plan` 只解析依赖。`-VerifyOnly` 只读检查当前环境。`-RefreshNotices` 从已安装的包重新生成许可清单并复检。

### 打包发行

#### Windows

```text
script\make_release\make_release_env.ps1
```

加 `-AuditOnly` 可在编译和打包前只读检查当前环境、许可文件和离线工作流。
它与 `-VerifyOnly` 都会运行 `script/make_runtime/check_workflows.py`。离线检查会核对首页引用的自有脚本和样式，逐一验证静态路由返回的内容与源文件一致。
测试还会用模拟响应和内存中的训练步骤验证编排，
覆盖流式事件、工具次序、插话、停止恢复、上下文压缩、检索、桥接、字符对话和续训调度。
已安装 NumPy 时还会检查内存中的问答掩码、长回答切分、分组采样与断点一致性。测试不会启动服务、访问供应商、读取真实语料或训练模型。
打包时仅复制依赖清单中各包登记的文件，在精简环境中再校验依赖、运行工作流测试和检查版权材料。

脚本读取 `code\config\version.json` 的 `project_name` / `version`，先编译 `.runtime\win\start.exe`，
再生成 `.release\<project_name>-<version>\`：

- `bin\`：启动器、`code`、`web`、`properties`、`.runtime\win`（精简 Python / Java / MCP jar）、
  `model\chat_demo`、`res\chat_demo` 和许可证；不包含 README（仓库文档不随安装包分发）；
- `zip\`：`*-win-x86_64-bin.tar.xz`（没有 `tar.exe` 时回退 zip）；
- `exe\`：Inno Setup 安装包（找不到 `ISCC.exe` 时用 `-Iscc <路径>` 指定），默认安装到
  `D:\Soft\dlqq\dlw\<版本号>`。卸载时会清理 `code\` 和各 Python 包里的
  `__pycache__`，并弹出「保留 / 删除 / 取消」窗口。
  选择「保留」保留 `.cache` / `model` / `res` / Agent 工作区，选择「删除」连同这些用户数据一起删除；
- `.release\.iss_files\`：由 `script\make_release\installer.iss.template` 生成的 Inno Setup
  脚本；模板是中文界面文本的唯一来源，`make_release_env.ps1` 保持纯 ASCII；
- `bin\LICENSE`、`bin\THIRD-PARTY-NOTICES.txt` 和 `bin\licenses\` 属于 WebUI。根声明注明 MCP 许可由 [MCP 服务器项目](https://github.com/donglouqiaoque/dlqq-mcp-server-java-server) 单独管理。
- MCP 的 `LICENSE`、`THIRD-PARTY-NOTICES.txt` 和 `licenses\` 在开发目录 `.runtime\win\`、发行目录 `bin\.runtime\win\` 内均与 `dlqq_mcp_server.jar` 同级。Java 模块许可保留在 `.runtime\win\java\legal\`。

WebUI 的 Python 清单位于 `.runtime\win\python\licenses\packages.json`，只列 WebUI 用到的包。
「版权鸣谢」中的 MCP 选项卡直接显示服务器随附的许可证和声明。发行脚本原样复制这些文件并核对内容。升级 MCP 时，请将与 JAR 配套的原始许可材料放在同一目录。
发布前请按 `licenses\SOURCE-AVAILABILITY.txt` 和各组件随附的许可条款核对相应版本的源码及构建材料。

项目版权声明写在 `LICENSE` 文件首部（`Copyright (c) 2026 鸫楼桥鹊`），不单独维护 `COPYRIGHT` 文件；第三方版权与许可证、未随包分发的设计/协议参考（含 DSH 与 QQ 官方 Node.js SDK）见 `THIRD-PARTY-NOTICES.txt` 和 `licenses\`。

自动化模式加 `-NoPause` 或 `-Ai`。用 `-SkipBuild` 打包已有入口时，脚本会拒绝仍指向旧路径的启动器。

#### Linux Debian 包

在目标架构的 Linux 系统（amd64 或 arm64）上准备 Bash、coreutils、diffutils、dpkg、dpkg-dev、
binutils 和 desktop-file-utils。先核对[项目 Python 和许可清单](#linux-运行时核对)，再从工程根目录运行。

```bash
bash script/make_release/make_release_env.sh
```

默认构建完整包。`.runtime/linux/` 内需要 Microsoft Build of OpenJDK 25（含 `jlink` 和 `jmods`）、
`dlqq_mcp_server.jar`、`libs/`、`LICENSE`、`THIRD-PARTY-NOTICES.txt` 和 `licenses/`。
服务端需支持下文的 `DLQQ_MCP_DATA_ROOT`。构建时用 `jlink` 生成精简 Java 运行时，保留 `java/legal/`
和服务端原始许可。缺材料时列出错误并退出。只需 WebUI 和外部 MCP 时，使用以下命令。

```bash
bash script/make_release/make_release_env.sh --without-mcp
```

- `--without-mcp` 省略内置服务器、Java、Bleak 和 dbus-fast。Bleak 用于蓝牙，dbus-fast 还用于 MCP 的 Linux 托盘。
  WebUI 自身的托盘在两种包中都可用。两个版本的包名相同，
  同版完整包可直接升级带 `~nomcp1` 后缀的包。
- 两种模式都可加 `--audit-only` 只读检查现有入口、依赖、许可、示例模型签名和离线工作流。
  构建时默认重新生成启动脚本和图标，加 `--skip-build` 则校验并沿用已有入口。
- 产物写入 `.release/<project_name>-<version>/deb/`。`DEB_MAINTAINER` 默认为
  `鸫楼桥鹊 <noreply@localhost>`，公开发布前请换成真实的 `姓名 <邮箱>`。
  `dpkg-shlibdeps` 根据实际二进制生成依赖。请在计划支持的最旧系统上准备对应运行时和打包环境，
  用 `dpkg-deb -f 文件名.deb Depends` 核对兼容性。
- 脚本只精简发行副本，调整 CPython 的备用前缀和构建路径，按 `RECORD` 复制依赖。
  完整包核对 MCP JAR 与构建输入一致，并用随包 Java 检查入口。若 JAR 含 Linux 托盘模块，
  还会用 WebUI 随包的 CPython 检查该模块和 D-Bus 依赖，内置 MCP 与 WebUI 共用这个解释器。
  不带本地训练包、缓存或个人工作区。生成后会在临时目录解包，复核依赖、许可、离线工作流和两次用户初始化，
  验证通过后才替换同名产物。整个打包过程不安装软件或启动服务。

### 用哪个 Python

解释器路径由所在平台决定。Linux 源码工程和 macOS 需另行准备原生运行时。
Debian 安装版以随包 CPython 为基础，在个人目录下建立虚拟环境。环境页安装的训练依赖只写入个人环境。

```text
Windows  .runtime/win/python/python.exe
Linux    .runtime/linux/python/bin/python3
macOS    .runtime/mac/python/bin/python3
```

- 训练与微调配置不再读取 `python=`，统一使用项目 Python。
- 不再查找 PATH 上的 `python` / `python3` / `py`；
- 找不到解释器时提示缺少的路径。Windows 可运行 `script\make_runtime\make_runtime_env.ps1` 重建；
- 训练 / 对话 / 服务 / 签名全部使用同一个项目 Python；
- 重启 WebUI 后环境检测结果会清空，需要重新检测。

### Linux 运行时核对

准备 Linux x86-64 开发环境时，将原生 CPython 放在 `.runtime/linux/python/`，将 Microsoft Build of OpenJDK 25
放在 `.runtime/linux/java/`。项目解释器和 Java 入口分别为 `python/bin/python3` 和 `java/bin/java`。
使用内置 MCP 时，保留同版服务端的 `dlqq_mcp_server.jar`、`libs/`、`LICENSE`、
`THIRD-PARTY-NOTICES.txt` 和 `licenses/`，与 `java/` 并列放置。
启动脚本和站点图标按[快速开始](#快速开始)生成。运行 `bash script/compile_start/compile_start.sh --check` 可单独核对。

以本地安装的 CPython 3.14.10（PSF-2.0）为例，许可证原文在
`.runtime/linux/python/lib/python3.14/LICENSE.txt`。`python/VERSION.txt` 记录解释器和本机安装的包版本。
版权鸣谢页从 `python/licenses/packages.json` 读取本平台的 WebUI 依赖清单。完整声明见同目录的
`THIRD-PARTY-NOTICES.txt`，其中不列入单独安装的训练和微调包。环境页安装依赖时还需要同目录的
`runtime-constraints.txt`。

- **显卡兼容性**。驱动显示的 CUDA 版本只表示驱动能力。以 PyTorch 2.11.0 为例，Tesla V100 的计算能力为
  7.0，应选支持 `sm_70` 的 `cu126`。即使环境页按驱动填入 13.0，也要将 CUDA 版本改为 `12.6`，
  Torch 库版本填 `2.11.0`。该版本的 `cu128` 和 `cu130` 最低要求 7.5。
  参见 [PyTorch 官方架构支持表](https://dev-discuss.pytorch.org/t/dropping-volta-support-from-cuda-12-8-binaries-for-release-2-11/3290)。
  从零训练时，V100 使用 FP32。换卡后请重新检测，并通过实际张量运算确认所选构建能在该卡上执行。
- **依赖冲突**。固定 `transformers==5.25.1` 和 `huggingface-hub==2.5.0` 时，
  `tokenizers==0.23.3` 的版本范围与两者兼容。`tokenizers==0.23.1` 要求 Hub 低于 2.0，会导致解析失败。
- **检查范围**。训练和微调的 `--check-config` 校验参数并构建工作流，不加载权重或执行训练。
  离线工作流检查会在缺少 NumPy 时跳过数据测试。核对结果时同时查看跳过数，另行验证 GPU 和内置 MCP。
- **平台限制**。原生文件和目录选择框、安装任务的进程树停止功能使用 Windows 接口。Linux 上请在可编辑的路径框中直接填入本机路径。
  内置 MCP 的蓝牙工具若提示缺少 `python/python.exe`，请核对服务端版本是否支持 Linux 的 `python/bin/python3`。
  蓝牙后端需要 Bleak 和 dbus-fast，仅安装这两个包不能改变服务端查找解释器的路径。

### 环境检测

- 统一在「环境」页检测，训练 / 对话 / 服务页的快捷检测按钮也只是检测同一个项目 Python；
- 检测内容包括：Python 版本、位数、torch / numpy / transformers、pip / ensurepip、CUDA；
- 缺少训练依赖时，训练 / 对话 / 服务按钮不会启动，先到「环境」页安装；
- 不再存在“每个配置对应不同 Python”的情况，因此也没有多解释器冲突。

### 环境不对时会怎样

未检测或检测不通过时，不会启动训练 / 对话 / 服务，也不会去 PATH 里另找解释器。  
没有显卡时自动回退 CPU（只是慢），不会因为找不到 CUDA 而报错。

---

## 训练模型
### 在「训练」页从零训练或续训

1. 打开「训练」，从 `properties\train\` 选择配置。左侧显示配置文件中的首条说明。可以从 `res\` 列表选择语料，也可以浏览或填写目录。相对路径从工程根目录解析。
2. 填写模型名，核对下方的输出路径。直接调整学习率、更新步数、批量和模型结构。有效批量等于批量大小乘以梯度累积步数。展开其余分组可以设置词表、问答采样、优化器、断点、缓存和对话预览。将鼠标停在输入框上可查看配置键和说明。
3. 点击「启动前检查」可直接检查尚未保存的表单。检查列出语料文件数与大小、依赖状态、目标目录和可续训步数或原因。它只查看文件清单和断点元数据，不加载权重，不读取语料正文，也不测试显存。
4. 选择「从零训练」会随机初始化模型。同名模型已有推理文件时，页面会先请你确认替换。选择「继续训练」只恢复本次训练的完整断点。表单有改动时，启动按钮会提示先保存。训练、微调和安装依赖不能同时运行。
5. 右侧显示更新步数、训练损失和验证损失。两个评估点后出现最近最多 100 次评估的曲线。两次评估相隔较久时，完成更新后约每 5 秒报告一次步数，损失、速度和学习率随评估更新。收起参数可加宽日志，刷新或重连时从 `.cache\logs\train\` 恢复最近日志尾部。
6. 「停止」会中断进程。尚未写成完整断点的进度无法恢复。需要续训时选择相同配置和模型名，确认总更新步数大于断点步数。

LangGraph 依次准备语料、构造随机模型、按需恢复断点、分段执行 PyTorch 更新与验证。`max_iters` 表示实际更新次数。首个评估或存档点及最后一步均做验证，不会导出未经训练的初始化参数。最后展示的是末步采样，根目录保留验证最佳的模型。

**训练边界**　训练页不读取其他模型、分词器或预训练词表，不调用外部推理服务，不查语料配答案。只有独立的「微调」页能使用指定底座。
续训先核对本次训练标识、语料指纹、字符表、输出目录、训练配置、权重摘要与采样进度，再恢复权重、优化器、调度器、采样游标和随机状态。只有推理权重、旧格式断点或检查失败时会停止并说明原因。`--check-config` 只校验参数并构建训练图。

### 配置文件在哪、怎么改

- 文件：`properties\train\<名字>.properties`，一行一个 `key=value`，`#` 开头是整行注释；
- **不要写行尾注释**：解析器按 `split("=", 1)` 取值，`block_size=128  # 说明` 会把注释当成值；
- 四个文件的键集合、顺序、分节保持一致，新增键要同时出现在四个文件里；
- 「训练」和「配置」页都可修改参数。保存时保留注释、空行和键顺序，并把原文件备份到 `.cache\config\backups\train\`。
- 切换页签会保留训练草稿。切换配置或重新载入前会提示放弃修改。若同名配置已在别处更改，先核对，再重新载入或另存。

### 想加一套新配置

选择接近的配置，改好参数后点「另存为」，输入新文件名即可，不能覆盖同名文件。**另存只改变配置名。** 想保留已有模型时，也要更改 `model`。

## 微调本地大模型

「训练」从零创建字符级 GPT。「微调」在单独的子进程中对已有的本地因果语言模型做监督微调。两者使用不同的配置、日志和保存目录。微调不会下载底座，不会调用远程 Ollama 服务，也不会执行模型仓库自带的 Python 代码。

1. 在「环境」页检测并安装基础训练依赖。使用 LoRA、GGUF 或 SentencePiece 分词器时点「安装微调扩展」。这会安装 PEFT、Accelerate、GGUF 和 SentencePiece，保留当前 PyTorch、NumPy、Transformers 版本。这些按需安装的包不随安装程序分发。
2. 进入「微调」页，选择 `properties/finetune/local_lora.properties`。示例使用已经训练好的 `model/chat_demo` 和 `res/chat_demo`。没有这份权重时，直接选择自己的本地底座和语料，修改输出名称。
3. 选择模型格式，从列表选择已发现的模型，或手动指定路径。所有相对路径从工程根目录解析。
4. 先用小批量和 `max_steps=1` 检查设备是否能容纳模型，正式微调时换一个输出名称。点击「启动前检查」核对文件、依赖和目标目录。预检不加载权重，不保证架构兼容或显存足够。
5. 「保存配置」更新当前文件，「另存为」新建微调配置。「保存并开始微调」会先保存已修改的表单。训练、微调与安装依赖不能同时运行。日志保存在 `.cache/logs/finetune/`，刷新页面可恢复最近日志。停止会结束本次进程，未完成的微调不支持续跑。

| 来源 | 本地输入和限制 |
|---|---|
| HF | 选择包含 `config.json`、分词器和 `model.safetensors` 或 `pytorch_model.bin` 的目录，支持标准分片索引和本项目的 `chars.json`。使用本机 Transformers 支持的非量化因果语言模型。 |
| Ollama / GGUF | 选择已下载的 `模型名:标签`，省略标签时使用 `latest`，也可指定单文件 GGUF。程序按 `OLLAMA_MODELS` 或用户目录下的 `.ollama/models` 解析清单和模型层。只支持 Transformers 能加载模型和分词器的完整文本底座。云端、分片、附加视觉层或适配器的模型不适用。 |

[Transformers 的 GGUF 加载说明](https://huggingface.co/docs/transformers/gguf)介绍了解量化过程。微调会将量化权重展开为可训练参数，实际内存可能达到文件大小的数倍。LoRA 也需要容纳展开后的底座。

### 语料与训练参数

可选单个 UTF-8 文件或目录。TXT 按连续序列训练。JSON 支持单个对象或数组，JSONL 和 NDJSON 每行一个对象。以下是三种可用的 JSONL 记录。

```jsonl
{"text":"在这里填写要继续学习的正文。"}
{"input":"一周有几天？","target":"七天。"}
{"messages":[{"role":"user","content":"如何打招呼？"},{"role":"assistant","content":"你好！"}]}
```

问答也接受 `instruction/input/output`、`question/answer` 和 `prompt/response`。外部底座优先使用自带的聊天模板，缺少模板时使用可读的英文角色标记。提示和填充位置不计损失，长回答分窗保留前文，每个目标 token 只计分一次。

项目字符模型沿用固定词表。对话微调与从零训练共用 `dlqq-chat-v1`，词表外字符会跳过。缺少这套标记的字符底座仍可微调纯文本。要用结构化问答微调，请先用新版训练页从零训练一个含问答的模型。

| 配置 | 含义 |
|---|---|
| `source`、`base_model`、`data_path`、`output_name` | `hf` 或 `ollama`、本地底座、语料路径、输出目录名 |
| `method`、`export` | `lora` 或 `full`。`merged` 导出完整模型，`adapter` 仅供 LoRA 使用 |
| `lora_rank`、`lora_alpha`、`lora_dropout`、`lora_targets` | 秩、缩放系数、丢弃率、目标层。默认 `all-linear`，也可用英文逗号分隔模块名 |
| `epochs`、`max_steps`、`learning_rate`、`seed` | 轮次、总优化步数上限（0 表示仅按轮次）、AdamW 学习率、随机种子 |
| `batch_size`、`grad_accum`、`max_length` | 批量、梯度累积步数、序列长度上限。有效批量为前两项的乘积，末批按实际有效 token 数归一 |
| `device`、`precision`、`grad_checkpoint` | `auto/cpu/cuda`、`auto/fp32/fp16/bf16`、梯度检查点。CPU 使用 FP32，混合精度需要兼容的 CUDA / ROCm 设备。FP16 梯度溢出时自动降低缩放系数，跳过的批次不计入优化步数 |

结果写入新的 `model/finetune/<输出名称>/`，已有目录禁止覆盖。完整 HF 结果含模型、分词器和 `finetune.json`。标准分词器的完整结果另带 `Modelfile`，支持该架构的 Ollama 可以在输出目录运行 `ollama create my-tuned -f Modelfile`，见 [Ollama 导入说明](https://docs.ollama.com/import)。项目字符模型保留 `chars.json`。LoRA 适配器需配合原底座使用，GGUF 来源要先用相同文件加载解量化底座。对话和桥接服务的本地字符模型列表继续读取训练配置，通用 HF 输出不会自动加入该列表。

只检查配置和工作流时，在项目根目录运行 `.runtime\win\python\python.exe code\finetuning\finetune.py --config properties\finetune\local_lora.properties --check-config`。

## 跟模型对话

### 通过 Codex CLI 对话

在启动 WebUI 的账户下安装 Codex CLI，运行 `codex login` 完成登录。启动检测的第五项会查找 CLI、检查登录状态，并以 `codex debug models --bundled` 读取当前版本自带的可见模型。**CLI** 页的提供方下拉框目前只有 **Codex**；点击 **检测模型** 可刷新目录。

在 **对话**、**Agent** 或 **QQ** 的模型菜单选择具体模型，例如 **Codex/GPT-6.2 Astra（CLI）**。适配器将对应标识 `gpt-6.2-astra` 传给 `codex exec --model`，使用本机登录凭据。图片通过临时文件和 `--image` 传入。Agent 和 QQ 时间线按 CLI 事件显示公开的思考摘要、进度回复和工具状态，更新频率取决于 CLI 输出。WebUI 按会话选择执行工具。服务页桥接服务和 RAG 大模型检索也可使用 CLI 模型。

WebUI 生成回答时为 `codex exec` 单独启用 `features.respect_system_proxy=true`，无需修改全局 `config.toml`。Codex 按系统代理规则选择连接路径，使用内置提供方的 WebSocket 支持和 HTTP 回退机制。**CLI → 日志** 中的「遵循系统代理设置」表示已请求启用该策略，具体请求也可能按系统规则直连。选择具体模型时，生成进程复用最近一次检测读到的内置模型目录，省去每轮远程刷新。

点击 **CLI → 模型** 中的一行，可设置上下文、输出预算、静默超时、工具、图片输入和推理档位。保存后重新检测仍保留设置，点击「恢复检测值」可清除覆盖。模型选择菜单在没有档位时会提示使用模型默认思考等级。

- 目录默认上下文与最大上下文分开显示。需要更长上下文时，点「使用最大值」并保存，WebUI 会把指定值传给 Codex。对话、Agent 和 QQ 都按目录的有效比例计算可用窗口，再预留输出预算。未配置且目录未提供输出值时，默认预留可用窗口的四分之一，最多 256K。该预算用于 WebUI 管理历史，实际输出长度由 Codex 决定。
- 静默超时默认 1800 秒，每次收到子进程输出重新计时。设为 0 可关闭静默超时，仍可手动停止。

**Agent 和 QQ 工作区权限**。在 Agent 输入框的「工具」旁，或 QQ 会话标题与模型之间，点「权限」可查看工作区路径、刷新权限、分别调整资源权限和操作权限。启动恢复、切换工作区和保存后，WebUI 通过 `dlqq_workspace_permission_get` 读取实际等级。资源权限为 `chat` 时也能读到两项权限。保存时只提交变更项，提权须在 MCP 服务器窗口批准。同一工作区的所有会话共享权限，QQ 按所选群聊或私聊的工作区生效。

资源权限为 `chat` 时，内置工具只允许 QQ 文字回复 `qq_send_reply`。读取图片、RAGFlow 检索和 QQ 文件发送均至少需要 `readonly`。无法确认资源权限时也只保留 QQ 文字回复。操作权限单独控制 MCP 的键鼠、屏幕和外设等操作。关闭会话的 MCP 工具开关仍会核对内置工具权限。

**Agent 和 QQ 读取图片**。启用图片输入的模型可用 `read_image(file_path)` 读取进程有权访问的本机图片。绝对路径可跨盘符，相对路径从工作区解析，可用 `..` 访问上级目录。支持普通 PNG、JPEG、WebP、GIF，每张最多 12 MiB、4000 万像素，每步最多四张。拒绝链接、网络共享路径、设备路径及 `.git`、`.dlqq` 目录。原图只读，副本保存在会话媒体目录，后续请求最多附上最近四张工具图片。Codex CLI 传图时会写临时文件。

**注意图片隐私。** QQ 消息也可能触发模型读取工作区外的图片。选择远程模型时，图片会发给对应服务。QQ 的 `qq_send_file` 仍只发送当前工作区内的文件。

打开 **CLI → 日志** 可查看启动检测、手动检测和每次对话、Agent、QQ 调用。默认跟随最新调用，也可在「调用」下拉框选中某一次，单独查看它的实时输出和结束状态。进度条按终端方式原地刷新。登录检测只显示登录结果，避免暴露账户信息。WebUI 在内存中保留运行中的调用和最近 24 条已结束调用，每条最多保留最近 1,048,576 个字符。刷新页面可以回看，重启 WebUI 后重新记录。
在「对话」标签里：

1. 选择已有权重的本地训练配置。页面按 `properties/train/` 下的配置匹配 `model/<名字>/`。
2. 在「配置」页调整该配置的 `chat_temperature`、`chat_top_k`、`chat_repeat_penalty` 和 `chat_max_new`。
3. 输入内容回车发送，回复会**逐字**出现；输入框右下角是同一位置的发送/停止按钮，
   空闲时显示 ↑，生成中变成 ■，点击即可停止当前会话。

- 同一推理进程可服务多个会话，每次仅使用当前会话提供的文本。开始训练时会释放同一输出目录的常驻模型，训练期间请选其他模型。
- 网页和命令行的本地对话最多携带最近 8 轮完整问答。两者和桥接服务共用训练时的模板，按 `block_size` 从近到远保留完整轮次。超长问题保留首尾和角色标记，历史只带问题和最终回答。
- 模型输出独立思考段时，对话页将其放进思考卡片。桥接服务接受开头的 `system` 消息，流式和非流式响应都用 `reasoning_content` 传递思考，`content` 只含回答。生成预算用尽时，未结束的思考仍在思考段。
- 词表外字符会跳过，全句没有可识别字符时给出提示。新模板按专用结束符或下一角色的编号停止，普通换行和正文中的称呼不触发停止。纯文本续写只接当前输入。
- 能放入历史不等于掌握了多轮指代。需要追问能力时，请提供真实的多轮 `messages` 并用未见过的问题检查效果。
- 助手回复会按 Markdown 渲染，支持 `$...$` 和 `$$...$$` 数学公式（本地 KaTeX）；
  用户消息和插话同样按 Markdown 渲染，支持代码块、表格、列表和安全链接；
  每条用户消息和 AI 回答都提供「显示原文 / 显示 Markdown / 复制原文」操作；
  操作按钮默认折叠，点击消息任意位置展开；非最终回答和最终回答都只折叠按钮，正文始终显示；
  空回答同样保留操作入口；AI 最终回答下方显示本轮缓存命中率和输入/输出 Token；
- 页面标题旁显示当前版本号，并根据版本后缀显示「正式版」或「预览版」；
- 页面右上角提供「主题」下拉框：跟随系统 / 深色主题 / 浅色主题；
  默认跟随系统，选择结果保存在浏览器本地；
- 「数据迁移」支持按分类选择复制或移动，允许独立设置同名冲突和失败文件的处理方式。
  会话、附件和恢复记录一起迁移。完成后后端自动重启，等待重启完成再刷新页面。
- API 模型（包括 Ollama）的模型和思考等级合并到输入框下方的同一个按钮里，点开后先选模型、
  再选推理等级。档位来自检测结果或模型设置，未配置时菜单顶部提示沿用模型默认值。推理等级第一项 `Default` 表示
  不发送任何思考参数，交给服务端默认行为；`关闭` 才是显式关闭思考。
- 对话页模型按钮右侧新增「联网工具」开关，仅支持可调用工具的 API / Ollama 模型。开启后，
  WebUI 把 `dlqq-mcp` 的 `dlqq_deepseek_web_search`（联网搜索）和
  `dlqq_deepseek_web_fetch`（网页抓取）工具定义交给模型，由模型自行发起工具调用；
  工具结果作为 `tool` 消息返回给模型后继续回答，工具失败也按失败结果返回并继续本轮。
  系统提示词和时间只在首次或内容变化时注入；工具定义/变更只在开关或工具 schema 变化时
  注入，可在轮次标题展开查看。Chat 会话统一以当前平台的 Agent 默认工作区作为 MCP 工作区。

## 用自己的语料

**语料统一放在一个目录里**（`data_path` 只接受目录，不再接受单个文件）。

先在 `res\` 下建一个目录，例如 `res\my_corpus\`，把语料文件丢进去：

```
res\
  my_corpus\
    part1.jsonl
    part2.jsonl        ← 可以多个文件，逐行识别正文和问答
    notes.txt
```

建议把问答存成 JSONL，每行一个对象。训练页支持以下输入。

| 文件 | 怎么处理 |
|---|---|
| `.jsonl` 问答（如 `input` 和 `target`） | 自动转换为结构化问答，可在同一行加 `system` 和 `reasoning_content` |
| `.jsonl` 的 `messages` | 开头可有一条 `system`，之后由 `user` 和 `assistant` 轮流发言。每次回答单独学习，整段按首问分组 |
| `.jsonl` 的 `text`、`.txt` | 预测正文的下一个字符 |

已有问答字段可以继续使用。新语料推荐用 `messages`，每条消息包含 `role` 和 `content`。追问应放在同一条记录里，两行独立问答不会自动连接。

```jsonl
{"input":"什么是过拟合","target":"模型在训练集上表现很好，换成新样本时表现变差。"}
{"messages":[{"role":"user","content":"我想种薄荷。"},{"role":"assistant","content":"先选一个排水好的花盆。"},{"role":"user","content":"它需要光照吗？"},{"role":"assistant","content":"需要，可以把花盆放在有阳光的窗边。"}]}
{"messages":[{"role":"system","content":"用中文回答。"},{"role":"user","content":"三盒笔，每盒两支，共几支？"},{"role":"assistant","reasoning_content":"3 × 2 = 6","content":"一共六支。"}]}
```

`assistant.content` 填最终回答。只有提供了独立的 `reasoning_content` 文本才会学习思考段，也识别 `reasoning`、`thinking` 和 `think` 字段。没有标注时直接学习回答。训练器不会补写思考，也不会把正文里的 XML 示例解析成标签。

**无需在语料里写控制符。** 以下是 `dlqq-chat-v1` 的两种序列示意，省略了可选的系统消息。

```text
<|user|>你好<|end|><|assistant|><|final|>你好！<|end|>
<|user|>三盒笔，每盒两支，共几支？<|end|><|assistant|><|reasoning|>3 × 2 = 6<|final|>一共六支。<|end|>
```

含问答的词表为 `system`、`user`、`assistant`、`reasoning`、`final`、`end` 各预留一个 ID。上面的每个标记只占一个 token。提示以 `<|assistant|>` 结尾，模型从下一个标记开始预测。普通文字仍按字符编码。纯文本训练不预留这 6 个位置。

**升级已有模型时请另取模型名从零训练。** 旧字符权重仍可按原格式对话。新模板需要重新建表，旧断点不能续训。首次训练会自动生成新缓存，无需删除原缓存或改写已有问答文件。

在「训练」页选择语料目录、填写新模型名和总更新步数，然后另存为新配置。对应的配置项如下。

```properties
data_path=res/my_corpus
model=我的模型
max_iters=5000
```

小样例适合检查流程。仅凭语料体积无法推断模型能否对话。检查新问题的相关性、换说法后的稳定性、追问能否接上前文以及能否自然结束。

目录里的文件按 UTF-8 / utf-8-sig / gb18030 / big5 自动识别，记事本存的 GBK 文件也能直接读。

### 下载来的语料要先清洗

从维基、fineweb 这类源下回来的东西不能直接喂（维基是 `{{模板}}` `[[链接]]`，网页语料混着英文和广告）。
清洗要做的是：剥维基标记、统一空白、长度过滤、中文占比过滤、按行去重，
最后输出训练脚本能直接吃的 `.txt`（段落间空行）或 `.jsonl`。
本机有现成的清洗脚本（不随仓库发布），用法见 AIRES.md。

---

## 参数与档位

| 配置 | 层数 | 头数 | 隐藏维度 | 窗口 | 批量 | 用途 |
|---|---|---|---|---|---|---|
| `chat_demo` | 4 | 4 | 128 | 256 | 8 | 检查训练流程，样本太少，容易背题 |
| `dlqq_exam` | 6 | 6 | 384 | 512 | 16 | 题干、选项、答案与解析 |
| `dlqq_llm` | 8 | 8 | 512 | 512 | 16 | 通用中文正文和问答 |
| `dlqq_poem` | 6 | 6 | 384 | 256 | 32 | 纯续写 |

可以在「训练」页按分组调整参数，也可以在「配置」页或 properties 文件中直接改键值。

```properties
n_layer=6
n_embd=384
lr=0.001
max_iters=5000
```

常用的几个键：

| 键 | 默认值 | 含义 |
|---|---|---|
| `data_path` | 无 | 语料目录；必须指定，未配置时训练直接报错 |
| `model` | `mymodel` | 输出到 `model/<名字>/`。训练配置使用 `model`，脚本内部对应 `out_path` |
| `max_iters` | 2000 | 训练步数，最直观的「训练多久」 |
| `batch_size` | 32 | 每步几条样本，显存不够就调小 |
| `block_size` | 128 | 模型上下文长度，至少 16。短批次右侧填充，不改变结构 |
| `lr` | 3e-4 | 学习率 |
| `dropout` | 0.1 | 语料小的时候可以调大一点 |
| `eval_interval` | 200 | 多少步评估一次、顺便决定要不要保存 |
| `max_vocab` | 8000 | 训练侧高频字符和问答专用字符的总上限，0 表示最多 65,536 |
| `val_frac` | 0.05 | 按问题或正文分组留出的目标比例，实际条数取决于分组 |
| `qa_ratio_start` / `qa_ratio_end` | 0.20 / 0.80 | 混合语料中抽到问答批次的起始和最终概率 |
| `qa_ramp_start` | 0.60 | 开始过渡的进度，余下时间前半段线性调整，后半段保持最终概率 |
| `qa_focus_kinds` | 空 | 优先问答的 `kind` 值，用英文逗号分隔，忽略大小写 |
| `qa_focus_ratio` | 0.80 | 两类问答同时存在时，优先类的采样概率和验证权重，须在 0 与 1 之间 |
| `cache_dir` | `.cache` | 切词缓存根目录，实际文件在 `training/<指纹>/` 下 |
| `prompt` | 空 | 训练结束采样用的开头；留空自动挑 |
| `data_format` | `auto` | `auto` / `txt` / `jsonl`；auto 看扩展名和文件开头 |
| `q_field` | 空 | jsonl 里「问」的字段名；留空自动推断 |
| `a_field` | 空 | jsonl 里「答」的字段名；留空自动推断 |
| `eval_iters` | 50 | 固定评估样本的批数预算，样本少时不重复抽取 |
| `grad_accum` | 1 | 梯度累积：显存不够时用它凑等效 batch |
| `warmup_iters` | 0 | 学习率预热步数，长训练建议 1000–2000 |
| `lr_decay` | `cosine` | `cosine` 余弦退火 / `none` 恒定 |
| `min_lr_frac` | 0.1 | 退火终点 = `lr × 这个比例` |
| `grad_checkpoint` | `False` | 梯度检查点：省显存，慢约 20–30% |
| `save_every` | 0 | 0 = 只存最优；>0 = 额外每 N 步强制存档 |
| `keep_best_checkpoints` | 1 | 保留最近 N 个“验证变好”的 checkpoint；0 = 不保留，-1 = 不限制 |
| `keep_forced_checkpoints` | 1 | 保留最近 N 个强制保存的 checkpoint；0 = 不保留，-1 = 不限制 |
| `save_dtype` | `fp32` | 最佳模型导出精度，可选 `fp16` 或 `bf16`。续训断点始终保留训练精度 |
| `chat_mode` | `True` | `False` 用于纯续写，不添加角色标记 |
| `chat_temperature` | 0.8 | 对话采样温度，越大越发散 |
| `chat_top_k` | 40 | 只从概率最高的 K 个里采样；0 = 不截断 |
| `chat_repeat_penalty` | 1.0 | 对最近生成的 64 个字符施加重复惩罚，1 关闭，不惩罚提问中的字 |
| `chat_max_new` | 180 | 每轮生成 token 上限，包括可选思考、回答与控制符 |

`chat_*` 这几个是**对话参数**，训练时写进模型文件；网页对话和桥接服务加载模型时都按下面的
优先级取用（改 properties 不用重训就生效）：

```
显式参数  >  properties\train\<配置名>.properties  >  模型文件里存的  >  默认值
```

---

## 让 dlqq_llm 训得更久（可选）

`dlqq_llm` 现在直接在 `properties\train\dlqq_llm.properties` 上训练，想训得更久就改这个文件里的参数，
不需要另建配置：

| 参数 | 作用 |
|---|---|
| `max_iters` | 参数更新总次数。`batch_size × block_size × grad_accum` 是每步位置数上限，实际计分字符数见日志 |
| `grad_accum` | 显存不够时用梯度累积凑等效 batch |
| `warmup_iters` / `lr_decay` / `min_lr_frac` | 学习率预热 + 余弦退火，长训练必开 |
| `grad_checkpoint` | 梯度检查点，省显存（慢 20–30%） |
| `save_every` | 0 = 只存最优；>0 = 额外每 N 步强制存档，防止「验证损失一直没变好 → 一直不存盘」 |
| `keep_best_checkpoints` | 保留最近 N 个最优 checkpoint；0 = 不保留，-1 = 不限制 |
| `keep_forced_checkpoints` | 保留最近 N 个强制存档；0 = 不保留，-1 = 不限制 |

例如将 `max_iters` 从 150000 增至 180000，再点【继续训练】。学习率和采样比例按新总步数计算。
更换语料、词表、窗口、批量或采样设置后，请换一个模型名从零训练。

---

## 做一个小体积的考题 demo（dlqq_exam）

仓库体积有限（Gitee 单文件 50 MB）。`chat_demo` 是 30 条手写问答（13 KB），
跑通流程够用，但互动性弱；`dlqq_exam` 改用**考题库**当语料，同样体积下信息密度高得多。

两步：

```bat
REM 1) 准备考题语料：把 C-Eval / 高考 / 生物 合并成 res\dlqq_exam\dlqq_exam.jsonl
REM    （语料不进仓库，需自行下载并合并）

REM 2) 训练 + 聊天
REM    双击 .runtime\win\start.exe，在「训练」页选 dlqq_exam 开始训练
REM    在「对话」页选 dlqq_exam 进行对话
```

体积控制的关键是 `properties\train\dlqq_exam.properties` 里这几行：

```properties
# 权重存半精度，体积减半
save_dtype=fp16
# checkpoint 始终带优化器；分别限制最优存档和强制存档
keep_best_checkpoints=1
keep_forced_checkpoints=1
```

根目录 `model\dlqq_exam\` 只保留最佳权重，不含优化器；checkpoint 才用于续训。

按当前配置统计，4,562 条题目中有 4,478 条用于训练，84 条留出验证。题库发生变化时请以实际日志为准。

> **注明数据来源**。请标注题库来源（如魔搭上的 C-Eval、gaokao-benchmark）。
> 同题异答按同一问题分组。即便划分了验证集，也可能有高度相似的题目，不能用这批题宣称独立基准成绩。
> 另外 C-Eval 的许可是 CC BY-NC-SA 4.0（非商业），这份语料不要随仓库公开分发。

### 语料从哪来（全部走魔搭，国内直连）

| 数据集（魔搭仓库） | 规模 | 用途 |
|---|---|---|
| `philexohf/LLM-Pretrain-Data` | 约 24.6 GB / 49.6 亿 token | **预训练首选**：网页 55% + 新闻 27% + 维基 12% + 百科 6%，已清洗去重，txt 每行一篇 |
| `AI-ModelScope/chinese-fineweb-edu` | 约 290 GB | 只要网页语料时取子集 |
| `OmniData/C-Eval` | 1.5 MB | 52 学科选择题 |
| `opencompass/gaokao-benchmark` | 5.7 MB | 高考选择题 |
| `pandayi/Biology_subject_of_college_entrance_examination` | 0.2 MB | 高考生物（含解析） |
| `SHPDataGR/medical-exam-question-bank-json` | 35 MB | 医学考试题库 |
| `tongyi_dianjin/CFLUE` | 66 MB | 金融资格考试选择题 |

下载方式：

```bat
REM 考题：从魔搭自行下载 C-Eval / gaokao-benchmark / 高考生物，合并成一个 jsonl
REM       （直连魔搭，不需要 GitHub / HuggingFace / 登录）

REM 预训练文本：下载后清洗成 jsonl，放进训练配置指向的语料目录
```

下载和清洗都用本机的辅助脚本完成（不随仓库发布），用法见 AIRES.md。
产出的 jsonl 直接进语料目录，训练配置指向的就是那里，下完直接训即可。

### 预训练语料有多大？为什么默认只下 2 GB？

脚本支持 `--list` 查看各语料的总量（用法见 AIRES.md）：

```
mix      philexohf/LLM-Pretrain-Data
         可用 1 个文件，合计 12.72 GB
fineweb  AI-ModelScope/chinese-fineweb-edu
         可用 302 个文件，合计 311.44 GB
```

| 语料 | 总量 | 说明 |
|---|---|---|
| `mix`（train.txt） | **12.72 GB** ≈ 45 亿 token | 网页+新闻+维基+百科，一行一篇 |
| `fineweb` | **311 GB**（302 个 parquet 分片） | 教育向网页，按片下载 |

2 GB 是下载预算。`dlqq_llm` 一步最多使用 8,192 个位置，15 万步合计上限约 12.3 亿个位置。
提示、填充和未抽到的正文不会产生目标字符。增大下载量前，先检查问答质量、有效监督量和留出问题的表现。

真要全量就传 `--max-mb 0`（一直下到结束），或者用 `--max-mb 8000` 取 8 GB。

---

## 训练 GB 级大语料

### 如何把正文和问答一起训练

1. 逐批扫描语料。先按问题或正文的稳定散列划分训练与验证。同一问题的不同答案、同一条多轮记录的各次回答放在同一侧。只用训练侧统计字符表。
2. 缓存在 `.cache/training/<指纹>/`。`data.bin` 包含 16 位字符编号和 64 位样本索引，`meta.json` 记录分组、数量和字符表。首次训练需重建新版缓存，旧缓存不会作为新版样本读取。此后按指纹复用，训练时只读映射文件。
3. 正文连续学习下一个字符。问答只对本轮的可选思考、最终回答及相应边界计算损失。系统消息、历史、用户问题、助手角色和填充不计分。独立问答互不拼接。长回答分窗保留前文，每个目标只计分一次。
4. 各组分别洗牌，每轮取完再重排。问答在小范围内按长度组批，减少右侧填充。梯度累积和损失统计按实际计分字符数加权。

`dlqq_llm` 的前 60% 步数按 20% 的概率抽问答批次，接下来 20% 线性提高到 80%，最后 20% 保持在 80%。问答批次中有 80% 优先抽取 `BELLE`、`OpenQA`。这些值是批次概率，实际回答字符占比会随长度变化。只有一类语料时只使用这一类。

### 如何判断回答有没有改善

- 数据日志分别列出训练集和验证集中含独立思考标注的问答条数。「本次有效目标」统计本次启动后参与损失的 token 数。「回答目标」包含可选思考、回答和相应边界，续训后重新计数。
- 每次在同一批留出窗口上评估。存在问答时，`val` 按问答组的权重汇总回答损失，用它选最佳模型。正文损失单列。只有正文时按正文损失选择。
- 「错配损失差」在部分验证样本中交换当前问题，只比较最终回答前缀的损失。两边计分位置相同，排除历史、思考和结构标记。正值表示对应问题有助于预测回答。接近零时，模型可能只学会了常用句式。
- 在「对话」页用没见过的问题、换说法的同一问题和带指代的追问，检查是否答题、能否接上前文和主动结束。训练预览和验证损失无法代替这些检查。

### 加语料：往目录里丢文件就行

`data_path` 只接受**目录**（传文件会直接报错并打印迁移命令）。`dlqq_llm.properties` 指向：

```properties
data_path=res/dlqq_llm
```

同一目录支持多个文件，按文件名遍历，按记录区分正文和问答。

| 放进去的东西 | 怎么处理 |
|---|---|
| `*.jsonl` 的问答字段或 `messages` | 按独立问答或多轮对话建立索引 |
| `*.jsonl` 的 `text` | 按正文记录分组 |
| `*.txt` | 以正文分段学习续写 |
| 子目录 | 也会扫（跳过隐藏目录） |

新增/删除/改动文件后，缓存指纹会变，**下次训练自动重新切词**，不用手动删缓存。

扩充语料从魔搭下载（不需要 GitHub / HuggingFace / 登录），下载与清洗由本机的辅助脚本
完成，用法见 AIRES.md。常用的几种取法：

它会做长度过滤、中文占比过滤、按行去重，输出 `pretrain-mix-000.jsonl`、`pretrain-mix-001.jsonl`……
每个默认 200 MB，**已有文件绝不覆盖**（序号往后顺延）。下载时有进度条，
结束后会打印「语料目录现在共 N 个文件 / X GB」。下完直接双击 `.runtime\win\start.exe`，在「训练」页选 `dlqq_llm`。

---

## 训练一个写诗模型 dlqq_poem

`dlqq_poem` 使用 6 层、384 维字符模型，语料包括古诗、宋词和近现代诗。

语料里**只有诗词正文，没有「诗：」「词：」这类标注**，所以它写出来的就是诗本身，
不会把标注当内容复读。

### 1. 下语料

三个源（诗 43 MB、宋词 19 MB、近现代诗 57 MB）分别下载、清洗，由本机的辅助脚本完成，
用法见 AIRES.md。

| 源 | 仓库 | 大小 | 内容 |
|---|---|---|---|
| `shici` | `modelscope/chinese-poetry-collection` | 43.4 MB | 唐宋元明清诗 |
| `songci` | `peaceminuczy/songci` | 18.7 MB | 宋词 |
| `modern` | `Iess/chinese_modern_poetry`（国内镜像 hf-mirror.com） | 56.6 MB | 近现代诗（中国诗人 + 外国诗中译） |

都会下载到 `res\dlqq_poem\`，输出 `shici-000.jsonl`、`songci-000.jsonl`、`modern-000.jsonl`，
已有文件不覆盖、进度条、按句号断行排版。

> 旧版本生成的语料每首带「诗：」「词：」前缀。脚本会检测这种文件并**停下提醒你删掉**
> （`del res\dlqq_poem\*.jsonl`），否则新旧混在一起会把标注学进去。

### 2. 训练

```bat
REM 双击 .runtime\win\start.exe，在「训练」页选 dlqq_poem
```

配置在 `properties\train\dlqq_poem.properties`，是按实际语料调过的：

| 项 | 值 | 依据 |
|---|---|---|
| 结构 | 6 层 384 维 | 字符级模型 |
| `block_size` | 256 | 每个续写窗口的最大长度 |
| `batch_size` | 32 | 每步最多 8,192 个位置 |
| `max_iters` | 15000 | 约 1.23 亿个位置 |
| `max_vocab` | 7000 | 从训练侧统计 |
| `chat_mode` | `false` | 按输入续写，省略角色提示 |

根目录导出验证最佳模型（fp16），每 2,000 步另存续训断点。

### 3. 让它写

语料是纯正文，所以对话就是**给它一个开头，它往下写**：

```bat
REM 双击 .runtime\win\start.exe，在「对话」页选 dlqq_poem
```

```
你  > 春
它  > 风暖鸟声碎，日高花影重。
      ...
```

- 输入一两个字 → 以它起句；
- 输入一句诗 → 接着往下续；
- 直接输入一段现代诗的句子 → 按现代诗的断行风格续写。

`code\chat\chat.py` 会读取模型配置里的 `chat_mode=false`，直接按输入文本续写。

采样参数也放在 `properties\train\dlqq_poem.properties` 里，改完**不用重训**就生效：

```properties
chat_mode=false
# 续写允许更多采样变化
chat_temperature=1.0
# 0 = 不截断，从全词表采样
chat_top_k=0
chat_repeat_penalty=1.0
chat_max_new=160
```

WebUI 的「对话」页和「服务」页加载这个模型时都会读这些值；
临时想改，直接在 properties 里改同名项，重新开始一次对话或重开服务即可生效。

---

## 运行模式与显存

训练启动后，日志显示设备和所选精度。环境页列出检测到的加速器。

`code\core\device_utils.py` 按以下顺序选择设备。

```text
cuda（NVIDIA CUDA 或 AMD ROCm）
  → xpu（Intel）
  → mps（Apple）
  → npu（Ascend）
  → hpu（Habana）
  → xla（TPU）
  → mtia
  → cpu
```

CUDA 和 XPU 在后端支持 bf16 时开启混合精度。其他设备或不支持时使用 fp32。没有可用加速器时回退 CPU。

显存紧张时，先把 `batch_size` 减半、`grad_accum` 加倍。例如 `dlqq_llm` 可尝试 8 和 2，保留 512 字窗口和每步 16 个样本。仍然超出时可以打开 `grad_checkpoint` 省显存。改变批量或结构后，请从零训练。

---

## 缓存管理

从 `v0.1.1-alpha.1` 起，WebUI 首次启动会整理现有 `.cache`，并把目录格式版本写入
`.cache/version.json`（schema 2）。建议先退出旧版，备份重要数据，升级后避免两个版本共用此目录。
原来的会话 JSON 转换成功后保留在 `backups/legacy/`，无法解析的旧会话留在原处。
已有训练缓存按原指纹移动。训练时会核对切词参数、语料指纹和二进制长度，匹配后直接复用。
跨工程的「数据迁移」支持当前分目录布局和 0.1.0 系列平铺布局，旧版会话在目标端拆分保存。

| `.cache` 下的目录 | 内容 |
|---|---|
| `config/`、`workspaces/` | API、MCP、QQ、RAG 和清理策略、配置备份、Agent 与 QQ 工作区注册表 |
| `sessions/` | 对话在 `chat/<id>/`，Agent 和 QQ 分别在 `agent/<工作区 ID>/<id>/`、`qq/<工作区 ID>/<id>/`。每个会话分开保存元数据、历史、上下文、队列、附件和导入媒体。尚未保存的附件暂存在 `drafts/<id>/` |
| `runtime/agent/`、`backups/` | 中断恢复数据和历史备份 |
| `training/<指纹>/` | 可重建的 `data.bin` 和 `meta.json`。自定义 `cache_dir` 时在指定目录下沿用相同结构 |
| `detection/`、`logs/`、`temp/` | 检测结果、分类日志和临时文件。CLI 调用与 QQ 的实时日志仍保存在内存中 |

「缓存管理」只统计本安装目录的 `.cache`。可以按指纹清理训练数据，或保存策略后按预览清理。
训练缓存的保留天数和容量上限默认均为 0（不限），超出上限时优先清理最久未用的组。
训练、环境、服务、对话、签名日志每类默认保留最近 20 份，临时文件默认保留 7 天。
**启动时自动清理默认关闭**，启用后仅按策略处理上述三类。检测结果需手动清理。
WebUI 训练期间暂停清理训练缓存。单独在命令行启动训练时，请避免同时清理对应缓存。

手动清理需要确认文件数和预计释放空间。缓存管理不会删除会话、附件、配置、工作区、
恢复数据和备份。完整性检查会列出不成对的训练文件、草稿、缺少会话信息的媒体目录和未迁移旧会话。
**请勿直接删除整个 `.cache` 目录。**
### 跨工程数据迁移

1. 退出来源工程的 WebUI，停止当前训练、环境安装、桥接服务和 QQ 机器人，等待正在进行的对话结束。
2. 在目标工程的「数据迁移」中选中含 `.cache` 的来源根目录，点击「扫描」。当前布局需要应用版本和
   `.cache/version.json`（schema 2）。0.1.0 支持按版本或旧版缓存特征识别，也可选择本工程 `.ai_res/temp/` 下的独立备份目录。
3. 勾选要迁入的分类。可批量设置方式和冲突规则，再对单项调整。默认复制并跳过冲突。
4. 点击「预览迁移」，核对来源、工作区路径、冲突数量和删除范围，按提示输入确认词。
   迁移完成后查看分类结果，等后端重启再刷新。迁移重启会跳过自动清理。

| 选项 | 对来源和目标的影响 |
|---|---|
| 复制 | 迁入数据并保留来源 |
| 移动 | 目标写入完成后清理已迁入的源文件，更新对应会话和工作区登记 |
| 跳过 / 覆盖 | 同名时保留目标 / 用来源替换目标。会话按 ID 整组判断，训练缓存按指纹成对判断 |
| 保留失败或跳过的文件 | 移动的默认选项，未迁入的数据留在来源 |
| 删除失败或跳过的文件 | 仅在移动时可选。明确输入“删除”后，复制失败或因冲突跳过的文件也会尝试从来源删除，可能丢失唯一副本。锁定或已变化的文件保留并报告 |

旧版平铺在 `properties/` 的文件迁入 `properties/train/`。已分类的训练和微调配置分别迁入同名子目录，两个目录允许使用相同的文件名。外部底座和语料路径需在目标机器上重新核对。

模型、语料、properties、对话、Agent、QQ、缓存和配置可独立勾选。会话携带历史、上下文、队列、附件、
媒体与中断恢复文件。非默认 Agent 工作区只迁移登记和会话，保留原路径与名称。
默认工作区映射到目标的当前默认目录，新安装使用 `.runtime/<平台>/default_workspace`。QQ 从工作区登记读取根目录，旧版使用
`.cache/qq_workspaces.json`。共用根目录时不处理其中的文件。默认工作区和 QQ 的实际文件可独立选择迁移方式。
QQ 文件迁移要求来源有 `.dlqq-qqbot` 标记，非空目标也须是有效的 QQ 根工作区。

缓存可选训练缓存、历史日志和检测结果。训练指纹原样迁入，语料路径变化时可能需要重新切词。
配置包括 API、CLI、Ollama、MCP、QQ、RAG 和缓存策略。临时文件、草稿、备份和重启状态不迁移。
「.dlqq 本地数据」默认不勾选。它按原相对位置迁移 `.dlqq/`、旧版 `.runtime/.dlqq/` 和当前平台的 `.runtime/<平台>/.dlqq/`，跳过 `.lock` 和 `.lck` 文件。这里可能含有私有设置和运行数据，请先退出相关程序并核对来源和目标。
覆盖前在目标 `.cache/backups/migration/` 备份受影响的数据，模型、语料和缓存除外。
迁移按文件组提交，中断时已写入的组可能保留。目标备份无法恢复被删除的源文件，移动前请另行备份重要数据。


## 目录结构
```
script\                 源码构建脚本（构建入口、运行时、发行包）
  compile_start\        编译 Windows 启动器或生成 Linux 启动脚本，复制图标
  make_runtime\         重建项目 Python、锁定依赖、生成许可清单、离线验证工作流
  make_release\         发行预检、精简运行环境和打包脚本、安装模板
.env\                   只读的上游环境样本（bin\python、bin\java、bin\mingw64、zip）
.runtime\               本地运行时与构建产物（不进版本库）
  win\                  Windows 运行时
    start.exe           开发版托盘入口，用 python\python.exe 启动 code\webui.py
    logo.ico logo.png   托盘图标与站点图标
    python\             项目 Python、WebUI 与 MCP 蓝牙依赖、WebUI 的 Python 许可清单
    LICENSE  THIRD-PARTY-NOTICES.txt  licenses\   MCP 服务器及其依赖的许可材料
    java\ libs\ dlqq_mcp_server.jar   内置 MCP 服务器运行时
    mingw64\            Windows 启动器编译工具链
    default_workspace\  Agent 默认工作区
    qqbot\              QQ 默认根工作区
  linux\                Linux 运行时、启动脚本和图标，完整包还包括内置 MCP
    start.sh            托盘入口，使用项目 Python 启动 WebUI
    logo.ico logo.png   站点和托盘图标
  mac\                  macOS 运行时预留目录
licenses\               随包第三方许可证文本，以及未随包分发的参考实现许可证
.release\               发行包输出（bin / zip / exe / deb / .iss_files，不进版本库）
code\                   Python 后端，按功能分包
  webui.py              启动器调用的 WebUI 入口
  config\version.json   项目名和版本号
  web\                  HTTP 服务、API 路由、共享状态、子进程、日志和版权信息
  core\                 工程路径、配置读写、缓存布局、设备检测和依赖安装
  local_model\          字符级 GPT-2、对话模板和权重签名
  training\             从零训练、语料索引、断点和训练页（train.py）
  finetuning\           本地 HF / Ollama 底座、微调和微调页（finetune.py）
  chat\                 对话页、上下文、字符模型对话与常驻进程（chat_worker.py）
  agent\                Agent 轮次、历史注入、模型路由和工具执行
  qq\                   QQ 机器人协议、消息处理和工作区
  llm\                  LangChain 模型与消息、LangGraph 轮次图、上下文压缩和检查点
  providers\            OpenAI 兼容 API、Ollama、CLI 客户端及 CLI 日志
  tools\                内置工具、MCP 客户端、权限和工具检索
  rag\                  RAGFlow 连接、检索工作流和提示模板
  bridge\               OpenAI 兼容桥接服务（http_server.py）和上游转发
  storage\              会话、附件、DSH 导入、缓存管理和数据迁移
web\                    前端页面（由 webui.py 托管）
  index.html            十六个标签页的页面结构、首次绘制主题和资源加载顺序
  assert\               项目自有前端资源
    js\
      app\              启动、页签、全局状态、主题、控件绑定与 SSE 事件
      shared\           共享会话列表、输入区、附件、Markdown、消息操作和用量统计
      chat\             普通对话的模型切换、消息显示与发送
      agent\            Agent 轮次、时间线、排队与插话、工具选择及结果展示
      qq\               QQ 机器人配置、工作区、会话、消息历史、模型和日志
      providers\        API 与 CLI 模型设置、模型选择器、思考等级及 CLI 日志
      tools\            MCP 配置、工作区权限与 RAGFlow 检索
      training\         从零训练、微调和共用日志回放
      storage\          缓存管理与跨工程数据迁移
      system\           环境、配置、桥接服务、权重签名和版权鸣谢
    css\
      base\             全局布局、控件、弹窗、状态提示与主题
      conversation\     对话、Agent、QQ、输入区、Markdown 和窄屏布局
      pages\            训练与微调、模型、桥接、系统、缓存、迁移和 RAG 页面样式
  libs\                 本地第三方前端库：xterm.js / marked / DOMPurify / KaTeX
properties\train\       四个训练配置
properties\finetune\    微调配置，含 local_lora.properties
res\                    语料目录（不进版本库）
model\                  训练产物（model\<名字>\ 标准 HF 目录 + checkpoint-<step>\ + .sha256）
                        字符模型含 config.json / model.safetensors / chars.json / meta.json
  finetune\             单独导出的完整模型或 LoRA 适配器
.cache\                 训练缓存/日志/配置备份/MCP 与 API 配置、工作区注册表、会话、输入区附件、DSH 导入媒体、Agent 运行时 checkpoint（目录纳入版本控制，内容忽略）
.ai_res\                AI 临时目录（不进版本库，不参与训练）
THIRD-PARTY-NOTICES.txt  WebUI 的版权声明、设计和协议参考及 MCP 独立许可指引
licenses\               WebUI 依赖的许可文本和源代码说明
```

- 程序通过 `code\webui.py` 定位工程根目录。移动整个工程时保留目录结构即可。
- 模型 id = 目录名：`model\chat_demo\` 的 id 就是 `chat_demo`。
- 续训目录 `model\<名字>\checkpoint-<step>\` 包含 `config.json`、`model.safetensors`、`chars.json`、
  `meta.json`、`optimizer.pt`、`scheduler.pt`、`rng_state.pth` 和 `trainer_state.json`。同名冲突时加后缀。

## 常见问题

**Q：双击后没有窗口，也没有托盘图标？**

Linux 下先查看是否有端口提示，再检查桌面面板的 AppIndicator 支持。GNOME 用户可在「扩展」中检查
AppIndicator 扩展是否已启用。首次启动时若无法连接托盘，程序会提示并退出，避免留下无法操作的后台服务。

`start.exe` 是托盘程序，不会打开命令行窗口。先检查是否有置顶的端口输入窗口，再看右下角通知区域。
等待选择端口时还没有启动后端，也不会生成新的启动日志。若后端启动失败，请按报错中的路径查看
`.cache\logs\launcher\launcher-<文件标识>.log`。

**Q：提示「运行环境缺少依赖」怎么办？**

到 WebUI 的「环境」页点【检测环境】，再点【安装 / 更新训练依赖】。依赖会安装到项目内置 Python，
不需要也不应该去 PATH 上找另一个 Python。

**Q：重建 `.runtime\win\python` 后训练报缺少依赖？**

默认重建只安装随包依赖。回到「环境」页重新安装训练依赖即可。下次在相同 Python 版本上重建时可加 `-PreserveInstalled`。

**Q：在 IDE 的「运行」按钮里跑，报「读不到键盘输入」？**

那种方式没有可交互的终端，`input()` 直接拿到 EOF，所以没法选编号。两个办法：

1. **双击** `.runtime\win\start.exe`，在「训练」页选 `dlqq_exam`，正常答题；
2. 在 IDE 里直接运行 `code\webui.py` 时，如果端口被占用，没有终端可输入新端口；
   改用 `.runtime\win\start.exe` 启动，或先释放端口。

**Q：训练完想换语料重训，模型名会冲突吗？**

会。【从零训练】保存最佳模型时会替换同名目录的推理文件。保留已有结果时，先改配置中的 `model` 名称。

**Q：想训练但不想用 `chat_demo`？**

在 `res\` 下准备语料目录，在「训练」页修改语料路径与模型名称，点「另存为」。对应的两项配置如下。

```properties
# properties\train\my_corpus.properties
data_path=res/my_corpus
model=我的模型
```

**`data_path` 只接受目录**。训练会递归扫描 `.txt`、`.jsonl`、`.ndjson` 和 `.json`。自动模式按扩展名和文件开头判断格式，自动查找问答字段。`{"text": ...}` 这类单字段记录按纯文本处理。

**Q：想调整一项参数并保留原配置？**

在「训练」页修改目标参数和 `model`，点「另存为」并使用新的配置名，这样可以同时保留原配置和原模型。

**Q：模型训练很久还是只会复读？**

先看日志里有没有问答窗口和回答目标。若 `train` 一直下降、`val` 转差，可能已经过拟合，先用验证最佳模型检查新问题。
若错配损失差长期接近零，检查语料中问题和回答是否对应、回答是否大量重复。若只有采样时循环，再小幅提高 `chat_repeat_penalty`。

**Q：能用 CPU 训练吗？**

能。CPU 使用 fp32，速度较慢，建议先用 `chat_demo` 跑通流程。

**Q：怎么确认权重文件没被改过、没传坏？**

双击 `WebUI「签名」页的【校验签名】`：它扫描 `model\` 下所有标准模型目录，重算权重文件的 SHA-256，
和旁边的 `<权重文件>.sha256` 比对，四个都 PASS 才算没问题。训练完、或把权重传到模型仓库
之前跑一次。签名用 `WebUI「签名」页的【计算签名】` 重新生成（改过权重后必须重新生成）。

---

## 把模型接进 DSH
在「服务」标签里：

1. 在「环境」页确认项目 Python 检测通过；「服务」页不再按配置区分解释器，也不需要“全部配置”检测；
   勾选“启动服务时检测”时，启动前会自动补一次检测；
2. 填端口（默认 49128），点【启动服务】；
3. 页面显示 `http://127.0.0.1:49128/v1`，把这个地址填进 DSH 的模型提供方设置；
4. 之后每次请求的问答都会实时出现在页面下方的「会话记录」里（来自服务进程输出的
   `@@EV@@` 事件），排错时不用再翻控制台；
5. 点【停止】关闭服务；右键托盘图标退出时它也会一起退出。

服务本身是 OpenAI 兼容的：`/v1/models`、`/v1/chat/completions`（支持 `stream`）
和 `/v1/embeddings`（API 的 embedding 模型）。本地模型在 `stream=true` 时逐字生成并发送；
API 模型直接代理上游 SSE 和 embeddings。服务页的模型清单按 API / CLI 检测结果区分
对话 / 嵌入，embedding 请求会写「向量」日志，显示模型、条数、维度、耗时，并把完整向量
放在可折叠详情里（批量请求只展示第 1 条完整向量），不会把完整高维向量塞进会话气泡。
模型清单来自 `properties\train\` 里能对上标准模型目录的配置（不再扫描旧 `.pt` 文件），谁被调用才加载谁；
对话参数也读同一份配置。已检测到的 Codex CLI 模型也会出现在服务页，桥接服务会把
`cli:<提供方>/<模型>` 加入 `/v1/models`，并通过 Codex CLI 回答；CLI 只返回最终文本，
不支持工具调用，`stream=true` 时会在完成后一次性发送回答。

### Ollama 作为 API 配置

Ollama 已合并到 OpenAI 兼容 API，不再使用单独的 `ollama/` 模型 id：

```text
名称        Ollama
Base URL    http://127.0.0.1:11434/v1
Key 环境变量 （留空）
```

WebUI 启动检测时会请求 `http://127.0.0.1:11434/v1/models`，再通过 Ollama 的 `/api/show`
补齐模型类型、工具和思考能力。模型显示成：

```text
Ollama/qwen3.5:4b（API）
Ollama/bge-m3:latest（API · 嵌入）
```

嵌入模型只出现在服务页，不会出现在 Chat / Agent。

### 接入 MCP / Agent（可选）

「MCP」页预置两条独立的 dlqq-mcp 连接。两条预设都使用 JSON 工具结果。

| 名称 | 传输 | 默认状态 | 连接方式 |
|---|---|---|---|
| `dlqq-mcp` | STDIO | 启用，无内置 MCP 的 Debian 包除外 | WebUI 用随包 Java 启动 `dlqq_mcp_server.jar -json`，禁用时关闭子进程 |
| `dlqq-mcp-http` | HTTP | 禁用 | 连接独立运行的 `http://127.0.0.1:49129/mcp`，禁用时仅断开客户端 |

服务器名称旁的【已启用 / 已禁用】开关对已保存的配置立即生效，不会提交表单中尚未保存的改动。
新配置初始禁用。禁用后，WebUI 跳过检测和重连，对话、Agent、QQ 和权限查询也不会再连接该服务器。
Agent 会话内的工具勾选会保留。两条预设同时启用时，工作区权限查询优先使用 STDIO。
STDIO 配置中的 `${runtime}` 在启动时展开成当前平台的运行时目录，例如 `.runtime/win`。
内置预设按平台选择 `java/bin/java.exe` 或 `java/bin/java`，保留自定义命令和启用状态。

Debian 完整包的主 JAR、`libs/`、Java 和许可文件始终位于 `/opt/dlw/.runtime/linux/`。
STDIO 子进程和【复制启动命令】生成的 HTTP 命令都将 `DLQQ_MCP_DATA_ROOT` 设为个人目录下
`.runtime/linux` 的绝对路径。支持该变量的服务端将 `.dlqq/` 和默认 `default_workspace/` 放在这里，
显式指定的工作区优先。`--without-mcp` 版本禁用内置 STDIO 预设并隐藏内置服务启动命令，仍可配置外部服务。

要使用 HTTP，选择 `dlqq-mcp-http`。已有服务时填写实际地址，点击【保存】后启用。
如果要单独运行随包服务，可在默认地址下点击【复制启动命令】。Windows 在 WebUI 根目录的 PowerShell 中运行的示例如下。

```powershell
.\.runtime\win\java\bin\java.exe "-Dfile.encoding=UTF-8" -jar .\.runtime\win\dlqq_mcp_server.jar --transport http --host 127.0.0.1 --port 49129 --path /mcp -json
```

JSON 输出由服务器启动参数 `-json` 控制。客户端无法改变已运行服务的输出模式。
HTTP 服务可供多个 WebUI 实例共用，WebUI 不会启动、重启或关闭它。第三方服务器按各自说明配置。

对话、Agent 和 QQ 会话共用工具结果展示。WebUI 根据服务器握手信息和 MCP 返回的
`structuredContent` 自动识别 dlqq 的 JSON 结果，无需勾选格式。当前 145 个工具都有
中文标题。可展开查看带行号的文件、目录树、搜索命中、修改前后差异、构建步骤、输出日志、
设备列表、权限和错误详情，也可查看和复制原始 JSON。dlqq 返回的普通文本、旧会话里的
文本和第三方工具的输出均按原文显示，即使文本看起来像 JSON。

模型收到紧凑 JSON，保留原始字段名、状态码、数值类型和层次结构。中文标题和界面排版只用于展示。
对话页仍只开放原有的联网搜索和抓取工具。单次联网 JSON 结果超过 12,000 字符时，模型收到标有
`data.truncated` 的精简 JSON，界面仍保留完整结果。Agent 和 QQ 沿用各自的权限与工具选择。

配置保存在 `.cache\config\mcp\servers.json`。对已启用的服务器，点【连接并获取工具】可验证连接。
未保存的配置只预览工具列表，不会替换正在使用的服务器目录。
启动时只检测已启用的服务器，结果写入 `.cache\detection\mcp.json`，也可点【检测已启用】。
WebUI 监测 STDIO 子进程，每 2 秒通过 `tools/list` 检查空闲的 HTTP 连接并更新工具目录。
HTTP 服务暂未启动或运行中断线时，WebUI 自动向原地址重新握手。失败后从 500 ms 开始退避，
最长每 30 秒重试一次，恢复后重置计时。每次断线都会重连，也可点【重连】立即尝试。
重连成功或收到 `notifications/tools/list_changed` 后，MCP 页与 Agent 工具列表同步刷新。
新增工具默认勾选，已移除工具从勾选中清理。
工具目录在 Agent 运行中发生变化时，后端会在下一个模型步骤前立即注入
“工具新增/移除/当前工具”上下文，并同步当前步骤的 `tools` 声明：新增工具自动启用，
移除工具不再声明；不会等到下一次用户会话才更新。已发出的非幂等工具不会自动重放。

### 接入 RAGFlow（可选）

「RAG」页用于连接本地或远程 RAGFlow 的 HTTP API，内部再分三个页签：

- **配置**：服务地址、端口、API Key 环境变量名、超时、返回片段数、知识库和检索测试；
- **工作流**：简单问题直接检索；复杂/模糊问题才查询改写；随后把问题拆成多个
  短查询（例如把“五险一金”拆成社会保险、住房公积金、医疗保险等）分别检索并合并去重。
  检索后做证据判定，不足时降低阈值、扩大候选并重试，达到轮数上限后回退直搜并标注低置信；
  证据足够后才做可选的大模型复核。可调整最低相似度、最多拆分查询数、最多检索轮数和思考等级；
- **日志**：查看配置页和 Agent 每次大模型检索的具体流程（分类、查询拆分、改写、每个查询的命中数、
  相似度过滤、重试调整、回退、复核结果、耗时和错误）。

连接和检索步骤：

- 填写服务地址和端口（默认 `9380`），以及 RAGFlow 右上角头像 → **User settings → API**
  中生成的 API Key 对应的**环境变量名**，默认 `RAGFLOW_API_KEY`；
- API Key 只从 WebUI 进程的环境变量读取，不写进页面输入框或配置文件。例如先设置：
  `$env:RAGFLOW_API_KEY = "ragflow-..."`，再重启 WebUI；使用 `setx` 设置系统环境变量时也需要重启；
- 点【测试连接 / 拉取知识库】后列出当前账号可访问的知识库，可 Ctrl/Cmd 多选；
  检索请求超时默认 30 秒，RAGFlow 冷启动或候选较多时会自动放宽到 60 秒并重试一次；
- 输入测试问题可以调用 `/api/v1/retrieval` 查看命中片段，只用于验证连接，不写入对话历史；
- 检索面板还可以选择一个 API 或 CLI 大模型，点【大模型检索】：按「工作流」页执行分类分支、
  查询改写/拆分、多查询检索、证据判定、重试循环和可选复核；模型只负责改写/拆分/复核，
  不生成回答，也不会写入会话；这个模型选择会保存到配置，Agent 的内置
  `ragflow_llm_search` 工具也使用同一个模型；CLI 模型通过本机 Codex 适配器执行；
- 大模型检索同时使用原问题和模型改写查询检索，按最低相似度过滤，再让模型复核
  片段主题并优先排列复核选中的片段；复核不会丢弃原始召回，默认在复核未选中任何片段时
  回退原始召回（工作流里可关闭回退进入严格模式）。最高相似度不足或没有相关片段时
  明确提示“没有找到足够相关的片段”，不会把泛化章节当成答案；最低相似度默认 0.3，
  可在工作流里调整；
- 配置只保存地址、端口、环境变量名、超时、片段数、默认知识库、检索大模型和
  工作流到 `.cache\config\rag\ragflow.json`，不保存 API Key 本身。

RAG 页现在分为配置、工作流和日志三部分；RAGFlow 服务地址、API Key 权限和知识库本身
需要在 RAGFlow 侧配置好。WebUI 启动时会显示逐项检测进度（Python、RAGFlow、MCP、API 模型、CLI 环境和模型，以及恢复上次页签并等待页面历史加载），
遮罩上的【跳过检测】会立即进入界面，不再等待后续检测项；
RAGFlow 检测完成后会把知识库名称显示在环境页，并同步填充 RAG 页的知识库列表。之后可以在 RAG 页
点【测试连接 / 拉取知识库】手动重新检测；环境页的【检测环境】不会重复探测 RAGFlow。若知识库能列出来但检索报 `Network is unreachable` / `Errno 101`，
说明 RAGFlow 服务端在访问自己的 embedding / rerank 模型或外网时失败，应先检查 RAGFlow 的
模型提供商配置、模型是否已下载，以及 Docker 容器到模型地址的网络连通性，而不是本项目连接。

### 接入 QQ 机器人（可选）

「QQ」页用于把本机 Agent 接到 QQ 官方机器人。页面分为「配置 / 会话 / 日志」三个选项卡：配置页放启动/停止、默认模型、根工作区和凭据变量；会话页放工作区树、当前会话和聊天；日志页显示运行日志。

1. 在 QQ 开放平台创建机器人，取得 AppID / AppSecret，并在启动 WebUI 前设置环境变量，
   例如 `QQ_BOT_APP_ID` / `QQ_BOT_APP_SECRET`；页面只保存变量名，不保存 Secret；
2. 在 QQ 页点【启动QQ】。新安装的根工作区默认为 `.runtime/<平台>/qqbot`，路径只读。点【浏览工作区目录】打开目录选择器，在机器人空闲时选择目标目录。
   弹窗先选择「迁移文件 / 不迁移文件」。不迁移只切换路径。选择迁移后，再选择「覆盖冲突文件 / 跳过冲突文件」以及「保留旧工作区 / 不保留旧工作区」。
   选择不保留时，还可以选择「保留失败的文件 / 删除失败的文件」，决定覆盖失败或被跳过的文件是否留在旧目录。
   默认不迁移文件、保留旧工作区、保留移动失败的文件。不保留旧工作区时，复制成功后删除旧目录，删不掉的旧文件保持原样。
   目标不是已有 QQ 根工作区时，必须勾选「强制迁移」，迁移后会在目标目录写入 `.dlqq-qqbot` 标记。取消选择会保留当前目录。
3. QQ 私聊消息和群聊消息会进入本机 Agent，使用与 Agent 页相同的内置工具和已启用 MCP 工具，
   机器人按 `/show` 设置通过 QQ 官方 API 发回回复。群聊需要 @ 才触发时可使用 `/reply at`。
4. 首次收到群聊或私聊消息时，自动创建 `<根工作区>/<群 ID 或用户 ID>`。树上显示群名或私聊昵称，可点铅笔补充或覆盖显示名；目录始终保留 ID。群内成员共享该群的当前会话，各私聊独立。点击会话可在只读 Agent 视图查看气泡、Markdown 回答和已记录的工具步骤，【设为当前会话】决定机器人下次回复时使用的上下文。QQ 页左侧的「工作区与会话」栏和 Agent 页一样支持收起/展开、拖动调整宽度，收起状态会记住。

工作区路径按 `<路径>（QQ 群名或私聊昵称）` 显示。机器人启动或运行时打开 QQ 页，会按已有工作区 ID 在后台查询群和用户资料。收到新消息时立即采用事件中的名称；缺少名称则排队查询资料。名称变化实时推送到当前页面，本地别名仅影响标题。查询失败时保留上次名称，原因见 QQ 日志。群资料接口需要平台白名单权限，私聊用户资料查询需要好友关系。

在群聊或私聊说“把工作区里的 `报告.pdf` 发给我”，机器人可调用内置工具 `qq_send_file`，把附件回复到这条消息所在的聊天。也可以让机器人先用 MCP 工具生成文件，再发送生成的文件。工具接受当前工作区内的文件路径，支持非空文件，最大 100 MiB，达到 5 MiB 时自动分片上传。QQ 确认发送后，工具步骤会显示文件名和消息 ID。

每个 QQ 回合还会注册 `qq_send_reply` 工具，用于主动向当前群聊或私聊发送文本；`/show simple` 下自动最终回答不发送，只发送该工具主动发出的消息。

QQ 页实时显示模型返回的思考摘要、进度、工具调用和回答。点击轮次标题可展开默认折叠的思考和工具步骤。同一次调用从准备到返回结果只占一张卡片，重复调用同名工具会分别保留。刷新页面或切回会话时会补齐当前进度。

Agent 和 QQ 会向 Codex CLI 请求公开思考摘要。思考等级控制推理强度，能看到的摘要取决于模型实际返回的内容。完成后，如果本轮没有摘要，QQ 页会提示「Codex 未返回思考摘要」。若每次调用都上报推理 Token 数，轮次标题还会显示合计。缺少摘要时仍可能消耗推理 Token。

底部状态栏显示上下文占用、本轮和会话的缓存命中率及输入输出 Token。本轮缺少统计时留空或显示「—」。上下文注入和压缩复用 Agent 步骤卡片。向上滚动或点击「加载更早消息」可按轮次补齐历史，右侧轨道可快速跳转。QQ 聊天默认只接收最终回复和附件，开启全部回复后也会收到进度回复。`/show think` 控制发到 QQ 的思考和工具消息，WebUI 时间线独立显示。发送到 QQ 的文本优先使用 Markdown，接口报错时自动回退为纯文本。

**控制收到哪些回复**。发送 `/show reply all` 后，Codex CLI 每生成一条完整的进度说明或回答，机器人就单独发到 QQ。即使隐藏工具详情，工具调用前的回复也会立即发出。流式 API 的文字片段会合并成一段再发送。`/show reply final` 只自动发送最终回答，`/show simple` 由模型通过 `qq_send_reply` 主动发言。

**在回答过程中插话**。新消息仍按当前会话的 `/reply` 模式判断。群聊使用 `/reply at` 时，普通消息先存入历史，@机器人或 @全体成员时连同历史一起提交。使用 `/reply all 3` 时，第三条消息触发整组提交，@ 可以提前触发。`off` 忽略普通消息，`read` 只记录。群聊全量接收需要 QQ 开放平台为机器人开启接收所有消息的权限。

在 **QQ → 会话** 右下角点击 **未注入历史会话**，可查看当前会话尚未进入模型上下文的消息。数字按收到的消息逐条统计，列表显示接收时间、发言人、正文、引用和图片数量。批量插话在注入前被停止时，列表仍会逐条显示消息。查看列表不会触发回答，也不会清空消息。

- 未达到 `/reply` 条件时，消息照常显示为用户气泡。无论机器人正在回答还是已结束，都不会因此发起对话或插话。待触发历史沿用 `/history` 的条数和字节限制。
- 达到条件时，空闲会话正常开始新一轮。运行中的会话先在列表显示「等待插话注入」，Agent 在步骤边界接收后，消息移出列表并在时间线右侧显示「插话已注入」。
- 本轮结束或被停止时，尚未注入的消息以普通用户气泡显示，等待下次触发。进入收尾阶段后收到的新消息按新一轮规则处理。切换会话时只显示所选会话的消息。

以 `/` 开头的指令在模型运行期间也会处理。发送 `/stop` 或 `/停止` 无需 @，会停止当前会话的回答，已发送的进度不会重发。尚未注入的插话保留到下次触发模型时处理。

QQ 页顶部的「新会话默认模型」是下拉按钮；模型名称过长时可以横向滚动。模型菜单按页展示，并支持搜索。会话栏的「可选模型」可以为当前会话限定可切换的模型范围；模型列表和指令列表中的按钮可以直接点击，指令会填入聊天输入框，确认发送后生效。左侧工作区下的会话列表可以单独收起或展开。

QQ 机器人支持以下会话指令；带按钮的列表可以直接点选：

- `/model [编号|名称]`：查看分页模型列表并切换本会话模型；`/model list <页>` 翻页。
- `/model thinking [等级]`：查看或设置当前模型思考等级。
- `/permission` 查看当前工作区权限，也可用 `/perm` 或 `/权限`。单发 `/permission resource`、`/permission operation` 可查看对应等级和快捷按钮。生成回答期间也可切换权限，变更对后续工具调用生效，已经执行的操作不会撤销。
- `/permission resource readonly` 只修改资源权限，支持 `chat`、`readonly`、`workspace`、`approval`、`highrisk`、`full`。
- `/permission operation approval` 只修改操作权限，可选等级与资源权限相同，但没有 `workspace`。也可用 `/permission readonly approval` 依次设置两项。
- `/reply off|read|at|all [条数]`：切换本会话回复模式。
  - `off`：忽略普通消息（指令仍可处理）；
  - `read`：只接收并保存历史，不调用模型；
  - `at`：只有 @机器人 或 @全体成员 时，把历史和当前消息一起发送给模型；
  - `all [条数]`：达到条数立即发送；@ 消息立即发送并忽略阈值。
- `/history <最大条数> <最大内容长度Byte>`：限制每会话保存的历史消息条数和内容长度；先按条数截断，超过长度再减少条数，最少保留一条。
- `/show simple|reply <all/final>|tools <error/noerror>|think|all`：控制发送到 QQ 的内容。`simple` 只允许模型通过 `qq_send_reply` 工具主动发送；`reply` 控制只发最终回答还是所有回答；`tools` 显示工具过程并可选择是否显示工具错误；`think` 追加思考和工具过程；`all` 再追加上下文注入。会中断会话的报错始终发送。
- `/session [编号|new]`：查看或切换会话。
- `/stop`：停止当前回答。
- `/help`：查看全部指令。

群里的 `@全体成员` 与 `@机器人` 一样会触发 `at` 模式。工具列表和模型列表都分页展示，避免一次发送过多内容。

QQ 用户发来的图片会从消息附件下载，作为 `image_url` 内容块发送给 Agent，并随用户消息保存到 QQ 会话历史，页面刷新后仍可查看。一次最多读取 4 张、单张最大 12 MiB。当前会话模型必须支持图片输入：API 模型可在「API → 模型设置」勾选图片输入，Ollama 视觉模型由检测结果自动识别，Codex CLI 图片通过 `codex exec --image` 传入。

生成出错、连接中断或停止时，会话会保存已经收到的内容，标记为“已中断”或“已停止”。如果 WebUI 进程被强制关闭，重新打开后可以查看最近一次保存的进度。

QQ 在每轮对话前读取全局已启用的 MCP 服务器的工具。运行状态分别显示内置和 MCP 工具数量。会话的工具步骤显示实际调用及结果，QQ 日志记录服务器连接失败的原因。

点击工作区行的【＋】会在该工作区新建并启用会话；新会话使用顶部【新会话默认模型】按钮中选择的模型和思考等级，新建工作区的第一个会话也使用这组设置。已有会话保持自己的模型不变。右侧会话标题旁的模型菜单只修改正在查看的会话，选择后自动保存，从该会话的下一条消息生效。切换回旧会话会恢复它自己的模型。

QQ 会话标题栏保持单行，长模型名可横向滚动。点击模型按钮会打开与 Agent 页相同的菜单，选择模型后可继续选择它支持的思考等级。`Default` 使用模型默认设置。等级按会话保存；新建会话使用顶部默认模型和默认思考等级；切换到不支持原等级的模型时恢复 `Default`。

在 QQ 群聊或私聊发送 `/model` 可查看当前会话的模型和可用编号。发送 `/model 2`，或复制列表中的完整名称（如 `/model Codex/GPT-6.2 Astra（CLI）`）即可切换。`/model thinking` 查看当前等级和可用档位；例如模型列出 `high` 时可发送 `/model thinking high`。选择会同步到 QQ 页，从下一条消息起生效。发送 `/stop`（或 `/停止`）可停止当前正在生成的回答，不需要 @，停止后不会发送本轮最终回答。

点击会话行的铅笔可重命名。非当前会话另有删除按钮，确认工作区名和会话名后删除该会话及历史。仍在生成回答的会话需等待结束。删除后其余会话的编号保持不变。

在 QQ 里发 `/session` 查看本聊天的编号和当前会话，`/session new [名称]` 新建并立即切换，`/session 2` 或 `/session use 2` 切到编号 2。重启后继续使用上次选择。升级前的聊天在再次收到该目标消息时沿用原会话标识，作为会话 1。

QQ 接入通过 Python 的 `websockets` 库连接网关，按 QQ 协议处理心跳和重连。收到消息后在进程内调用 `AgentService`，直接接收进度、工具和回复事件。需要能访问
`bots.qq.com` 和 `api.sgroup.qq.com`。群聊默认只有 @机器人时才会处理，@其他群成员不会触发回复；可在 QQ 页关闭该选项。
协议客户端在实现时参考了 QQ 官方 `@tencent-connect/qqbot-nodejs` 的公开源码，但运行时
没有使用、也没有分发该官方 Node.js SDK；详情和其 MIT 许可证见「版权鸣谢」和
`licenses\QQBOT-NODEJS-MIT.txt`。


「Agent」页列出工具能力为“支持”或“未知”的 API 模型、已检测到的 Codex CLI，以及全局已启用的 MCP 服务器。模型和思考等级
合并到输入框下方的模型按钮；工具按钮显示 `工具 · 146`（当前已选工具总数，包含内置工具和 MCP
工具）。点开后在**全屏工具列表**里统一管理：可以先开关 RAGFlow 内置工具（`ragflow_list_datasets` 列知识库、
`ragflow_search` 检索知识库片段、`ragflow_llm_search` 用 RAG 页选择的大模型改写问题后检索），
再在下面开关 MCP 服务器和逐台 MCP 工具。WebUI 进程能读到 `RAGFLOW_API_KEY`（或 RAG 页配置的环境变量）时才列出 RAGFlow 工具。
内置工具默认全选，可单独取消。资源权限不足时暂时禁用并保留勾选偏好。启动时恢复已有会话或建立草稿，同步权限和工具数量。点开 MCP 浮层后可以：

- 用总开关快速关闭/恢复全部 MCP；
- **逐台**启用/禁用服务器，例如开启 A、关闭 B，互不影响；
- 用「工具来源」下拉选择当前要编辑哪台服务器的工具；
- 按工具名或说明搜索工具、全选/清空当前筛选结果、逐个勾选。

每台服务器分别保存自己的启用状态和工具勾选，会话 JSON 里对应 `mcp_servers`、`mcp_tools`
和总开关 `mcp_enabled`；切服务器开关或工具后，**只有已经发送过用户消息的会话**才会立即保存。
只修改 MCP/模型等设置、还没有实际用户消息的空草稿不落盘，也不会出现在会话列表里。关闭总开关
或某台服务器后，该服务器的 `tools` 不会发送给模型。共享连接和其它会话不受影响。
多台服务器工具重名时，后端保留先启用的那台，避免模型调用歧义。新会话沿用上一会话的选择，
没有可继承的设置时默认使用全局已启用的服务器，首次加载工具后默认全选。旧会话只有单个 `server` / `tools` 字段时，
会自动迁移成一台已启用服务器。新建会话不预先保存空壳；发送第一条用户消息时
才创建/保存会话，刷新、切工作区或重启后都能恢复。仅修改 MCP 设置后直接刷新，新草稿的设置会
按未保存草稿处理，不会生成空会话。
模型侧工具名统一为 `mcp__<serverName>__<rawName>`（按 DeepSeek 函数名规则规范化，超长时
附稳定哈希）。MCP 的 `tools/call` 仍使用服务器原始工具名。DeepSeek 继续使用 Chat Completions。
为降低 MCP 工具变化造成的 prompt cache 失效，会话会保存一份工具声明快照。
MCP 重连、工具顺序变化或服务器暂时不可用时，
只要用户勾选和工具定义没变，就复用完全相同的 `tools` 数组；新增工具尽量追加到旧声明尾部；
删除工具或同名 schema 变化才重建声明，这一次缓存损失无法避免。首轮没有历史工具目录基线时只
保存快照，不注入“工具变更”；运行中检测到工具目录变化时，当前步骤会立即注入新增/移除/当前
工具上下文，并同步更新 `tools` 声明，不等下一轮会话。

Agent 侧栏的【导入】按钮支持导入 **DSH v4 导出的会话 ZIP**（按当前 DeepSeek Harness
最新版格式验证；旧版或其他格式不导入）。导入会保留原始用户消息/图片、AI 文本、
思考、工具调用/结果和上下文注入，用户与回答数量按原始事件逐条保留，不合并/去重；
没有最终回答的轮次按“已停止/未完成”导入。图片放到 `.cache/sessions/agent/<wid>/<sid>/media/`，会话历史只保存
`/session-media/...` 引用，翻到对应轮次时才请求图片。DSH 原工作区从会话头 `cwd` 读取并记录；
WebUI 导入按钮以侧栏当前工作区为目标，导入结果会显示原路径；直接调用 API 且不传
`workspace_id` 时，才按 `cwd` 匹配已有工作区，匹配不到再回退默认工作区。
导入同时生成展示历史（原始 append 事件）和模型历史（DSH surface 的 append/replace 折叠
结果），后者保留原会话的有效上下文长度；图片在发请求前才转成 DataURL。

### 模型与工具如何执行

对话、Agent 和 QQ 共用一张 LangGraph 轮次图。API、Ollama、Codex CLI 和本地字符级模型都通过
LangChain 的 `BaseChatModel` 调用。字符级模型常驻独立推理进程。自动标题、压缩摘要和知识库检索复用对应的模型适配器。

每轮先准备上下文，再按实际模型检查预算。需要压缩时，子图依次裁剪过长的工具结果、保留本轮输入与插话、
按完整工具组分段生成摘要，最后复核预算。摘要不可用时按组裁剪。检索子图使用 LangChain 检索器和
`Document` 保留来源与相似度，按设置完成问题改写、拆分、检索、评估、调整与重排。两张子图只把结果交回主流程。

模型可见的工具由工作区权限和用户选择决定。`ToolNode` 每次执行一个调用。Agent 和 QQ 在执行前保存意图，
每次结果写入检查点后才进入下一个调用。页面按事件顺序展示供应商返回的公开推理摘要、进度、工具参数、结果和回答。
QQ 的 `/show reply all` 在每条 Codex 进度消息完成时立即转发。工作流关闭外部 LangSmith 跟踪。

桥接服务用 LangChain 流式链转发 API 和 Ollama 请求，保留客户端的工具定义、扩展字段和上游响应字节。
工具由外部客户端执行。向量请求使用 `Embeddings` 接口，API 返回的原始编码保持不变。

调用工具时会把当前 Agent 工作区的**绝对路径**通过 MCP `params._meta["dsh/workspace"]`
一起发送；会话 ID 和 Agent ID 分别放在 `dsh/sessionId`、`dsh/agentId`。MCP 服务端可据此
按会话隔离工作区，首次收到请求后使用该路径初始化会话工作区。

执行过程不使用嵌套气泡，而是平铺的 Agent 时间线：顶部显示运行状态和用时，当前步骤状态
（如“正在调用 …”“… 已完成，继续生成…”）紧跟在“运行中 · N 秒”后面。折叠轮次只保留
用户消息（含插话）、回答和会导致会话中断的报错（如模型请求超时、输出达到上限）；系统提示词、
工具定义、工具变更、上下文注入、思考、工具调用和压缩摘要等其它内容都默认折叠隐藏，展开轮次后
再按需展开单条卡片。每条思考、回答和工具调用都带系统本地时区的
`YYYY-MM-DD HH:mm:ss.SSS` 时间戳。点击顶部展开历史，单条参数/结果再自行展开。
上下文注入、思考、工具调用/结果和回答分段也会随会话保存为 UI 时间线；刷新页面或重新打开
会话后仍可展开查看。这些时间线字段只用于界面恢复，不写入 `model_history`，不会改变发给
模型的上下文。完成、停止或失败后，顶部状态文字会清空，不再在输入区单独显示“完成”。
没有任务状态数据源时，只有检测到进程/关机中断的会话才显示【继续执行】按钮，点击后以新的
用户消息开启下一轮；正常完成的轮次不显示该按钮。
下面按模型实际输出顺序排列「思考 / 工具调用 / 回答」行。工具名一出现就先显示
“准备调用 / 正在调用”，执行完成后更新为“完成”或“失败”。点击工具行可展开参数和结果，
重新打开会话后仍可查看。中文标题不改变模型侧工具名和调用路由。工具结果的格式见
[接入 MCP / Agent（可选）](#接入-mcp--agent可选)。
只执行本次勾选的工具。模型请求未勾选或不存在的工具时，回填“工具不存在”，不调用 MCP。
设置思考等级后，思考内容
和工具调用按实际顺序排列在回答上方；思考行折叠时会在“思考”后面显示最后一非空行，展开后
显示完整内容。推理等级菜单第一项 `Default` 表示不传任何思考参数，`关闭` 才是显式关闭。
DeepSeek 默认开启思考，选择“关闭”时会显式发送
`thinking: {"type": "disabled"}`；选择其它档位时发送 `thinking: enabled` 和对应的
`reasoning_effort`，避免只省略参数但模型仍然思考。
上下文注入行只在本轮真正追加上下文消息或首次请求时出现：首次请求会显示完整的
`system` 系统提示词和 `tools` 工具定义，以及 `AGENTS.md` / `CLAUDE.md` baseline、
runtime-context 快照、时钟快照、工具目录新增/移除；后续只在指令/工作区/时钟/工具目录变化时
显示更新，没有变化时不会重复出现。系统提示词和工具定义按内容哈希判断，只在首次和内容变化时
显示；所有注入卡片（包括系统提示词和工具定义）默认折叠，展开注入卡片可以看到实际内容，
标签显示“首次注入 / 已更新 / 新快照”。系统提示词只描述
“运行在鸫楼桥鹊 AI Agent 上的模型”身份和通用工具使用约束，不包含工具目录或工具定义，
因此工具增删不会改写系统提示词。手动/自动压缩都会显示可展开的「上下文压缩」摘要卡片；
摘要默认折叠，展开后按 Markdown 显示完整摘要，没有摘要时显示压缩已完成/已裁剪的说明。
插话发送后会立即在时间线右侧显示插话气泡，后端在当前步骤边界注入后标记为已注入。
模型输出里的外部 `http(s)` 链接会在新标签页打开；相对路径、`file://` 或 WebUI 无法提供的地址
只显示“无法跳转”的提示，不会把当前页面带到 404。页面会记住当前页签和会话；打开 Agent 页或
刷新/重新打开浏览器时，会优先恢复最后一个非空 Agent 会话，不会先落到新的空对话。Agent 运行时
刷新/关闭浏览器不影响后台轮次：后端继续执行并落盘，重新打开后可读取结果；只有点击停止按钮才会
显式取消运行中的轮次。
embedding 模型和本地字符级模型不会出现在 Agent 模型列表中。本地字符模型可按训练标注生成独立思考段，暂不提供思考等级控件。桥接服务按原有策略处理客户端的 `tools`，不在桥接进程内自行执行 MCP 工具。

创建大文件时建议只勾选相关的文件工具（如 `dlqq_create_file` / `dlqq_append_file` /
`dlqq_overwrite_file`），不要让模型一次生成过长的内容；工具选得过多会占用上下文，模型也
更容易编造不存在的工具名或生成被截断的 tool_call。

### 工作区、会话与输入区

Chat / Agent 页改为左侧导航、右侧对话内容：

- **Chat** 只有会话列表，不关心工作区；
- **Agent** 是「工作区 → 会话」的树形结构：每个工作区下面列出自己的会话，一个工作区可以保存多个会话；
- 会话行支持改名、删除和**移动工作区**；**对话页和 Agent** 的新会话先立即使用用户第一条问题的
  前 10 个字符作为临时标题，同时由当前对话模型在后台异步生成标题；标题语言跟随第一条问题，
  不强制使用中文，成功后最多保留 10 个字符并更新界面。生成失败保留临时标题，手动改名后不再覆盖。
  已有超长标题不会在自动保存时被截断；**QQ 会话标题保持原有逻辑**（默认「会话 N」、
  `/session new [名称]`、重命名），不自动生成会话标题。删除会弹出不可恢复的确认窗口，完整换行显示工作区名称和会话名称，
  必须输入完整名称才会执行；移动后下一次 MCP 工具调用自动使用新工作区路径；
- 工作区行支持改名和删除；默认工作区不允许改名，也不允许删除；删除其他工作区需在自定义窗口输入工作区名称和路径，该工作区下的会话会自动移入默认工作区；
- 左侧栏可收起，也可拖动右侧边缘调整宽度；宽度和收起状态会保存在浏览器本地；
  窗口宽度不足时会默认收起侧栏，消息区优先占用宽度，Markdown 表格和代码块在窄屏内横向滚动；
- 新建 Agent 会话时使用所属工作区；没有指定时使用默认工作区
  `<工程根目录>/.runtime/<平台>/default_workspace`（新安装）。

会话每轮结束后自动保存到 `.cache/sessions/…/<id>/`，会话记录自己的 `workspace_id`；
Agent 的工作区注册表在 `.cache/workspaces/agent.json`。Agent 左侧工作区行悬停可以改名、删除或
直接在该工作区新建会话；添加工作区时既可以直接输入绝对路径，也可以点【浏览…】打开本机
目录选择窗口。

Chat 和 Agent 的多个会话可以并行执行：切换会话不会中止正在流式输出的任务，后台会话会继续
接收 token 并保存自己的历史、统计和模型状态；会话列表中运行中的会话显示闪烁圆点。
同一个会话一次只允许一个生成任务，停止按钮只停止当前会话，不影响其他正在运行的会话。

打开会话时默认滚动到最新消息，并且只加载最近 5 个**用户轮次**（不是 20 条消息）；
只有用户主动向上滚动并接近顶部时才继续补更早的一页，打开会话或程序化滚动不会自动补页。
一整页仍不足一屏时，顶部保留【加载更早消息】按钮，由用户决定是否继续加载。会话正在运行
时也可以加载更早历史：只把旧消息前插到当前时间线，正在生成的 live 轮次和滚动位置保持不变。
消息区右侧是 DSH 风格的居中紧凑轮次刻度：固定间距、可内部滚动、当前轮高亮，点击可跳转到
对应位置；如果目标轮次尚未加载，会先自动补加载。用户消息在发送时记录完整本地时间，
并随会话 JSON 持久化。

Agent 每次调用 MCP 工具时，使用**该会话所属工作区**的绝对路径作为
`params._meta["dsh/workspace"]`，而不是页面上临时的选择，避免切换工作区后工具 cwd 带错。
Agent 会话还保存完整的模型消息（包含 tool_calls、tool 结果和上一轮 assistant 回答），
下一轮请求以它为前缀再追加新用户消息，避免因丢失工具消息导致 prompt cache 从中间失效。
首次请求会注入工作区指令 baseline：工作区根目录的 `AGENTS.md` / `CLAUDE.md`（有大小上限）
和一条 runtime-context 快照（工作区绝对路径、进程 CWD、时区时钟）；后续请求按 DSH 的方式
**比较后追加**：指令文件内容变化时追加一条“声明取代旧指令”的 user 消息，runtime 事实变化时追加
一条新的 `<system-reminder>` 快照并声明取代旧快照；没有变化就不重复注入。工具读取/修改文件
后会重新发现工作区根到该文件之间的嵌套 `AGENTS.md` / `CLAUDE.md`，内容变化才追加更新。
时钟快照按 step 检查，默认每 10 分钟最多追加一次（工具续跑步骤也可以追加）。这些 user 上下文
只追加在历史末尾，旧快照保留在历史中，由新快照正文声明“取代旧版本”，不会删除/重写已有前缀
（这是保持 prompt cache 命中的关键）；system prompt 不包含工具目录或工具定义，
tools 定义在初始会话按名称稳定排序，新增工具尽量追加到尾部，工具集合和定义不变时请求前缀
保持稳定，避免无谓的缓存失效。
OpenAI 兼容 API 的工具轮次只追加 assistant/tool 消息，不再额外追加重复所有工具结果的 user
消息；该兼容提示只保留给本地 Ollama/Qwen。
会话行支持改名、删除和移动工作区。恢复时会恢复历史消息、模型选择、MCP 服务器、工具选择和思考等级；
未完成的模型/工具轮次不会自动重放。

输入框左侧的【＋】菜单集中了图片、文本文件和指令：

- **图片**：模型声明 `input_modalities` 包含 `image` 时才可选择多张图片（单张 6MB 以内、
  最多 4 张）；也可以直接在 Chat / Agent 输入框中粘贴剪贴板图片（如系统截图），
  粘贴与文件选择共用同一套校验和预览。图片以 OpenAI 兼容的 `image_url` 内容块发送；
  本地字符级模型不支持图片。聊天消息里的图片缩略图、输入框待发送图片预览都可以点击放大，
  点击遮罩、右上角关闭按钮或按 Esc 关闭。旧图片在上下文压缩时按占位符或摘要处理，不重复按
  base64 字符数计费。
- **文本文件**：只接受 `.txt` / `.md`，单文件 1MB 以内。浏览器拿不到普通文件的原始绝对路径，
  所以选中的文件会先由服务端写到 `.cache\sessions\…\<会话 ID>\attachments\<uuid>.<扩展名>`，
  再把该缓存文件的绝对路径作为 `[附件] ...` 行追加到用户消息末尾；发送时附件 chip 会清空。
  附件随会话一起移动和删除。草稿附件会在会话首次保存时归入会话目录，上传时不会按文件年龄清理。
- **指令**：Agent 可执行「压缩上下文」（同 `/compact`），Chat / Agent 都可以导出当前会话为
  Markdown；也可以从这里再次打开模型与思考等级菜单。

> 附件路径只是字符串：只有配了文件工具的 Agent 才可能真正读取它；Chat API 没有文件工具，
> 只能看到这行路径。`.cache` 不在 Agent 工作区时，MCP 文件工具也可能拒绝访问。

### 接入 OpenAI 兼容 API（可选）

「API」页可以保存多个 OpenAI 兼容服务配置：

```text
名称
Base URL（例如 https://api.openai.com/v1）
API Key 环境变量名
```

点击【检测模型】读取当前服务的 `/models`。此操作不消耗生成 Token，可能计入请求频率。
API 页和模型选择器可用 `GPT6.3 Astra` 搜索 `gpt-6.3-astra`，忽略大小写、空格、连字符和下划线。
QQ 会话仍按「可选模型」筛选。图像生成、实时语音和转写等专用模型只在 API 目录列出。

**OpenAI 官方 API** 使用 `https://api.openai.com/v1`。WebUI 只展示账号返回的模型，
按[官方模型规格](https://developers.openai.com/api/docs/models)补齐已知型号缺失的上下文、最大输出、
文本和图片输入、函数调用能力及思考等级。日期快照和 Healthcare 变体沿用基础型号规格。
[GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra) 的 API 上下文为
1,050,000，最大输入 922,000，最大输出 128,000。可选 `low`、`medium`、`high`、`xhigh`、`max`。
`Default` 由服务端决定。支持关闭推理的型号选择 `off` 时发送 `none`。CLI 继续使用自己的模型目录。

**OpenAI 工具检索** 在 Agent 或 QQ 的可用工具超过 128 个时自动启用。内置工具直接保留，
模型通过 `tool_search` 搜索已启用的 MCP 工具，下一步即可按原名调用匹配项。
支持[原生工具搜索](https://developers.openai.com/api/docs/guides/tools-tool-search)的型号使用客户端检索，
其他官方型号通过普通函数检索。无需取消勾选，切换到其他供应商后仍使用原工具列表。

点击模型行可以修改上下文、最大输出、工具、输入和思考档位，保存在
`.cache\config\api\model_overrides.json`。恢复检测值可重新采用默认规格。
WebUI 内置的 OpenAI GPT-5 和 GPT-6 系列推理型号走 Responses API，使用 `max_output_tokens`
和 `reasoning.effort`。官方 Chat Completions 默认用 `max_completion_tokens`。
其他兼容服务默认用 `max_tokens`，可选 `max_completion_tokens` 或【自定义…】。
例如自定义档位“深度思考”对应 `high`，Chat Completions 会发送 `"reasoning_effort": "high"`。

配置保存在 `.cache\config\api\providers.json`；检测结果保存在 `.cache\detection\api.json`。
**只保存环境变量名，不保存 Key 本身**；实际 Key 请在启动 WebUI 前设置到进程环境，例如：
Ollama 等本地服务可以把环境变量名留空，此时不发送 `Authorization`。
访问外部 API 时会遵循系统代理（Windows Internet 设置或 `HTTP_PROXY` / `HTTPS_PROXY`），
本机回环地址仍直连；如果 `api.openai.com` 需要代理，确保 WebUI 进程能继承代理设置。

```bat
set OPENAI_API_KEY=sk-...
start.exe
```

配置后，Chat 下拉会按 `DeepSeek/deepseek-flash（API）` 的形式显示每个模型；工具能力为
“支持”或“未知”的模型会出现在 Agent，明确“不支持”的模型不会出现。服务页会列出全部 API
模型（对话 / 嵌入）和已检测的 CLI 模型，桥接服务会代理
`/v1/chat/completions` 和 `/v1/embeddings`，CLI 模型通过本机 Codex 回答；embedding
请求会写入服务页的「向量」日志。
API 页只有一个【检测模型】按钮，只重新请求当前选中 API 的 `/models`；启动时仍然自动检测
全部已保存 API。模型列表会同时显示类型、工具能力、输入类型、思考档位和上下文上限。
Ollama 配置的聊天请求超时为 600 秒，其他 API 供应商为 300 秒，避免本地大模型思考时间较长
被误判为断线。
上下文优先读取 `/models` 的 `context_length` / `context_window` / `max_model_len` /
`top_provider.context_length` 等字段。上游和已知规格都缺失时按内部预算估算，界面显示“未知（供应商默认）”。

**对话、Agent 和 QQ 的上下文压缩**

使用 Codex CLI 或 API 模型时，WebUI 在每次请求前估算输入量。对话页的联网工具取回结果后也会再次检查。点击底部的上下文圆环，可查看最近一次请求的可用窗口、输出预算、自动压缩阈值和输入预算。

- 输入预算等于可用窗口减去输出预算和安全余量。API 模型为输出最多预留半个窗口，手动填写小于 1024 的输出预算也会生效。
- 估算量超过窗口的 80% 或输入预算时，先缩短超过 8192 字符的工具结果。普通文本保留开头 4096 字符和末尾 1024 字符。dlqq 原生 JSON 按字段缩短正文或列表，保留状态码和完整 JSON 结构，并用 `data.truncated` 标明裁剪。会话卡片保留原始结果。仍然过长时，将较早的历史分段汇总为检查点，通常为近期历史保留扣除输出后约 16% 的空间。
- 估算包括系统提示、工具定义、图片、Codex 的请求包装和 OpenAI Responses 在工具续跑时重放的内容。中文按每字约一个 token 估算，图片按每张约 1200 token 估算。有实际输入用量时，用它校准同一模型后续的估算。缓存命中量已包含在总输入中。
- 压缩保留本轮问题、已注入的插话以及正在等待模型处理的工具结果。摘要不可用时按完整工具调用组裁剪，调用与结果一起保留或移除。必要内容仍超出预算时会提示缩短输入或减少工具。上游报告超限时，只有当前步骤尚未输出且压缩后确实变短，才重试该模型步骤一次。已执行的工具不会随重试再次运行。
- 页面保留完整聊天记录。对话页单独保存压缩后的前缀，仅在模型和原始历史前缀都匹配时复用。Agent 与 QQ 在模型历史中保存压缩结果。Agent 还可以在空闲时对 API 和 CLI 模型执行 `/compact`。

系统提示词、上下文注入和压缩提示词使用中文。对话、Agent 和 QQ 共用摘要提示词，输出语言跟随会话的主要语言。
摘要默认使用中文结构（主要请求与意图、关键技术概念、文件与代码、错误与修复、待办任务、
当前工作、下一步、关键上下文）；对话主要不是中文时，可将章节标题翻译为对应语言并保持结构；
文件路径、命令、报错、标识符等保持原样。时间线中的压缩卡片显示处理项数和压缩前后的估算量，展开后可查看 Markdown 摘要。工具结果裁剪和历史裁剪使用不同标题。仅裁剪工具结果时保留现有上下文快照。
Agent 运行中可以用 Enter 排队发送，用 Ctrl+Enter 插话发送；输入内容后主按钮旁会出现
【排队】【插话】两个按钮，主按钮仍用于停止。插话在最近步骤边界注入当前轮次，
排队消息在当前轮次结束后自动发送；输入框上方会显示排队消息，支持编辑、删除或转成插话。
点击【改】可在多行编辑器中修改完整正文，保留换行、缩进和连续空格。图片可以选择、
粘贴、拖入、替换或移除，最多 4 张，每张不超过 6 MB。可以只保留图片。编辑期间暂停
队列自动发送，点击【保存】或按 Ctrl+Enter 应用修改，取消或按 Esc 保留原消息。
插话从等待注入到已注入始终靠右显示。同一轮继续执行时仍可再次插话。停止时尚未注入的
插话保留为排队消息。插话请求出错时会提示并保留原输入或队列项。
被用户停止、流错误或上下文溢出中断的轮次会把已经完成的用户消息、工具调用/结果写回
`model_history`，缺失的 tool 结果会补 DSH 风格的 `TOOL_NOT_STARTED` /
`TOOL_OUTCOME_UNKNOWN` 结果，下一轮不会丢掉中断段；UI 里没有最终回答但
已有工具/思考步骤的轮次也会保存，重开会话仍能看到。页面刷新或关闭浏览器标签不会停止
后台 Agent 轮次，只有点击停止才取消；重新打开页面会恢复后台运行状态并刷新最终结果。
Agent 和 QQ 把有变化的模型历史、步骤和工具游标原子保存到 `.cache/runtime/agent/<会话>.json`。
正常写回会话后清理检查点。恢复时区分未开始的工具与已发出但结果未知的工具，保留上下文，避免自动重放。
会话/工作区 JSON 也改为临时文件 + `os.replace` 原子写；进程或电脑关机中断后，重新打开会话会
显示“上次运行被中断”的提示和【继续执行】按钮，已保存到步骤边界的上下文不会丢；已 accepted
但未注入的插话会从 sidecar 恢复后再处理新消息。
Agent 切换模型时，如果实际请求模型和上次不同，会在当前用户消息后追加一条 DSH 风格的
`[模型已切换：...]` notice，并显示为“模型切换”注入卡片；只改思考等级不会追加。
换模型后旧模型的上下文占用、本轮缓存和本轮 token 不会继续沿用：本轮统计清空，上下文按新
模型窗口重新估算；会话累计 token 保留，但跨模型时缓存命中率显示“—”。手动压缩时时间线先
显示“正在压缩”卡片，完成后同一张卡片变成摘要/裁剪结果；手动压缩仅空闲时可执行，运行中
只能由自动压缩在步骤边界执行。摘要压缩会补注入工作区、当前时间和工作目录下所有
`AGENTS.md` / `CLAUDE.md`；只裁剪工具结果时不注入这些上下文。
Agent 输入框支持 `/compact`，也可以从输入框【＋】→「压缩上下文」执行同样的手动压缩。
注意 Agent 的“输出达到 max_tokens 上限”是单轮输出上限，不是上下文上限。输入区不再有“新对话”按钮，统一从左侧栏或收起后的侧栏【＋】新建会话。
输入区工具栏有全屏按钮：全屏复用同一个 textarea，Esc 退出；切会话、切页签、新建会话或发送后
会自动退出全屏，草稿和附件不会因为切换编辑层而重建。
输入框文本草稿按会话保存，切换会话会恢复各自的文字、光标和滚动位置；图片/文件上传计数也按
会话隔离，异步完成不会污染另一个会话。
输入框下方是一条状态栏：左侧圆环和百分比显示上下文占用（按字符数近似，图片按固定视觉 token
估算），中间并列显示本轮和会话的缓存命中率，右侧显示本轮和会话的输入/输出 token；三项固定显示，缺失值显示
“—”，不会因为配置刷新或模型切换整块消失；点击任一项会弹出更详细的说明，
输出上限不再默认平铺。Chat 和 Agent 的助手回答在流式生成时也会按约 100ms 节流解析 Markdown，
数学公式在生成中先按 `$...$` 原文显示，结束后再做完整 KaTeX 渲染。
API 模型完成一轮对话后，会显示供应商上报的本轮和会话累计 token：
输入（其中命中缓存 / 未命中）、输出以及缓存命中率。命中率按
`缓存读 / (未缓存输入 + 缓存读 + 缓存写)` 计算；DeepSeek 的 `prompt_cache_hit_tokens` /
`prompt_cache_miss_tokens`、OpenAI 的 `prompt_tokens_details.cached_tokens` 等字段都会
归一化处理。Agent 多个工具步骤按 token 加权汇总；没有缓存字段时显示“—”，不显示成 0%。
会话累计会写入会话 JSON，重新打开会话后仍保留。打开已有会话时，上下文占用圆环、缓存命中率和
本轮/会话 token 直接恢复最后一次保存的显示状态，不再用当前历史临时估算出不同数值；没有历史
快照的旧会话会用最后一次真实 `prompt_tokens` 兜底。Ollama 的 OpenAI 兼容响应不返回
缓存命中字段，缓存命中显示“—”，不能伪造成 0%；本地字符级模型同样没有 token/命中率统计。

---

本项目采用 **MIT** 开源协议，详见 [LICENSE](LICENSE)。

