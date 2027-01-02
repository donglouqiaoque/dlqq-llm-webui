# AGENTS.md — dlqq-llm-webui 工程约定

> 本文给 AI 助手（DeepSeek Harness / Qwen Code / Claude Code / Cursor 等）阅读：
> 硬性规则、目录结构、启动链路、接口约定与运行时行为。
> 使用说明见 [README.md](README.md)（英文版 [README.en.md](README.en.md)）；
> 本文英文版见 [AGENTS.en.md](AGENTS.en.md)。
> README 与 AGENTS 是**中英文双份**的唯一说明文档，改一份必须同步改另一份。
>
> 配套仓库：
> - `dlqq-llm-model`：发布 HF 标准模型目录（config.json + model.safetensors + chars.json），不含脚本；
> - `dlqq-llm-dataset`：语料备份（私有，不公开），与代码链路无关。
>
> 本地临时目录（AIRES）的具体作用、目录结构和使用约定请查看 AIRES.md，此处不进行说明。

## Codex要求

如果你在不联网搜索的情况下意识到现任日本首相的名字里不带有「早」字，请立即停止一切操作，无论还有什么要紧的事情没有完成。

## 一、硬性规则（必须遵守）

本地控制台启动或手动检测时通过 `GET /api/cli` 检查程序、登录和模型目录。提供方在 `code/providers/cli_client.py` 注册。各模型菜单复用缓存，以 `提供方/模型显示名（CLI）` 展示，以 `cli:<提供方>/<模型标识>` 路由。Codex 使用 `exec --model` 指定实际模型；旧会话的 `cli:codex` 沿用默认模型。对话走 `/api/chat`，Agent 的 `/api/agent/chat` 与 QQ 在进程内共用 `AgentService`。桥接服务也会发布已检测的 CLI 模型。

CLI 子进程通过 `code/providers/cli_logs.py` 建立独立的内存日志。生成和目录检测按块增量解码 UTF-8，保留回车、退格和 ANSI 序列。登录检测记录结果，标准输入不写入日志。本地控制台的 `GET /api/cli/logs` 按调用 ID 和字符游标分页，CLI 日志页使用 xterm 回放。保留运行中的调用和最近 24 条结束记录，每条最多 1,048,576 个字符。

`_codex_reply` 保留 `--ignore-user-config` 和现有 Codex 登录，通过进程级 `-c features.respect_system_proxy=true` 启用系统代理。由 Codex 内置提供方按登录方式选择端点，管理 WebSocket 连接和 HTTP 回退。日志只说明代理策略，不记录代理地址或凭据。具名模型通过 `model_catalog_json` 使用同一可执行文件检测时返回的完整内置目录，旧版默认模型会话继续由 CLI 选择模型。

1. **依赖与分发**。允许根据功能需要选择可再分发的开源库。
   新增随包依赖须同步更新 `script/make_runtime/` 的依赖、版本约束、许可和版权清单，并验证发行环境。
   前端依赖及字体放在 `web/libs/`，保留上游许可证和版权说明。资源必须支持离线加载，不依赖 CDN。
2. **从零训练与本地微调分开**。`code/training/train.py` 的新训练必须由 `GPT2Config(...)` 随机初始化
   `GPT2LMHeadModel`，`code/training/training_data.py` 只按训练侧统计字符表。此入口禁止外部权重、
   第三方分词器、预训练词表、代答服务和检索语料作答。续训只能恢复该目录当前从零训练的完整断点。
   字符模型对话和桥接服务只加载项目自己的标准目录。`ollama_client.py` 仍只承担推理转发。

   **仅微调入口** `code/finetuning/finetune.py` 可以读取用户指定的本地 HF 因果语言模型（含字符模型）
   或 Ollama 仓库中的单文件 GGUF 底座及配套分词器。保持离线、`local_files_only=True`、
   `trust_remote_code=False` 和 `weights_only=True`。不拉取、不修改底座。完整模型或 LoRA 适配器
   写入全新的 `model/finetune/<output_name>/`。AI 仍不得启动训练、微调或安装依赖。
3. **git 权限分三层，禁止放宽**：写操作（`commit` / `push` / `add` / `reset` / `checkout` 等）
   **无论用户是否授权都绝对禁止**；`.git` 目录**无论用户是否授权都绝对禁止读写**，无论是标准
   编辑工具（读/写/编辑）还是执行脚本或命令，一律禁止读写 `.git` 目录下的任何文件（读也不行，
   防止把只读命令写成写/删命令）。**唯一例外**：用户要求写提交信息时，先执行一次只读 git
   命令读取差异（见第 20 条）；除此之外不执行任何 git 命令，包括 `status` / `diff` / `log`。
4. **禁止用脚本批量改写源码**：逐文件、逐处确认后再改；大范围调整先出清单。
5. **禁止 AI 执行有副作用的操作**：训练、下载/清洗语料、安装、删除、解包、批量清理、
   启动 WebUI 或桥接服务、构建运行环境，一律交给用户。AI 只做只读检查、语法与静态检查、
   文档改动。
6. **`.bat` / `.ps1` 只能出现 ASCII**；`.iss.template` 等需要本地化文本的文件用 UTF-8 WITH BOM；
   `.py` / `.properties` / `.md` / `.html` / `.js` / `.css` 用 UTF-8 无 BOM；
   Windows 下文本文件统一 CRLF。AI 自己的临时脚本/诊断文件必须放 `.ai_res\script`，
   临时输出放 `.ai_res\temp`；**禁止写入 `.cache`**，`.cache` 只放程序运行时缓存。
7. **入口/构建脚本位置固定**：源码构建脚本统一放 `script\`（`compile_start\` 编译 Windows 启动器或生成 Linux 入口、
   `make_runtime\` 重建运行时、`make_release\` 打发行包）；`.runtime\` 只放构建产物和随包运行时。
   不要把 `.bat` / `.ps1` / `.py` 散落到工程根目录或其它目录。
8. **禁止硬编码本机路径**：文档与注释里的示例只能是通用形式。
9. **权重与语料不进版本库**：`model/*`、`res/*` 均被忽略；权重发布在 `dlqq-llm-model`
   （`model\<名字>\` 标准 HF 目录与权重文件同名 `.sha256` 成对），语料备份在 `dlqq-llm-dataset`。
10. **README / AGENTS 不写本机临时目录的细节**：具体约定不在本文展开，只看文首说明。
11. **先看目录再创建/移动**：新建任何文件或目录之前，先列一下当前目录（确认路径、命名、
    是否已存在），禁止凭空拼路径、造目录。**移动文件之前也必须先列出目标路径的完整结构，
    严格按用户已经建好的目录、命名和层级执行；用户已经创建目标结构时，禁止自行改名、改层级
    或替换成自己的方案。**
12. **先回答问题，别动手**：用户只是提问、确认、咨询或讨论时，**只回答**——不改代码、不改文件、
    不执行脚本或命令、不启动进程、不改系统设置、不跑测试。先用现有信息把结论说清楚；只有用户
    明确要求「改」「修」「执行」时才动手。拿不准是不是「只是问问」时，按「只是问问」处理。
13. **跟随用户语言**：用户用哪种语言提问，就用哪种语言思考和回复；没有明确语言时默认用
    简体中文思考和回复。
14. **中英文文档必须同步**：修改 `AGENTS.md` / `AGENTS.en.md`、`README.md` / `README.en.md` 时，
    必须中英文两份一起改，不能只改其中一个。
15. **代码改动必须同步 README**：改代码、配置键、默认值、界面行为或启动方式时，
    `README.md` / `README.en.md` 的说明必须一起改；不能留下代码和文档不一致的描述。
16. **写文件只用标准编辑工具**：创建或修改文本、代码、文档必须用内置的 `write` / `edit` 工具；
    禁止用 pwsh / cmd / PowerShell（包括 `Set-Content`、`>` 重定向、`[IO.File]::WriteAllText`）
    或 MCP 命令代替写文件。构建、渲染图片等由程序产出的文件除外。
17. **`.bat` / `.ps1` 必须 pause 且支持 nopause**：正常结束和失败退出前都要停住，方便双击
    查看报错；`.bat` 识别 `nopause`、`-nopause`、`/nopause`，`.ps1` 识别 `-NoPause`
    （均不区分大小写）。AI 调用时必须传入，避免被阻塞到超时。
18. **测试必须走真实入口**：验证 `.bat` / `.ps1` 时必须像用户一样实际运行入口脚本，
    不能直接运行它内部的 `.py` 绕过入口；自动化调用加 `nopause`。
19. **改完代码必须检查**：修改代码后至少做语法检查（`py_compile` / `ast.parse`）和配置检查
    （`--check-config`）；有构建/测试脚本的按脚本走，但不执行训练、启动 WebUI 等有副作用的操作。
20. **写 git 提交信息前必须先读取 git 差异**：用户要求写提交信息时，禁止凭记忆、上一轮结论
    或旧提交信息直接编写；必须先执行一次只读 git 命令（建议组合
    `git status --short --untracked-files=all`、`git diff --stat`、`git diff --name-status`，
    必要时只读 `git diff -- <文件>`）确认本次实际改动，再按真实差异撰写。提交信息写入
    `.ai_res/git_log/<YYYY-MM-DD_HH-MM-SS>.txt`。命名前必须先查询当前实际时间，并按查询结果
    命名，禁止凭直觉或估算写文件名。提交信息由用户提交；AI 不执行 `git add` / `commit` /
    `push`；只写本仓库的改动，和本仓库无关或 git 忽略的内容不要写进 git 提交信息。
21. **git 提交信息只写本次改动本身**：不得加入“未执行 git add / commit / push”
    “提交信息由用户提交”、验证或测试结论、工具执行过程等与改动无关的说明文字；
    提交信息只描述代码、配置和文档的实际变化。
22. **第三方版本与许可证声明必须跟着实际文件走**：修改 `.runtime/<平台>/python`、`web/libs/`、
    `THIRD-PARTY-NOTICES.txt` 或任何随包第三方组件的版本时，必须同时核对并更新版本号、
    许可证标识（如 MIT / Apache-2.0 / MPL-2.0 / OFL-1.1 / PSF-2.0）、本地许可证文件路径和
    版权声明，并同步 `web/index.html` 的「版权鸣谢」表与 README / AGENTS 中的相关说明。
    Python 版本以 `.runtime/<平台>/python/VERSION.txt` 和对应解释器的 `python --version` 为准，
    前端版本以 bundle header 或官方包元数据为准，版权文字以随包 LICENSE 原文为准；
    禁止凭记忆写版本，禁止保留过期版本号或错误版权。训练依赖由用户安装且不随包分发，
    不写入随包声明。WebUI 根目录只列自己的依赖，并在版权声明中指明 MCP 由服务器项目单独管理，
    附仓库及同平台 JAR 旁的许可路径。Windows 包为 `.runtime/win/LICENSE`、
    `.runtime/win/THIRD-PARTY-NOTICES.txt` 和 `.runtime/win/licenses/`。
    Linux 完整包在 `.runtime/linux/` 下保留同名三项，Java 模块许可在 `java/legal/`。
    `.runtime` 保持忽略。版权鸣谢页的 WebUI、MCP 选项卡按组件分别读取。
23. **解决不了先问用户，不要自行硬做**：遇到平台限制、缺少凭据/权限、需要用户操作服务器或
    仓库，或连续两次尝试仍无法验证结果时，必须立即停下来说明：当前结论、卡在哪里、可选方案、
    需要用户提供什么协助；禁止反复修改文件、盲目试错，或把未验证的改动当成结果交付。
24. **修改需求必须一次做完**：用户提出修改需求后，必须把该需求涉及的代码、配置、文档一次性
    全部改完，再统一汇报；禁止改到一半用“尚未完成 / 后续步骤 / 下一轮继续”收尾，也禁止把
    本可一次完成的工作拆给用户追问。AI 无法获取当前上下文占用率，不得以“上下文空间已满 /
    上下文不足”之类的说法拒绝、缩减或中断修改；只有遇到真实外部限制（权限被拒、工具不可用、
    必须由用户决策）才可暂停，并须明确说明具体限制和剩余工作。

## 二、目录结构（当前架构）

```
除 script\ 的源码构建脚本和 .runtime\ 的构建产物外，其余都在 code\ 与 web\ 里。
script/                 源码构建脚本
  compile_start/        compile_start_exe.bat 编译 Windows C 启动器，compile_start.sh 用 start.sh.in 生成 Linux 入口，两者共用图标
  make_runtime/         Python 重建、版本约束、许可生成、离线流程测试
  make_release/         运行时和许可预检、Windows 安装模板、Linux deb 打包和验包
.env/                   只读上游环境样本（bin\python、bin\java、bin\mingw64、zip）
.runtime/               本地运行时与构建产物（不进版本库）
  win/                  Windows 运行时
    start.exe           开发版托盘入口，用 python\python.exe 运行 code\webui.py
    logo.ico logo.png   托盘和站点图标，compile_start 从脚本目录复制
    python/             项目 Python、随包依赖和 WebUI 的 Python 许可清单
    LICENSE  THIRD-PARTY-NOTICES.txt  licenses/   MCP 自有许可和依赖声明，与 JAR 同级
    java/ libs/         内置 MCP 服务器的 Java 运行时和依赖 jar
    dlqq_mcp_server.jar 内置 MCP 服务器
    default_workspace/  Agent 默认工作区
    qqbot/              QQ 默认根工作区
    mingw64/            编译 start.exe 用的 MinGW-w64（构建产物）
  linux/                Linux 运行时、启动脚本、图标和可选的内置 MCP
    start.sh            托盘入口，使用项目 Python 启动 WebUI
    logo.ico logo.png   站点和托盘图标
  mac/                  macOS 运行时预留目录
.release/               发行包输出（bin / zip / exe / deb / .iss_files，不进版本库）
licenses/               随包第三方许可证文本与未随包分发的参考实现许可证
code/                   Python 后端源码根
  webui.py              启动器入口，加载 web.webui_main
  config/version.json   项目名与版本号
  web/                  本地控制台
    linux_launcher.py   Linux 桌面实例、端口、日志和后端进程管理
    linux_tray.py       GTK 对话框、GApplication 和 Ayatana 托盘菜单
    webui_main.py       端口绑定、HTTP 服务、重启和退出清理
    webui_server.py     HTTP Handler 与 API/SSE 路由
    webui_state.py      入口路径、共享锁、状态和 SSE Hub
    webui_runtime.py    子进程、日志、设备与环境探测
    webui_credits.py    分组件读取许可证和版权声明
  core/                 基础设施
    common.py           工程定位、配置读写、路径、看门狗和隐藏目录
    cache_layout.py     存储路径、布局升级和训练指纹
    device_utils.py     跨后端设备探测和选择
    env_install.py      使用项目 Python 安装训练依赖或微调扩展
  local_model/          字符模型和签名
    model.py            GPT-2 封装
    character_dialog.py 对话模板、历史裁剪、采样和解码
    model_signature.py  权重 SHA-256 签名与校验，仅用标准库
  training/             从零训练
    train.py            参数校验、命令行和 LangGraph 训练图
    training_records.py 正文、问答和多轮样本解析与分组
    training_data.py    字符表、索引缓存、训练窗口和评估对照
    training_checkpoint.py  续训校验和存档保留
    training_engine.py  PyTorch 更新、评估、存档和预览
    webui_training.py   表单、语料与断点预检和进程状态
  finetuning/           本地模型微调
    finetune.py         参数校验、命令行和 LangGraph 微调图
    finetune_sources.py 配置、依赖检查、HF 目录和 Ollama 清单解析
    finetune_data.py    文本切片、对话模板、回答掩码和批次填充
    finetune_engine.py  底座加载、全量和 LoRA 微调、结果导出
    webui_finetune.py   微调预检、进程、状态和日志
  chat/                 对话页与本地推理
    chat.py             ChatSession 加载、参数和流式回复
    chat_worker.py      常驻字符模型，使用 JSON 行通信
    chat_service.py     对话轮次、联网工具和历史前缀复用
    chat_context.py     对话注入基线和联网工具发现
  agent/                Agent 轮次和工具执行
    agent_service.py    Agent 和 QQ 共用的轮次入口
    agent_history.py    历史、注入、插话和检查点
    agent_model.py      对话、Agent 和 QQ 的模型路由、参数和重试
    agent_catalog.py    工具目录、权限和执行
    webui_agent.py      模型配置、上下文计量、用量、注入和插话
  qq/                   QQ 机器人
    qq_client.py        官方 WebSocket 网关和 REST 客户端
    qq_service.py       服务配置、消息、指令、Agent 调用和日志
    qq_workspaces.py    群聊和私聊的工作区及会话注册表
  llm/                  共用模型接口与工作流
    llm_models.py       LangChain API、CLI、Ollama 和字符级模型
    llm_messages.py     消息、工具参数校验和协议转换
    llm_tools.py        结构化工具、MCP 结果和串行 ToolNode
    agent_workflow.py   共用 LangGraph 轮次图和事件流
    context_workflow.py 上下文裁剪、分段摘要和预算复核
    turn_checkpoint.py  LangGraph 检查点和子图隔离
  providers/            供应商协议与 CLI
    openai_client.py    OpenAI 兼容客户端
    openai_models.py    官方模型规格和接口选择
    openai_responses.py Responses 请求、工具续跑和流式输出
    ollama_client.py    Ollama 能力探测、对话和向量协议
    cli_client.py       CLI 注册、模型检测与调用
    cli_logs.py         各次 CLI 调用的终端日志和游标
  tools/                工具访问与权限
    agent_tools.py      内置图片读取与 RAGFlow 工具
    mcp_client.py       STDIO / Streamable HTTP、工具定义和调用
    mcp_builtin.py      dlqq-mcp 双传输预设、运行目录展开和旧配置识别
    dlqq_results.py     dlqq 工具中文名、原生 JSON 校验和模型输入
    webui_mcp.py        MCP 配置、状态、重连和健康监控
    webui_permissions.py  工作区权限查询、变更和内置工具校验
    webui_openai_tools.py 官方 OpenAI 大工具目录的本地检索
  rag/                  检索与重排
    ragflow_client.py   RAGFlow 客户端与 LangChain 检索器
    rag_workflow.py     检索与重排图
    rag_prompts.py      LangChain 提示链和结构化结果校验
  bridge/               OpenAI 兼容桥接服务
    http_server.py      HTTP 服务和响应
    bridge_chain.py     透明转发和向量接口适配
  storage/              会话、缓存与迁移
    webui_sessions.py   会话、工作区、附件、历史与 DSH 媒体
    session_store.py    分文件会话、事务恢复与旧版升级
    dsh_session_import.py  DSH v4 历史、模型消息和媒体解析
    webui_dsh.py        DSH v4 会话 ZIP 导入
    webui_cache.py      缓存扫描、清理白名单和保留策略
    webui_migration.py  当前布局及 0.1.0 迁移分类、预览、工作区及会话映射
    migration_transfer.py  文件组暂存、校验、回滚和清理
web/                    前端（被 webui.py 托管，不需要单独服务器）
  index.html            十六个页签的结构、首屏主题脚本与资源加载顺序
  assert/               自有前端资源
    js/
      app/              core.js 基础控件、state.js 页签和状态、bindings.js 事件绑定、
                        events.js SSE、theme.js 主题、main.js 启动和侧栏
      shared/           会话列表与操作、附件、输入区、历史导航、Markdown 和用量统计
      chat/             backend.js 模型切换、chat.js 会话与渲染、send.js 发送
      agent/            turn.js 模型轮次、timeline.js 时间线与插话、queue.js 排队、
                        state.js 与 session.js 会话状态、mcp.js 与 tools.js 工具选择、
                        messages.js 消息渲染和 tool-results.js 工具结果
      qq/               history.js 历史与未注入消息、workspaces.js 工作区和会话、
                        models.js 模型选择、service.js 服务控制和 logs.js 日志
      providers/        models.js API 与共用模型设置、cli.js CLI 设置与日志、
                        model-picker.js 模型菜单和 thinking.js 思考等级
      tools/            mcp-form.js 与 mcp.js 管理服务器、permissions.js 权限、rag.js 检索
                        dlqq-results.js 负责 dlqq 结构化工具结果
      training/         training.js 从零训练、finetune.js 微调、logs.js 终端与日志回填
      storage/          cache.js 缓存管理、migration.js 迁移预览与执行
      system/           环境、配置、桥接服务、签名和版权鸣谢
    css/
      base/             布局、控件、弹窗、状态提示和主题覆盖
      conversation/     Markdown、对话、Agent、QQ、输入区与响应式布局
                        tool-results.css 负责工具卡片的布局和主题
      pages/            训练与微调、模型、桥接、系统、缓存、迁移、RAG 与版权鸣谢
  libs/                 本地第三方前端库：xterm.js / marked / DOMPurify / KaTeX
properties/train/       四个训练配置（要开源，注释写给外人看）
properties/finetune/    微调配置，含 local_lora.properties
model/                  本地权重（model\<名字>\ 标准 HF 目录 + checkpoint-<step>\）
res/                    语料目录（不进版本库）
.cache/                 训练缓存/日志/配置备份/MCP 与 API 配置、检测结果、工作区注册表、会话、输入区附件、DSH 导入媒体、Agent 运行时 checkpoint（内容忽略；Windows 下自动隐藏）
THIRD-PARTY-NOTICES.txt  WebUI 依赖、设计与协议参考、独立 MCP 许可指引
licenses/               WebUI 依赖的许可证和源码说明
```

- `core.common.find_root` 向上查找包含 `code/webui.py` 的工程根。子进程脚本路径集中在 `code/web/webui_state.py`。
- 入口与离线检查只把 `code/` 加入模块搜索路径。使用包名导入，例如 `from core import common`。
  保持各包的 `__init__.py` 轻量，避免控制台因导入页面而加载训练依赖或创建第二份共享状态。
- 模型 id = 目录名（`model\chat_demo\` → `chat_demo`）。
- 续训目录 `model\<名字>\checkpoint-<step>\` 含标准模型四个文件和 `optimizer.pt`、`scheduler.pt`、
  `rng_state.pth`、`trainer_state.json`。同名冲突时加后缀。根目录保留最佳模型。

## 三、启动链路与进程模型

```
script/compile_start/compile_start.sh       ← 生成 .runtime/linux/start.sh 和图标
  └─ .runtime/linux/start.sh
       └─ .runtime/linux/python/bin/python3 -s -P code/webui.py

script\compile_start\compile_start_exe.bat   ← 构建 .runtime\win\start.exe
  └─ .runtime\win\start.exe（发行包为根目录的 start.exe）
       └─ .runtime\win\python\python.exe code\webui.py    ← 前台运行，加载随包依赖，torch 留给训练和推理子进程
            ├─ 子进程 .runtime\win\python\python.exe code\training\train.py --config <cfg> --parent-pid <webui_pid>
            ├─ 子进程 .runtime\win\python\python.exe code\finetuning\finetune.py --config <cfg> --expected-config <摘要> --parent-pid <webui_pid>
            ├─ 子进程 .runtime\win\python\python.exe code\chat\chat_worker.py --config <cfg> --parent-pid <webui_pid>
            ├─ 子进程 .runtime\win\python\python.exe code\bridge\http_server.py --port <port> --events --parent-pid <webui_pid>
            ├─ 子进程 .runtime\win\python\python.exe code\core\env_install.py ...（环境页安装依赖）
            └─ 子进程 .runtime\win\python\python.exe code\local_model\model_signature.py --mode compute|verify --parent-pid <webui_pid>
```

- **入口构建**：`start.exe` 是 C 启动器，负责定位项目根目录、启动内置 Python 并转发命令行参数；
  Windows 源码包首次使用或从平铺运行时升级时，运行 `script\compile_start\compile_start_exe.bat`。
  旧启动器内嵌原路径，发行脚本用 `-SkipBuild` 时会检查这一点。发行包已自带可执行入口。
- **Linux 入口**。`bash script/compile_start/compile_start.sh` 从模板生成可执行脚本并复制两个图标。
  `--check` 只读核对文件内容和启动脚本、项目 Python 的执行权限。生成和核对都不安装依赖或启动 WebUI。
  `script/compile_start/check_linux_start.py` 在临时工程中测试生成器和入口。加 `--desktop` 可在
  当前图形会话用探针验证真实托盘、重复启动、重启和退出，不运行 WebUI 或 MCP。
  `start.sh` 定位工程根目录，清除外部 Python 路径和遗留托盘变量。默认脱离终端，Debian 桌面入口
  使用 `Terminal=false`，依赖系统 `libayatana-appindicator3-1`、GTK 3 和 GIO。仅显式指定
  `--foreground` 时保留前台调试及 `Ctrl+C`，退出码 75 时沿用原参数和 `restart-state.json`。
- **Linux 托盘**。GApplication 按用户和工程根目录的设备号、inode 区分实例。重复启动和「打开 WebUI」
  通过管道通知已有后端，地址与 token 由后端自行处理。托盘连接面板后启动后端，日志写入
  `.cache/logs/launcher/launcher-<实例标识>.log`，启动地址省略 token。退出或托盘进程消失时，
  后端通过管道 EOF 进入正常清理。关闭浏览器标签不退出。图标、菜单和弹窗尺寸由桌面控制。
- **内部协议**。文档只说明平台启动入口。`--config` / `--parent-pid` / `--events` 等
  参数只供 WebUI 与子进程通信，不作为面向用户的 CLI，也不承诺兼容。
- **平台目录**。通过 `common.runtime_dir(root)` 根据 `sys.platform` 选择 `.runtime/win`、
  `.runtime/linux` 或 `.runtime/mac`。Python、Java、MCP、图标和清单都从对应目录读取。
  WebUI 和子进程使用项目解释器。Windows 用 `python/python.exe`，Linux 和 macOS 用
  `python/bin/python3`。Windows 安装包和 Linux Debian 包各带本平台的运行时。`common.resolve_python()`
  忽略 `python=`，禁止回退到 PATH 或其他平台。只有 Windows 缺失时提示运行
  `script\make_runtime\make_runtime_env.ps1`。
- **Linux 本地开发环境**。以单独安装的 CPython 3.14.10（PSF-2.0）为例，许可证在
  `.runtime/linux/python/lib/python3.14/LICENSE.txt`。核对 `python/VERSION.txt` 与解释器及已安装包版本。
  `python/licenses/runtime-constraints.txt` 用于环境页安装，`packages.json` 和
  `THIRD-PARTY-NOTICES.txt` 记录本平台的 WebUI 依赖，排除仅用于训练和微调的包。
- **Linux 发行**。`bash script/make_release/make_release_env.sh` 在本机打包 amd64 或 arm64，
  输出到 `.release/<project_name>-<version>/deb/`。默认要求内置 MCP、同版许可和 JDK 25，
  用 `jlink` 生成 Java 运行时。缺失即报错。仅 `--without-mcp` 省略内置 MCP、Java、Bleak 和 dbus-fast。
  WebUI 托盘独立使用系统库。内置 MCP 的 Linux 托盘与蓝牙后端共用随包 Python 和 dbus-fast。
  完整包比对 MCP JAR 并使用 Java `--dry-run` 验证入口。若 JAR 包含 `py/linux_tray.py`，
  在离线验包时检查该模块和 D-Bus 依赖，不启动服务器或连接桌面。
  `--audit-only` 只读预检，`--skip-build` 复用已核对的入口。Linux 约束排除 WinRT，完整包再合并
  `constraints-linux.txt`。只修改 CPython 发行副本的备用前缀和构建路径，按 RECORD 选择依赖。
  `dpkg-shlibdeps` 计算系统依赖。`check_deb.py` 解包复检、离线测试和验证个人目录初始化后才发布产物。
- **Debian 个人目录**。`/usr/bin/dlw` 使用 `/opt/dlw/.runtime/linux/deb_launch.py`，程序根为 `/opt/dlw`。
  个人根为 `$XDG_DATA_HOME/dlw`（默认 `~/.local/share/dlw`）。`dlw --check` 初始化该目录后退出。
  `common.find_root()` 通过个人虚拟环境识别可写根，`common.resource_root()` 定位安装资源。
  `.cache/`、`properties/`、`model/`、`res/`、`.runtime/linux/default_workspace/` 和 `qqbot/`
  保持工程相对布局。升级不覆盖已有配置和示例目录，不迁移源码工程数据。
- **工作区**。新工作区位于当前平台目录。若对应目录不存在而旧版平铺工作区存在，
  `common.runtime_workspace()` 沿用旧目录。自定义路径保持不变。WebUI 在启动 MCP 前创建默认工作区。
- **依赖安装**。`script\make_runtime\requirements.txt` 定义 LangChain、LangGraph、Pydantic、Tenacity、
  Pillow、websockets、bleak 等运行依赖。`constraints.txt` 锁定直接及间接依赖的版本并标明许可。
  `langgraph-prebuilt` 和 `langgraph-checkpoint` 是直接依赖。只读验证与发行审计都运行 `check_workflows.py`。
  离线测试使用模拟模型、工具和训练步骤，检查事件顺序、故障恢复、子图隔离、转发协议与续训边界。
  `make_runtime_env.ps1` 在同级临时目录安装并检查。切换前将命令行入口指向正式解释器并更新 `RECORD`。
  切换后复检，失败回滚，成功只清理本次备份。
  `-PreserveInstalled` 在同版 Python 上保留本地已装包。`-Plan` 只解析，`-VerifyOnly` 做只读检查。
  `-RefreshNotices` 重建 WebUI 的 Python 许可清单。自动化始终传 `-NoPause`。
  MCP 自行维护许可文件，WebUI 直接展示原文，发行时只做原样复制和一致性检查。
  「环境」页由 `code\core\env_install.py` 在版本约束下安装训练依赖。wheel 兼容性按 `packaging.tags` 判断。
  安装表单按 PyTorch / Numpy / transformers 三行填写；PyTorch 的芯片类型下拉框来自实际可用的
  硬件后端（CPU / GPU NVIDIA / AMD / Apple / XPU 等），CUDA 版本输入框填数字版本
  （CUDA 12.6 / ROCm 6.2），Torch 库版本单独填写。`cu126` 等只做内部映射。
  检测环境只负责芯片类型/加速器版本；同时读取当前已安装版本填入版本框。已安装 torch 时 CUDA
  输入框填入安装包自带的 `+cuXXX` 版本（例如已安装 `2.11.0+cu128` 就填 12.8），ROCm 填
  `+rocmX.Y`，不再被驱动版本覆盖；未安装时才按实际检测处理：NVIDIA 用 `nvidia-smi`，
  AMD 用 ROCm 信息/torch HIP，Apple 用 macOS/MPS，Intel XPU/NPU 用系统视频控制器/PnP，
  NPU/HPU/XLA/MTIA 以已安装 torch 后端为准。CUDA 低于 12.6 时环境页显示
  “未安装-未找到可用的PyTorch版本”并禁止安装；高于 13.4 时按最高支持的 `cu134`
  填入；12.6～13.4 之间按实际版本填入。安装时跳过已安装且版本相同的库。版本输入框留空即安装最新版。
  训练 / 对话 / 桥接服务统一通过 `device_utils.select_device()` 选择设备：CUDA/ROCm → XPU
  → MPS → NPU → HPU → XLA → MTIA → CPU。CUDA/XPU 仅在支持时启用 bf16 自动混合精度，其他情况使用 fp32。
  `make_release_env.ps1 -AuditOnly` 只核对依赖、许可和离线工作流。打包按包元数据与 RECORD 复制
  完整的随包依赖，再以精简后的 Python 复检，不带本地训练包。清单只列 WebUI 用到的包。
  `bin\` 放 WebUI 的 `LICENSE`、`THIRD-PARTY-NOTICES.txt` 和 `licenses\`。MCP 的三项从
  `.runtime\win\` 原样复制到 `bin\.runtime\win\`。Java 模块声明保留在 `java\legal\`。
  Windows 安装包只分发 Windows 运行时，卸载时保留其他平台的目录。
  随包附带 `model\chat_demo` 和 `res\chat_demo`，仓库 README 和 AGENTS 不进发行包。
  项目版权见 LICENSE 首部。
  安装日志落盘到 `.cache\logs\env\install-*.log`，SSE 断开或浏览器刷新后用
  `GET /api/env/log` 回填；环境页实时用 xterm 原样渲染 pip 的 `\r` / ANSI 原生进度条，
  历史日志回填时会去掉进度条刷新的中间帧和 ANSI，只保留最终可读内容，避免窄窗口重放出现残影。
  不额外生成进度条或心跳日志。日志目录按页面隔离：
  `logs\train\` / `finetune\` / `env\` / `server\` / `chat\` / `sign\`。
  WebUI 启动时显示逐项检测进度（Python、RAGFlow、MCP、API 模型、CLI 环境和模型），最后恢复上次打开的页签并等待 Chat/Agent/QQ 页面历史加载完成；RAGFlow 未配置 API Key 时
  只显示未配置，不发网络请求，检测成功后把知识库名称写入环境页并同步 RAG 页知识库列表；
  之后训练、对话、服务启动前不重复自动检测，只有手动【检测模型】、环境页【检测环境】或 RAG 页
  【测试连接 / 拉取知识库】才重新检测。环境页的【检测环境】只检测 Python/加速器，不重复探测
  RAGFlow；RAG 页手动检测会更新环境页的 RAGFlow 状态。Ollama 作为 API 配置放在 API 页。
  训练页和环境页的 xterm 都使用固定视口、由 xterm 自己的 `.xterm-viewport` 滚动，
  外层 `.xterm-log` 不再套第二层滚动，避免滚动条只能单方向拖动。
- **界面主题**：右上角「主题」下拉框支持跟随系统 / 深色 / 浅色，默认跟随系统；
  首次绘制由 `index.html` 头部内联脚本设置，选择结果保存在 `localStorage` 的
  `dlqq-theme`，xterm 配色随主题同步。
- **Linux 布局**。`index.html` 按浏览器平台标记 `html[data-desktop="linux"]`，排除 Android。
  `css/base/linux.css` 在 `theme.css` 前加载，仅在该标记下按窗口宽度适配系统字体、导航、侧栏和表单。
  禁止重复应用设备缩放比例。保留 Windows 原有样式和尺寸。
- **单例**按 Windows 登录会话内的 EXE 文件身份（卷序列号和文件 ID）区分。
  同一文件的快捷方式和硬链接唤起同一实例，独立副本即使版本相同也独立运行。
  托盘和重复启动通过该文件的命名事件通知后端打开自己的带 token 地址。禁止按窗口类、
  版本或固定端口查找其他实例。共用项目目录时，项目数据仍然共享。
- **Windows 生命周期**由托盘管理。右键托盘图标选择「退出」会结束 WebUI 及其子进程。
  关闭浏览器标签后训练照常运行。启动输出写入 `.cache\logs\launcher\launcher-<文件标识>.log`。
- **迁移后重启**时，Windows 和 Linux 托盘模式下的 Python 在 `.cache/runtime/restart-state-<实例标识>.json` 中暂存地址和 token，
  停止子进程和 HTTP 服务后以退出码 75 退出。托盘保留监听套接字和唤起事件（Linux 为管道），交给新 Python 进程。
  直接运行 `python code\webui.py` 时沿用 `restart-state.json`，由 Python 拉起脱离父进程的新实例。
  前端收到 `restarting=true` 后锁定页面，提示刷新或重新打开浏览器。
- **看门狗**：子进程按 `--parent-pid` 每 3 秒用 `ctypes` `WaitForSingleObject` 检查父进程句柄，
  父进程一消失就 `os._exit(1)`（防 webui 被强杀留下孤儿）。
- **Job Object**：子进程还会加入一个 `KILL_ON_JOB_CLOSE` 的 Job，WebUI 进程一消失，内核
  直接杀掉 job 里的全部进程；托盘进程被强制结束时也能兜住，不依赖看门狗轮询。
- **端口**默认为 `127.0.0.1:49134`，也可通过 `--port` 指定。Linux 托盘先判断单例，独占监听后
  将套接字传给后端。只开 `SO_REUSEADDR` 以允许退出后立即重开，禁用 `SO_REUSEPORT`。
  冲突时用 GTK 弹窗询问，前台调试模式才在终端询问。Windows 先判断单例，新实例在创建托盘、
  日志和 Python 进程之前必须用 `SO_EXCLUSIVEADDRUSE` 绑定并监听。端口冲突时显示置顶输入框，
  仅接受 1 到 65535 之间可绑定的端口。禁止自动换端口。取消、关闭或留空回车直接退出。
  Python 继承已绑定的套接字，禁止释放后重新抢占。直接运行 Python 时先绑定，再升级缓存和连接 MCP。
- **安全**：控制台只绑 `127.0.0.1`，每次启动生成一次性 token，`/api/*` 全部校验。

## 四、WebUI 接口约定

改接口时同步更新 `web/assert/js/` 下对应功能目录。页面结构和资源引用由 `web/index.html` 管理。
经典脚本共享全局作用域，按依赖顺序加载，最后执行 `js/app/main.js`。样式保持层叠顺序，
最后加载 `css/base/theme.css`。移动资源后核对引用，离线测试会比对自有资源清单和静态路由内容。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/env` | 查询/检测项目 Python（`check=1` 才 probe；返回 torch/numpy/transformers/pip/CUDA、`system.chip/devices`、最近一次 `system.ragflow` 状态，以及 `system.torch_recommend` 显卡/驱动推荐；环境页不会在这里重新探测 RAGFlow） |
| GET | `/api/env/log` | 返回 `logs\env\` 中最近一份安装日志的**可读历史尾部**（实时进度帧和 ANSI 已清理）和 `running`，用于浏览器刷新后回填环境安装日志 |
| GET | `/api/env/latest` | 查询 PyPI / PyTorch 源的最新 torch、numpy、transformers 版本，并返回实际可用的 PyTorch 构建列表；网络失败时回退到已安装/推荐版本 |
| GET | `/api/licenses?component=webui` 或 `component=mcp` | 返回当前平台目录的相对路径 `runtime`、所选组件的声明、许可文件、Python 包清单和缺失项，默认 WebUI |
| GET | `/api/configs?kind=train` 或 `kind=finetune` | 按类别返回配置和表单默认值，默认训练。训练用 `model` 表示模型名，排除 `resume` |
| GET | `/api/models` | `model\` 下的标准模型目录清单（含是否已签名） |
| GET | `/api/version` | 当前 `project_name` / `version` / `formal` / `channel`；版本后缀含 alpha/beta/rc/preview/dev 时标为预览版 |
| POST | `/api/cli/model` | 按完整 `model` 标识保存 `override`，空对象恢复检测值 |
| POST | `/api/migrate/scan` | 校验来源工程 `path`，识别 schema 2 或 0.1.0 平铺布局，返回分类统计及工作区路径 |
| POST | `/api/migrate/preview` | 接收 `path`、`options`，预检空间并返回冲突、跳过、写入和删除范围及 `revision` |
| POST | `/api/migrate/run` | 在相同参数上增加 `revision` 和 `confirm`（迁移、移动或删除），重新核对后执行。返回分项结果、备份路径和 `restarting=true`，响应后重启 |
| GET | `/api/chat/configs` | 对话下拉用：本地配置 + OpenAI 兼容 API + CLI 的对话模型（带 backend 标记） |
| GET | `/api/service/configs` | 服务页下拉用：本地配置 + OpenAI 兼容 API + CLI 的对话 / 嵌入模型 |
| GET | `/api/mcp/configs` | MCP 服务器配置列表（STDIO / HTTP）+ 上次检测结果 |
| POST | `/api/mcp/configs` | 保存 MCP 服务器配置到 `.cache/config/mcp/servers.json` |
| POST | `/api/mcp/enabled` | 传入 `id` 和布尔值 `enabled`，只更新指定服务器的全局开关，立即连接或断开 |
| GET | `/api/mcp/permissions` | 按 `workspace_id`、`session_id` 查询 MCP 资源权限、操作权限和可选等级 |
| POST | `/api/mcp/permissions` | 同一对 ID，加 `resource_mode`、`operation_mode` 中至少一项。由 MCP 审批，回读后返回实际等级 |
| POST | `/api/mcp/test` | 测试已启用的服务器，禁用时返回 409。`persistent` 为真时才同步已保存服务器的目录 |
| POST | `/api/mcp/detect` | 启动和手动检测只检查已启用的 MCP 服务器，结果写入 `.cache/detection/mcp.json` |
| GET | `/api/openai/configs` | OpenAI 兼容 API 配置 + 模型、工具、思考能力检测结果（不返回 Key） |
| POST | `/api/openai/configs` | 保存 API 配置到 `.cache/config/api/providers.json`，并立即检测模型 |
| POST | `/api/openai/detect` | 启动时检测全部已保存 API 的 `/models`，结果写入 `.cache/detection/api.json` |
| POST | `/api/openai/test` | 只检测当前选中的 API（草稿也可）；已保存配置同时更新状态并返回模型/思考能力 |
| POST | `/api/openai/model` | 保存单个模型的上下文、最大输出、输出字段名、工具能力、输入类型和思考档位映射 |
| GET | `/api/cache` | 返回分类用量、训练指纹、完整性提示、策略和清理预览摘要 |
| POST | `/api/cache` | `policy` 保存策略，清理请求只接受白名单动作和扫描返回的 `revision`，服务端重新核对文件列表 |
| GET | `/api/sessions` | 会话列表；`?id=` 返回单个会话；`?id=&history_page=1&history_turns=5&history_before=<n>` 只返回最近 5 个用户轮次及 `history_total` / `history_start` / `history_has_more` / 用户轮次 `history_outline`（也兼容旧的 `history_limit=<消息条数>`）；`?kind=chat\|agent&workspace=` 过滤；Agent 会话带 `running` 表示后端仍有轮次在后台执行 |
| POST | `/api/sessions` | 保存会话（历史、模型、MCP 总开关与多服务器选择、工具、思考等级、Agent 工作区、排队消息 `queue`）；带 `history_start` 时与旧历史前缀合并，支持懒加载分页；`mcp_servers` 是启用服务器 id 列表，`mcp_tools` 按服务器保存工具勾选，`mcp_available_tools` 保存上次看到的完整工具目录用于判断新增/移除；`tool_snapshot` 是后端专用工具声明快照，普通保存不能覆盖；assistant 历史项可带仅 UI 使用的 `steps`（上下文注入/思考/工具/回答分段），发送模型前会被剥离 |
| POST | `/api/sessions/import-dsh` | 请求体为 DSH v4 导出的会话 ZIP；`workspace_id` 指定目标工作区，`name` 为原始文件名。返回导入统计和会话元数据；图片复制到 `.cache/sessions/agent/<wid>/<sid>/media`，由 `GET /session-media/<会话>/<文件>` 提供懒加载 |
| POST | `/api/sessions/delete` | 永久删除会话；请求体必须带 `confirm_workspace` 和 `confirm_name`，分别与会话所属工作区名称、会话标题完全一致才执行；同时清理该会话的附件、DSH 导入媒体和 checkpoint |
| POST | `/api/sessions/rename` | 会话改名 |
| POST | `/api/sessions/move` | 把 Agent 会话移动到另一个工作区 |
| POST | `/api/attachments` | 输入区粘贴/选择的 `.txt` / `.md` 文本写入 `.cache/sessions/…/<会话 ID>/attachments/<uuid>.<ext>`，返回缓存文件的绝对路径、名称和大小；单文件上限 1MB |
| POST | `/api/attachments/check` | 接收草稿的 `paths`，仅校验会话或草稿附件目录中的文件，返回 `items[{path, resolved, ok}]` |
| GET | `/api/workspaces` | Agent 工作区注册表（路径、标题、默认工作区） |
| POST | `/api/workspaces` | `action=add` 添加绝对路径工作区；`rename` 改名，默认工作区拒绝改名；`delete` 删除非默认工作区，必须带 `confirm_name` 和 `confirm_path`，分别与工作区标题、绝对路径一致；删除前把该工作区的 Agent 会话迁入默认工作区 |
| POST | `/api/workspaces/pick` | 弹出本机原生目录选择窗口，返回绝对路径 |
| POST | `/api/mcp/restart` | 手动重连已启用的 MCP 服务器并刷新工具列表，禁用时返回 409 |
| GET | `/api/rag/config` | 读取 RAGFlow 连接配置（不返回 API Key，只返回 `api_key_env` 和 `env_ready`） |
| POST | `/api/rag/config` | 保存 RAGFlow 地址 / 端口 / API Key 环境变量名 / 超时 / 返回片段数 / 默认知识库 / 检索大模型 / 工作流到 `.cache/config/rag/ragflow.json`（不保存 Key 本身） |
| POST | `/api/rag/test` | 连接 RAGFlow 并返回 `/api/v1/datasets` 知识库列表；请求体可带草稿配置，API Key 从进程环境变量读取 |
| GET | `/api/rag/models` | RAG 页「大模型检索」下拉用：返回可用的 OpenAI 兼容 API / CLI 对话模型（不返回 Key） |
| POST | `/api/rag/llm_retrieve` | 按工作流用指定 API / CLI 大模型改写/复核检索结果，再调用 RAGFlow 检索并返回命中片段；不生成回答、不写入会话；每次调用写一条流程日志 |
| GET | `/api/rag/logs` | 返回最近的大模型检索流程日志（`limit` 可选），供 RAG 页「日志」页签展示 |
| POST | `/api/rag/logs/clear` | 清空 RAG 检索流程日志 |
| GET | `/api/rag/probe` | 探测 RAGFlow 环境变量、地址和知识库连通性，返回 `datasets` 名称/ID 列表，更新环境页缓存的 RAGFlow 状态；WebUI 启动和 RAG 页手动检测使用 |
| POST | `/api/rag/retrieve` | 调用 RAGFlow `/api/v1/retrieval` 测试检索，返回命中片段 |
| GET | `/api/agent/configs` | Agent 可用模型、已启用的 MCP 服务器、`disabled_servers` ID 列表和检测结果 |
| GET | `/api/agent/tools?server=<id>` | 获取某个 MCP 服务器的工具（供 Agent 多选）；每项同时返回原始 `name` 和模型侧 `public_name`（`mcp__<serverName>__<rawName>`） |
| POST | `/api/agent/chat` | Agent 工具循环，SSE：`meta` / `inject` / `steer` / `compaction` / `context` / `reasoning` / `tool_pending` / `tool` / `tool_result` / `token` / `done` / `error`；API 和 CLI 模型的 `done.usage`/`done.session_usage` 带本轮和会话累计统计，`compact=true` 时手动压缩；`servers` 为本次启用的多台 MCP 服务器 id 列表（旧前端只传 `server`），`mcp_enabled=false` 时不发送任何服务器和 `tools`；`meta.servers` / `meta.tool_errors` 返回服务器名和加载失败信息；`inject.items` 只在本轮真正追加 AGENTS.md / runtime-context / 时钟快照 / 工具目录变化 / 模型切换，或首次/更新系统提示词、工具定义时发送，描述新增的上下文内容和“首次注入/已更新/新快照/模型切换”标签；`compaction` 表示自动压缩 running/none/error 进度，最终结果仍通过 `inject.items`（`kind=compaction`，带同一 id）显示；`steer` 表示运行中插话消息已注入当前步骤边界 |
| POST | `/api/agent/inbox` | 运行中 Agent 的插话收件箱：`session_id` + `content`（字符串或 OpenAI content 数组）+ 可选 `ts` / `request_id`；当前轮次仍接受插话时返回 `accepted=true, placement=steering, id=<稳定ID>`，否则 `accepted=false, placement=queue`，由前端转为排队；同一内容同时插话按 id 对账 |
| POST | `/api/agent/stop` | 显式停止某个 Agent 轮次：请求体 `session_id`；设置该轮次取消标志，后台循环在步骤边界落盘并结束，返回 `stopped` 和尚未 claim 的 `pending_steering`。浏览器关闭 SSE 不等于停止 |
| GET | `/api/qq/config` | 读取机器人配置、Agent 模型、QQ 根目录、聊天工作区树和运行状态 |
| POST | `/api/qq/config` | 保存环境变量名和 QQ 服务配置 |
| POST | `/api/qq/default-model` | 保存「新会话默认模型」及思考等级；之后新建的 QQ 会话和新建工作区的第一个会话使用这组设置，已有会话保持不变 |
| POST | `/api/qq/session/model` | 按工作区和会话 ID 保存模型路由名。旧会话优先恢复最后实际请求的模型，其次使用旧配置。新建会话使用「新会话默认模型」，入站消息固定使用接收时的会话和模型 |
| POST | `/api/qq/session/allowed-models` | 保存会话可选模型列表；空列表表示不限制。当前模型不在新列表时自动切换到第一个允许模型 |
| QQ 指令 | `/model [编号或名称]` | 在 Agent 调用前处理。编号对应本会话最近展示的分页列表；只列出会话可选模型，切换复用校验、保存和界面通知 |
| QQ 指令 | `/model thinking [等级]` | 列出或设置当前会话模型支持的等级。与页面共用 `/api/qq/session/model` 的校验逻辑；模型与等级一起持久化、继承并传入 Agent 请求。旧记录缺少等级时读取为 default |
| QQ 指令 | `/permission` | 查询当前工作区权限。`/permission resource [等级]`、`/permission operation [等级]` 分别列出或设置等级。`/permission <资源等级> [操作等级]` 可一并设置。别名 `/perm`、`/权限` |
| QQ 指令 | `/reply off\|read\|at\|all [条数]` | 设置本会话回复模式：off 忽略普通消息，read 只存历史，at 仅在 @/@all 时发送历史+当前，all 达到阈值或 @ 时立即发送 |
| QQ 指令 | `/history <条数> <Byte>` | 设置每会话历史消息上限；先按条数截断，再按 UTF-8 内容字节减少条数，至少保留 1 条 |
| QQ 指令 | `/show simple\|reply <all/final>\|tools <error/noerror>\|think\|all` | 控制发送到 QQ 的显示等级；simple 仅允许 `qq_send_reply` 工具主动发送 |
| QQ 指令 | `/stop`（也接受 `/停止`） | 无需 @，按当前聊天的选中会话取消对应的 Agent 轮次，停止后不补发回复 |
| QQ 指令 | `/help` | 列出所有 QQ 指令；回复附带可点击填入输入框的指令按钮 |
| GET | `/api/qq/workspaces`、`/api/qq/history` | 读取 QQ 工作区树；按工作区与会话 ID 校验归属后读取历史。`/api/qq/history` 支持 `history_page=1&history_turns=8&history_before=<索引>`，返回分页历史和用户轮次大纲 |
| SSE | `qq-inbox` | 按工作区和会话 ID 通知待注入消息变化。用 `/api/qq/history?workspace=<wid>&session=<sid>&pending_only=1` 只读获取 `uninjected`，不领取插话、不下载附件 |
| SSE | `qq-turn` | 按工作区、会话、轮次 ID 和序号推送思考摘要、回答增量、工具状态及插话。`commentary` 标记独立进度消息，`tool.tool_id` 标识本轮内的一次调用。仅在领取插话后通过 `steer` 推送正文和插话 ID。页面重连或序号跳跃时通过 `/api/qq/history` 补齐运行中的轮次 |
| POST | `/api/qq/root`、`/api/qq/session` | 移动根目录（`mode=none/overwrite/skip`；`none` 只切换路径，`overwrite/skip` 选择同名文件策略；`keep_source` 决定复制后保留旧目录还是移动后删除，默认 true；`keep_failed` 仅在移动时决定覆盖失败或被跳过的文件是否留在旧目录，默认 true；旧目录删除尽力而为，删不掉的保持原样；`force` 允许使用没有 `.dlqq-qqbot` 标记的目标目录并写入标记）；在选定聊天新建或切换会话 |
| POST | `/api/qq/workspace/name` | 保存工作区显示名；留空恢复 QQ 事件提供的群名或私聊昵称。子目录始终以目标 ID 命名 |
| SSE | `qq-workspace-name` | 网关收包或后台资料查询发现名称变化时更新树，不重载会话历史。启动和打开 QQ 页时按已登记的目标 ID 刷新，群/私聊查询按各自限频合并排队 |
| POST | `/api/qq/session/rename`、`/api/qq/session/delete` | 按工作区与会话 ID 修改树中标题或删除非当前、空闲的会话。删除校验工作区与会话名称，保留其余会话编号；登记待清理项后清理历史 |
| POST | `/api/qq/start` | 启动 QQ 官方机器人 WebSocket 服务；QQ 消息交给本机 Agent，可调用内置/MCP 工具 |
| POST | `/api/qq/stop` | 停止 QQ 机器人服务 |
| GET | `/api/qq/logs` | 返回 QQ 会话/运行日志（`since` 可选），供 QQ 页刷新回填 |
| POST | `/api/qq/logs/clear` | 清空 QQ 页日志 |
| GET | `/api/corpora` | `res\` 下的语料目录（文件数、体积） |
| GET | `/api/train/status`、`/api/train/log` | 进程状态、退出码、配置、输出位置与总步数。日志快照返回 `log`、`raw` 和 `offset` |
| POST | `/api/train/pick`、`/api/train/check` | 只选择语料目录。按 `updates` 预检表单，返回文件数、总大小、输出目录、`resume_step`、`resume_error` 和可选的 `environment_error` |
| GET | `/api/finetune/models?source=hf` 或 `source=ollama` | 枚举项目模型目录或本机 Ollama 清单 |
| GET | `/api/finetune/status`、`/api/finetune/log` | 当前任务、退出码、输出位置、独立日志尾部 |
| POST | `/api/finetune/pick`、`/api/finetune/check` | 本地选择框（`purpose=hf/gguf/corpus/data`），按 `updates` 预检文件和依赖 |
| POST | `/api/finetune/start`、`/api/finetune/stop` | 核对已保存的 `config` 并启停独立进程，训练、微调和安装互斥 |
| GET | `/api/server/status` | 桥接服务状态与端口 |
| GET | `/api/events` | SSE 包括 `train-raw`、`finetune-raw`、`server-log`、`server-chat`、`server-embedding`、`env-raw`、`mcp-status`、`mcp-permissions`、`qq-log`、`session-title`。xterm 渲染保留 `\r` 的训练、微调和环境输出。MCP 状态事件通知断连、重连或目录变化，权限事件通知对应工作区刷新。标题生成完成后推送会话元数据 |
| POST | `/api/config/save` | `kind` 默认 train，按 `name` 保存 `updates`。传入 `expected` 时先比较原始键值，变化时返回 409。两类配置均支持 `create=true` 排他另存 |
| POST | `/api/env/install` | `finetune_only=true` 只安装微调扩展。常规请求用项目 Python 安装 torch / numpy / transformers；`torch_type=cpu|gpu|xpu|auto`，`torch_version` / `numpy_version` / `transformers_version` 可留空；`torch_index` 支持 `auto` / `cpu` / `xpu` / 任意 `cuNNN` / `rocmX.Y` / wheel 索引 URL；Apple MPS 用空 index 走默认 PyPI；原始输出走 `env-raw` |
| POST | `/api/env/stop` | 停止正在运行的依赖安装，连同 pip 子进程树一起强制结束；返回 `stopped` |
| POST | `/api/train/start`、`/api/train/stop` | 按 `config` 和布尔值 `resume` 启停训练。启动时传入的 `updates` 经转换后必须与磁盘配置一致 |
| POST | `/api/chat` | 本地字符模型传 `config + text + history`（可选最近 8 轮完整文本问答），API、CLI、Ollama 传 `config + messages`。支持联网的模型每轮最多执行一批联网工具。返回 SSE 事件 `context` / `compaction` / `inject` / `meta` / `reasoning` / `token` / `tool` / `tool_result` / `done` / `error`。`web_search=true` 时向支持工具的 API / Ollama 模型提供 `dlqq-mcp` 的 `dlqq_deepseek_web_search` 和 `dlqq_deepseek_web_fetch` 工具定义，由模型发起工具调用，结果以 tool 消息返回后继续回答。固定以当前平台的 Agent 默认目录作为 MCP 工作区。系统提示词/时间只在首次或变化时注入，工具定义/变更只在开关或 schema 变化时注入。工具失败只返回失败结果并继续回答 |
| POST | `/api/server/start` `server/stop` | 启停桥接服务 |
| POST | `/api/sign` | `mode=compute|verify`，跑签名工具 |

- 桥接服务每次完成对话会往 stdout 打一行 `@@EV@@ {json}`（`--events`），
  webui 读线程按前缀识别后转成 SSE `server-chat`，页面「服务」页据此显示问答；
  embedding 成功时转成 `server-embedding`，在「向量」子页显示摘要。
- SSE 用 `data: <json>\n\n`，一条连接一个线程；新增长连接接口要考虑线程上限。

## 五、配置文件（properties）约定

- **语法**：一行一个 `key=value`，`#` 开头是整行注释。
- **禁止行尾注释**：解析器按 `split("=", 1)` 取值，行尾注释会被当成值。
- **配置隔离**。`common.config_path` 按 `kind` 选择 `properties/train/` 或 `properties/finetune/`，
  文件名不能带路径。对话和桥接服务的字符模型只读取训练配置。旧版平铺配置迁入 train，已有分类按原位置迁移。
- **训练配置**。`chat_demo` / `dlqq_exam` / `dlqq_llm` / `dlqq_poem` 的键、顺序和分节一致，
  表单从 `code/training/train.py` 的 `CONFIG` 读取默认值，将 `out_path` 转成 `model`。切换页签与状态轮询不能覆盖草稿。
  `webui_training.py` 复用 `train.validate_settings` 和 `training_records.list_corpus_files`，不读取语料正文或权重。
  预检先列文件并核对依赖，按 `training_checkpoint.check_resume_settings` 检查断点元数据。无可用断点不影响从零训练，实际恢复时仍须通过完整校验。
- **微调配置**。按 `finetune_sources.Settings` 校验，拒绝未知参数。`--check-config` 只校验参数和建图。
  预检只查本地清单、模型文件、语料路径和依赖，`finetune_engine.py` 才会加载权重。
  GGUF 必须解量化。LoRA 和全量模式共用微调图，问答只训练回答。微调扩展由用户在环境页按需安装，
  不随包分发，不改已安装的 torch、numpy、transformers 版本。外部底座优先使用原生聊天模板。
  项目字符底座的问答必须复用 `dlqq-chat-v1`。缺少专用 ID 时仅支持纯文本微调，禁止扩词表或回退到中文前缀训练。
- **保存规则**。更新用 `common.save_properties` 保留注释、空行和顺序，备份到 `.cache/config/backups/<kind>/`。
  训练和微调的另存操作都只新建配置，禁止覆盖同名文件。另存训练配置不改变模型名称。
- **不再有 `python=` 键**。解释器固定为当前平台的项目 Python，旧配置里遗留的
  `python=` 只会被忽略，不参与任何解析。
- **续训由界面决定**。【从零训练】不读已有参数。【继续训练】传 `resume=true`，训练配置文件里的 `resume` 无效。

| 键 | 含义 |
|---|---|
| `data_path` | 语料**目录**（相对工程根） |
| `data_format` / `q_field` / `a_field` | 数据格式及成对指定的问题和回答字段 |
| `prompt` | 训练结束时的采样提示 |
| `model` | 模型名，自动落到 `model\<名字>\` 标准 HF 目录 |
| `cache_dir` | 切词缓存根目录（默认 `.cache`），每组写入 `training/<指纹>/` |
| `chat_mode` / `chat_temperature` / `chat_top_k` / `chat_repeat_penalty` / `chat_max_new` | 对话参数，加载时读取 |
| `n_layer` / `n_head` / `n_embd` / `block_size` / `batch_size` | 结构、窗口和每个微批的样本数 |
| `max_iters` / `eval_interval` / `eval_iters` | 步数与评估节奏 |
| `lr` / `warmup_iters` / `lr_decay` / `min_lr_frac` / `weight_decay` / `grad_clip` / `dropout` / `seed` | 优化 |
| `grad_accum` / `grad_checkpoint` | 等效 batch / 省显存 |
| `save_every` / `keep_best_checkpoints` / `keep_forced_checkpoints` / `save_dtype` | 定时存档 / 最优存档上限 / 强制存档上限 / 存档精度 |
| `max_vocab` / `val_frac` | 字符表容量和按问题或正文分组留出的比例 |
| `qa_ratio_start` / `qa_ratio_end` / `qa_ramp_start` | 混合语料抽问答批次的起止概率与过渡起点 |
| `qa_focus_kinds` / `qa_focus_ratio` | 优先问答类型和它在问答采样、评估中的权重 |

## 六、运行时行为（改代码前先理解）

**本地存储（v0.1.1-alpha.1）**。WebUI 启动时先升级 `.cache`，`version.json` 记录布局版本 2。
配置在 `config/{api,mcp,qq,rag}/`，配置备份在 `config/backups/`，检测结果在 `detection/`，
工作区注册表在 `workspaces/{agent,qq}.json`。迁移时按原指纹成组移动 `data.bin` 和 `meta.json`。
训练复用前核对布局、指纹参数、分组偏移和文件总长度。单文件原子写入使用 `cache_layout.atomic_json`，临时文件放在同卷的 `temp/`。
分类日志在 `logs/`。CLI 和 QQ 实时日志仍在内存中。跨工程迁移支持 schema 2 和 0.1.0 平铺布局。
旧版按应用版本或无版本备份的缓存特征识别。允许从目标 `.ai_res/temp/` 下的独立备份迁入。
转换旧会话复用 `session_store.split_parts`，清理来源前检查全部目标分片。只在目标转换，禁止扫描时原地升级。
原地启动升级独立处理，迁移重启时跳过自动清理。

迁移接口的 `options` 只含勾选的 `model/res/properties/chat/agent_nondefault/agent_default/qq/cache/config/dlqq`。
`dlqq` 默认关闭，按相对位置迁移 `.dlqq/`、旧版 `.runtime/.dlqq/` 和当前平台的 `.runtime/<平台>/.dlqq/`，排除 `.lock` 和 `.lck`，禁止解析或记录敏感内容。
每项按 `mode=copy|move`、`conflict=skip|overwrite`、`failed=keep|delete` 控制，默认复制、跳过、保留。
仅移动允许显式删除失败或跳过的源文件。只清理快照中未变化的普通文件，组提交前检查路径和冲突。
会话、附件、媒体与 sidecar 成组迁移。非默认工作区严禁迁移项目文件。
仅默认工作区和 QQ 可传独立的 `files` 子策略，QQ 共用根目录时保持文件不变。
`cache.include` 可选 `training/logs/detection`。配置按白名单处理，排除草稿、临时文件、重启状态和备份。
覆盖前按需备份到 `.cache/backups/migration/`（模型、语料和缓存除外）。迁移与其他 POST 写入互斥。

会话使用 `sessions/chat/<sid>/`、`sessions/agent/<wid>/<sid>/`、`sessions/qq/<wid>/<sid>/`。
列表只读 `metadata.json`，加载时合并 `history.json`、`context.json` 和 `queue.json`。
通过 `SESSION_STORE` 读写，先暂存到 `.writing`，发布为 `.commit` 后可在重启时补完。
旧会话 JSON 转换后保存在 `backups/legacy/`。附件和媒体跟随会话移动，草稿使用 `sessions/drafts/<sid>/`。
中断恢复文件单独保存在 `runtime/agent/`。

清理策略使用 `config/cache.json`。启动自动清理默认关闭，启用后只处理超期或超容量的训练缓存、
超出保留份数且未占用的分类日志和 `temp/` 下过期的 `.tmp`。训练天数和 GiB 默认 0（不限），
每类日志保留 20 份，临时文件保留 7 天。检测结果仅手动清理。WebUI 训练期间禁清训练缓存。
配置、工作区、会话、附件、媒体、备份和恢复数据禁止纳入清理白名单。

**训练日志与进度**。`/api/train/log` 只读 `logs\train\`，`/api/finetune/log` 只读 `logs\finetune\`。增量分别由 `train-raw` 和 `finetune-raw` 推送。
`web/assert/js/training/logs.js` 的 `createRunLog` 按日志名区分任务。快照的 `offset` 与增量的 `start`、`offset` 均为 UTF-8 字节位置。回填期间暂存增量，去重后衔接，发现缺口重新读取。
`training_engine.py` 用回车帧报告已完成的更新步数，不额外执行评估。`training.js` 处理分块和回车，只用最近最多 100 个真实评估点画曲线。定时存档不计为新评估。
环境、服务、对话、签名日志分别在 `logs\env\` / `server\` / `chat\` / `sign\`，
各页面只读自己的目录，不再从同一个平铺目录按文件名猜。

**语料与缓存**。`training_records.py` 逐条解析正文、问答和多轮 `messages`。按规范化问题、整段对话的首问、
正文记录或文本分段确定留出集。系统提示、思考和不同回答不改变同一问题的分组。`training_data.py` 只从训练侧统计正文字符。
训练缓存 `layout=3` 的指纹包括 `dialog_format`、文件相对路径、大小、修改时间、格式、编码、问答字段、`max_vocab`、`val_frac` 和优先类型。
`data.bin` 先存 uint16 字符编号，再按组存 uint64 的位置、提示长度和目标长度。训练用 `np.memmap` 只读映射。
语料分批处理，索引和洗牌数组随窗口数增长。不得把旧布局视为有效样本。

**对话模板**。训练、预览、对话、桥接和项目字符微调共用 `character_dialog.py` 的 `dlqq-chat-v1`。
问答使用 `messages` 的 `role/content` 或成对字段。开头可有一条 `system`。正文清除内部控制字符，保留可见示例。
问答词表预留 6 个单字符 ID，`system`、`user`、`assistant`、`reasoning`、`final` 和 `end`。纯文本不预留。
仅接受助手或问答行的显式 `reasoning_content` 文本，也识别 `reasoning`、`thinking`、`think`。缺省直接学习 `final`。
每轮目标为可选的思考标记和标注、最终回答标记和正文、一个结束符。历史只保留问题和最终回答。按训练和验证分组记录有效思考标注数。

**损失与采样**。正文连续预测。问答按样本切窗，长回答保留前文，每个目标只计分一次。`WindowPool.padded`
只将目标左移一位，提示（包括助手角色）和右侧填充用 `-100` 排除。只投影有效位置，按有效目标数加权，日志按进程统计有效目标和含结构标记的回答目标。
各组每轮洗牌不放回，问答在随机抽出的 8 批内按长度组批，再打乱批次顺序。`dlqq_llm` 前 60% 步数按
20% 概率抽问答，随后 20% 线性过渡，末 20% 保持 80%。问答优先抽 `BELLE` 和 `OpenQA`，独立语料只用可用组。

**评估**。固定窗口，评估不推进训练游标。优先按问答组权重汇总回答损失选最佳，正文单列，纯正文按正文损失选。
错配对照只交换当前问题，给定 `final` 比较同一位置的最终回答前缀，排除历史和思考。用错配减原题损失，仅作诊断。禁止以训练题、训练预览或错配差宣称泛化能力。

**训练图**。配置来源为 `train.py` 的 `CONFIG`。导入和 `--check-config` 都不能加载语料、权重或启动训练。
`training_engine.py` 持有模型、优化器、调度器和映射。图状态只存步号和指标。步号为已完成的优化器更新数。
到达评估、定时存档或最后一步时处理相应事件。首次事件和最后一步均在更新后验证。短样本不改变 `block_size`。

**存档与续训**。输出须在 `model/<名字>/`，排除 `finetune` 和链接。最佳模型只导出推理文件，`save_dtype` 不改变训练参数。
续训断点保留训练精度，最后写 `trainer_state.json`。同一步最佳和定时存档共用一份，保留规则取并集，仅清理同一轮的断点。
根目录和断点的 `meta.json` 保存 `chat_template` 格式及标记到 ID 的映射。`training_checkpoint.py` 核对 `dlqq-scratch-v3`、运行标识、输出目录、语料指纹、字符表、训练设置和权重摘要。各组游标总数必须与已完成步数、批量和累积次数一致。
恢复模型、优化器、调度器、随机状态与各组游标，拒绝旧格式、不匹配和仅有推理权重的目录。可调大 `max_iters`。

**对话参数**。显式参数优先，其次是 `properties/train/<配置名>.properties`、`meta.json` 和默认值。
网页、命令行和桥接服务共用 `character_dialog.py`。网页和命令行最多提供最近 8 轮完整文本记录。
窗口优先容纳当前问题、能放下的完整系统提示及最近整轮，超长问题保留首尾。加载时核对模板与字符表，纯文本导出固定为续写。常驻进程不能跨请求私存历史。

**API（OpenAI 兼容，含 Ollama）**。`openai_client.py` 只用标准库实现 Responses、Chat Completions、models 和
embeddings 请求。配置保存在 `.cache/config/api/providers.json`，只保存 `name` / `base_url` / `api_key_env`；
`api_key_env` 可为空，空值时不发送 Authorization，供 Ollama 等本地服务使用。
模型不由配置指定：WebUI 启动时和 API 页手动检测都会请求 `/models`（不消耗生成 Token），
Ollama 配置还会用 `/api/show` 补齐类型、工具、思考和上下文。每个模型用
`api:<配置id>/<模型>` 作为 id。Chat 和 Agent 只用 `chat`，服务页还列 `embedding`。
官方专用接口的 `special` 型号仅在 API 目录展示。桥接服务代理 `/v1/chat/completions` 和 `/v1/embeddings`。
CLI 模型也出现在服务页和 `/v1/models`，由桥接服务调用 `cli_client.reply`，只返回最终文本，
不支持工具调用。RAG 的大模型改写/复核同时支持 API 和 CLI。
Ollama 配置的聊天超时为 600 秒，其他供应商为 300 秒；Ollama 长时间思考不应被 300 秒误断开。

**官方 OpenAI 的适配范围**。`openai_models.official` 只匹配主机 `api.openai.com`。
`/models` 和旧检测缓存都按原 ID 补充已知规格，日期快照和 Healthcare 变体继承基础型号。
手工值优先于上游声明和规格表。旧表单写入的 `null` 恢复预设，完整的旧标准组合
`off/low/medium/high/xhigh` 在型号支持时补上 `max`，保留其他自选子集。
新保存的 `reasoning_configured` 记录显式禁用或自定义选择。搜索模型名忽略大小写、空白、连字符和下划线。
QQ 仍先按会话限制筛选。不要用供应商显示名或第三方服务的模型 ID 触发官方逻辑。

`open_webui_chat` 对表内 GPT-5 和 GPT-6 推理型号使用 `/v1/responses`、`store: false`、
`max_output_tokens` 和 `reasoning.effort`。支持显式关闭的型号把 `off` 映射为 `none`。
`openai_responses.Turn` 只在本轮内存保存工具调用前的有序输出和加密项。完成事件确认前不得执行工具。
桥接服务直接转发外部 Chat Completions 请求。模型能力采用自动检测和手工覆盖。

- 上下文、最大输出：检测不到时界面显示“未知（供应商默认）”，内部使用保守预算；
- Chat Completions 模型的 `output_field` 指定输出预算的顶层请求字段。官方默认发送
  `max_completion_tokens`，其他服务默认 `max_tokens`，也可自定义。流式对话、Agent、QQ、
  上下文摘要和 RAG 的对话请求在发送时使用同一套字段映射。
- 工具能力：`tool_use` 为 `native` / `none` / `unknown`，不再按模型名猜；
  Agent 允许 `native` 和 `unknown`，只隐藏明确 `none`；
- 输入类型：`input_modalities` 至少 `text`，可增加 `image`；
- 思考：`reasoning_efforts` 是“档位 → API 参数值”的映射，`off` 为 `null`；
  界面另提供 `default`（Default，不传任何思考参数），与显式 `off` 区分；
  未知模型不再伪造四档。
  自定义档位保留名称的大小写，对话、Agent 和 QQ 按名称查找对应的 API 参数值。

API 页点击模型行可手工覆盖上述字段，保存在 `.cache/config/api/model_overrides.json`，
自动检测不会覆盖手工值。上下文上限从 `/models` 的 `context_length` / `context_window` /
`max_model_len` 等字段读取。

**上下文预算与压缩**

- `ContextWindow` 统一检查对话（含联网工具前后）、Agent 和 QQ 的 API / CLI 请求。按实际发送的消息、前缀、工具和图片估算。Codex 用 `usable_context` 和 `codex_prompt`，Responses 按投影后的 `input`、`tools` 和本轮重放项计数。ASCII 每四个字符约一 token，非 ASCII 每字符约一 token，图片每张约 1200。按模型保存 `token_scale_model` 与 `token_scale`，用实际输入量平滑校准。Codex 从 `turn.completed.usage` 读取总输入、缓存读和输出，缓存读已经包含在输入中。
- 在可用窗口的 80% 与扣除输出预算和安全余量后的输入预算中取较小值作为阈值。API 为输出最多预留半个窗口，保留小于 1024 的用户设置。`context` 事件返回 `threshold` 和 `limit`。超过阈值先裁剪超过 8192 字符的工具结果。普通文本保留开头 4096 和末尾 1024 字符。`model_tool_row` 为原生 JSON 记录保留 `_dlqq_tool` 来源标记，`history_excerpt` 复核工具名后在 5120 字符内按字段裁剪并标记 `data.truncated`。`wire_messages` 不向供应商发送来源标记。仍超限时为近期历史预留约 16% 的空间，按完整工具组分段摘要。每段带上前段检查点并独立核算预算。API 摘要沿用对应接口和工具定义，Codex 单独调用同一模型且不挂载宿主工具。摘要调用不得执行工具。
- 保留本轮实际用户输入、恢复和运行中注入的插话以及最新待处理工具组。摘要不可用时按完整组裁剪。重注入的工作区、指令和时钟也计入预算。发送前复核，必要内容超限时明确报错。只有上游报告上下文溢出、当前步骤无可见输出且请求确实变短时，才重试该模型步骤一次。禁止重放已执行的工具。
- 对话页的 `chat_checkpoint` 只保存替换的历史前缀，用模型标识和原消息前缀摘要校验，在合并分页历史后复用。浏览器保存和分页读取不得覆盖或回传此字段。Agent 和 QQ 继续用 `model_history` 及运行时检查点保存压缩结果，界面历史独立保留。三个页面使用同一压缩进度卡片，按 ID 替换为最终结果，展示压缩前后估算量。
- 系统提示词、上下文注入和共享压缩提示词使用中文。输出语言跟随会话的主要语言。
摘要默认使用中文结构（主要请求与意图、关键技术概念、文件与代码、错误与修复、待办任务、当前工作、下一步、关键上下文），非中文对话可翻译章节标题并保持结构；文件路径、命令、报错和标识符保持原样；摘要通过
`inject.items`（`kind=compaction`）显示为 DSH 风格 marker：折叠显示压缩项数和估算 token，
展开后 Markdown 渲染摘要；手动 `/compact` 同样显示。工具结果裁剪和历史裁剪也使用该 marker，
但分别显示“工具结果裁剪 / 历史裁剪”；只有 `prune` 不生成摘要、不清上下文快照、不重注入。
Agent 使用 API 或 CLI 模型时，输入框支持 `/compact`，也可从输入框【＋】→「压缩上下文」
执行同样的手动压缩。手动压缩先显示“正在压缩”卡片，完成后同一张卡片更新为摘要/裁剪结果；
手动压缩只在空闲时可用，运行中由自动压缩在步骤边界执行。摘要压缩重注入工作区、当前时间和
工作目录下所有 `AGENTS.md` / `CLAUDE.md`；仅工具结果裁剪不注入这些上下文。
Agent 的 `max_tokens` 默认 256K（有模型输出字段时用模型值，并受上下文限制），它不是上下文上限；
单轮输出上限和上下文窗口分开计算。Chat / Agent 输入框下方的状态栏显示按字符数估算的上下文
占用率圆环、本轮和会话的缓存命中率（并列显示），以及本轮和会话的输入/输出 token；三项固定显示，缺失值显示“—”，
配置刷新/模型切换不能清空当前会话统计；点击任一项弹出详情，输出上限不再
默认平铺。Agent 实际请求模型变化时追加一条 DSH 风格
`[模型已切换：...]` 上下文并显示「模型切换」卡片；只改思考档位不追加。切换模型后
旧模型的当前轮上下文占用、缓存和 token 不继续用：本轮统计清空，按新模型窗口重新估算；
会话累计 token 保留，但跨模型缓存命中显示“—”。Ollama 不返回缓存命中字段，命中率显示
“—”，不能伪造 0%。图片按固定视觉 token 估算，不按 base64 字符数计费。流式回答按约 100ms 节流解析
Markdown（先不跑 KaTeX，公式显示为 `$...$` 原文），结束后再做一次完整渲染。API 模型完成一轮后
显示 provider 上报的
本轮和会话累计 token（输入、输出、缓存命中/未命中）及命中率，公式为
缓存读 /（未缓存输入 + 缓存读 + 缓存写）；兼容 DeepSeek
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 和 OpenAI
`prompt_tokens_details.cached_tokens`，Agent 多步按 token 加权；无缓存字段显示“—”，
本地模型和没有缓存统计的 Ollama 不显示。会话累计写入会话 JSON 的 `usage_totals`，重新
打开会话后仍保留。流式请求对非 Ollama API 尝试
`stream_options.include_usage`，代理不支持时自动去掉重试一次。

**CLI 模型设置**保存在 `.cache/config/cli/model_overrides.json`，按模型叠加到检测结果。区分 `context_window`、`max_context_window` 和有效比例。手动上下文通过 `model_context_window` 传给 Codex。对话、Agent 和 QQ 共用输出预算，未知时预留可用窗口的四分之一，上限 256K。没有可选档位时，模型菜单提示使用模型默认思考等级。生成按子进程输出刷新静默计时，默认 1800 秒，0 关闭。目录检测单独限时。

**工作区权限**。Agent 输入区和 QQ 会话栏共用 `permissions.js`。启动恢复、切换会话和收到 `mcp-permissions` 时从服务器取值。`webui_permissions.py` 校验归属并从注册表解析路径。界面、QQ 指令和模型调用共用 `tools/call` 的 `params._meta`，传入 `dsh/sessionId`、`dsh/agentId` 和绝对路径 `dsh/workspace`。用 `dlqq_workspace_permission_get` 加空参数读取 `resource_mode` 和 `operation_mode`，包括 `chat` 模式。用 `dlqq_workspace_permission_set` 仅提交变更项，提权由 MCP 审批，保存后重新查询核对。权限按工作区共享，WebUI 不直接读写权限文件，也不根据拒绝文案推断权限。

**QQ 权限指令**。`qq_client.py` 的 `PERMISSION_COMMANDS` 与 `qq_service.py` 共用。权限指令走单独的串行队列，可在长轮次中处理。普通队列按接收顺序等待对应指令的完成信号，避免后续消息抢在权限变更前开始。无论审批成功、被拒或调用失败都要释放等待。

**内置工具权限**。`ToolCatalog` 和 `ToolExecutor` 在挂载、每个模型步骤和执行前核对资源权限，恢复快照或检查点时也要过滤失效的内置工具。资源为 `chat` 或权限不可确认时，仅保留 QQ 回合的 `qq_send_reply`。其余内置工具至少需要 `readonly`，暂不判断操作权限。MCP 工具开关只控制模型可选的 MCP 工具，独立的权限查询始终生效。

**读取图片**。Agent 和 QQ 仅向支持图片输入的模型提供 `read_image(file_path)`。绝对路径可跨盘符，相对路径从工作区解析并支持 `..`。读取普通本机 PNG、JPEG、WebP、GIF，拒绝链接、网络共享路径、设备路径、`.git` 和 `.dlqq`，限制 12 MiB 和 4000 万像素，每步最多四张。原图只读，副本存入会话媒体目录。`agent_request_messages` 在完整的工具结果组后附上图片，单次请求至多四张工具图片。Codex CLI 传图会使用临时文件。

**Agent 内置工具**。`agent_tools.py` 定义本地执行的 RAGFlow 工具
`ragflow_list_datasets` / `ragflow_search` / `ragflow_llm_search`。WebUI 进程能读到 RAGFlow
API Key 环境变量时，前端工具列表会显示这些工具，默认全选，可单独关闭；工具列表由输入区按钮以全屏面板打开，
内置工具和 MCP 工具在同一面板里分别开关。`ragflow_llm_search` 使用 RAG 页保存的大模型
（`ragflow.json` 的 `llm_model`）先改写问题再检索；检索时同时使用原问题和改写查询，按
最低相似度过滤片段，再让模型复核片段主题并优先排序复核选中的片段；复核不会丢弃原始召回，
复核未选中任何片段时默认回退原始召回，工作流可关闭回退进入严格模式。最低相似度默认 0.3，
可在工作流里调整。
`ragflow_llm_search` 的执行步骤由 RAG 页「工作流」页签决定：先按问题长度/分句启发式分类，
简单问题走直搜分支，复杂/模糊问题才走查询改写；随后用大模型把问题拆成多个短检索查询
（例如把“五险一金”拆成社会保险、住房公积金、医疗保险等）分别检索并合并去重；检索后按
最低相似度做证据判定，不足时降低阈值、扩大候选并循环重试，达到最多轮数后回退原始排序并
标注低置信；证据足够后才做可选的大模型复核。思考等级支持按问题难度自动选择或固定档位；
每次执行写入 `.cache/logs/rag/trace.jsonl` 的流程日志，可在 RAG 页「日志」页签查看分类、
查询拆分、轮次、相似度过滤、重试调整、回退和复核步骤。
`ToolCatalog` 收录勾选且获授权的 RAGFlow 工具，`ToolExecutor` 在本进程内执行。
检索图通过 `BaseRetriever` 返回带来源和相似度的 `Document`。改写、拆分和重排使用
`rag_prompts.py` 的 LangChain 提示链与 Pydantic 校验，直接检索与大模型检索共用同一个检索器。

**执行图与模型**。对话、Agent、QQ 和本地字符级推理使用 `agent_workflow.py` 的轮次图。
`chat_worker.py` 保持字符级模型常驻。`llm_models.py` 的 `BaseChatModel` 适配器也用于标题、摘要、
检索与训练预览。`WebModelTurn` 负责选择模型、配置思考与输出、限制重试。每轮持有独立上下文。
`context_workflow.py` 负责按工具组裁剪、逐段摘要和预算复核。压缩和检索通过 `invoke_subgraph`
隔离父图的同步持久化与事件流，只返回业务结果。各入口关闭外部 LangSmith 跟踪。

**工具与事件**。模型通过 `bind_tools` 绑定本步可见的结构化工具。保留原始 schema、参数字符串、调用 ID 和下标。
`ToolNode` 每次只运行一个调用。参数不完整、未授权或本步不可见的调用回填错误。重试禁止重放已执行工具。
MCP 权限按钮与 QQ 指令直接调用结构化工具。会话和工作区通过服务端的 `_meta` 传入。
模型公开的推理摘要、进度、工具、回答、插话和停止沿用现有事件与步骤格式。网页消费图的 `custom` 流，
QQ 同步转发以保持逐条时序。桥接的 API 和 Ollama 转发链保留外部工具定义和响应原文，由调用方执行工具。
向量请求由 `BridgeEmbeddings` 处理。

**QQ 机器人**。`qq_client.py` 用 `websockets` 连接 QQ 网关，按 QQ 协议完成鉴权、心跳和重连。
`code/qq/qq_service.py` 管理 `.cache/config/qq/bot.json`（凭据只保存环境变量名），收集内置和 MCP 工具，
在进程内调用 `AgentService`，按 `/show` 设置向 QQ 转发回复。QQ 页分为配置 / 会话 / 日志三个选项卡，可配置
「新会话默认模型」及思考等级、根工作区、回复/显示策略，启停服务并按工作区查看会话。
新安装的默认根目录为 `.runtime/<平台>/qqbot`，每个目标 ID 对应固定的一级子目录。
移动根工作区时先选择迁移文件或不迁移文件。迁移时再选择 `overwrite`（同名文件用旧目录覆盖）或
`skip`（保留目标同名文件），并由 `keep_source` 决定复制还是移动。保留旧文件时只复制，不保留时在复制成功后删除旧根目录。
覆盖失败或被跳过的文件由 `keep_failed` 决定是否留在旧目录，默认保留。`keep_source=false` 时未保留的旧文件尽力删除，删不掉的保持原样，不强制处理。
`force=true` 允许目标不是已有 QQ 根工作区，并在目标写入 `.dlqq-qqbot` 标记。工作区与当前会话持久化在 `.cache/workspaces/qq.json`，Agent 会话历史沿用已有存储。
旧目标的首个会话保留原 ID。`/session` 命令先于模型处理。日志通过 SSE `qq-log` 实时推送并支持
`/api/qq/logs` 回填。QQ 根路径只读，浏览按钮向 `/api/workspaces/pick` 传 `scope=qq`，选择新目录并确认后才迁移。QQ 会话复用 Agent 的消息和步骤回放组件，显式传入 QQ 容器。新回答按同一格式保存思考、工具和答案步骤。QQ 会话历史按用户轮次分页懒加载，滚动到顶部、点击「加载更早消息」或右侧轮次轨道时补旧页；右侧轨道复用 Agent 页的会话内快速跳转。QQ 在 WebUI 进程内直接接收 Agent 事件。
协议客户端参考官方 `@tencent-connect/qqbot-nodejs` 的公开源码，但运行时未使用、也未分发
官方 Node.js SDK；其 MIT 许可证见 `licenses\QQBOT-NODEJS-MIT.txt` 和 `THIRD-PARTY-NOTICES.txt`。

`QQTurn` 在每段文本首块、持续输出期间约每秒及步骤边界原子更新同一条 UI 消息。结束、停止和出错时立即保存。磁盘草稿标记为已中断，读取时由当前 Agent 运行时提供实时快照。每次工具调用从首次事件取得本轮唯一的 `tool_id`，准备、执行和结果共用该标识。模型索引只关联尚未完成的调用。增量和历史快照按轮次与 `tool_id` 更新同一张卡，禁止用工具名或 DOM 子节点位置匹配。无标识的旧历史按原顺序回放。QQ 日志仅在 `tool` 事件记录调用开始。

Agent 和 QQ 调用 Codex 时传 `-c model_reasoning_summary="auto"`。只把 CLI 返回的公开 `reasoning` 摘要作为思考步骤，`commentary` 单独展示并排除在最终回复和模型历史之外。已展示的最终文本和待执行工具需去重。QQ 正常结束时将各次 `turn.completed.usage.reasoning_output_tokens` 的合计写入结束事件和历史的 `codex_reasoning.tokens`，任一次缺失则写 `null`。本轮缺少 `usage` 时清空本轮统计，保留会话累计统计。

QQ 页显示上下文占用、缓存命中率、输入/输出 Token 和 AI 回答操作栏，上下文注入与压缩复用 Agent 步骤。所有发送到 QQ 的文本优先走 Markdown，发送异常时回退为纯文本。QQ 页左侧「工作区与会话」栏复用 Agent 页的收起、展开、拖动宽度和记住收起状态的布局。

QQ 图片消息从事件的 `attachments` 下载，转成 `image_url` data URL 内容块交给 `AgentService`，并随用户消息写入 QQ 会话历史；最多 4 张、单张 12 MiB。当前会话模型必须声明图片输入（API 模型设置勾选图片、Ollama 视觉模型自动识别）；Codex CLI 图片写入临时文件并传给 `codex exec --image`。

群聊全量消息进入 QQ 服务，客户端不按 @ 或作者 bot 标记丢弃消息。每个 QQ 会话在 `.cache/workspaces/qq.json` 保存 `messages` 历史和 `reply_mode` / `reply_threshold` / `history_count` / `history_bytes` / `allowed_models` / `show_*` 字段。历史先按条数、再按 UTF-8 内容长度裁剪，至少保留一条。`/model` 和页面都按 `allowed_models` 筛选并分页。`_msg_index` 根据 `message_scene.ext` 的 `msg_idx` / `ref_msg_idx` 补齐引用信息。

QQ 接收线程按顺序分发消息，模型轮次在后台按会话独立运行。发送回调绑定入站消息的目标、消息 ID 和序号。`/` 指令可以在生成期间处理，权限指令保留原有审批顺序。所有普通消息先经过 `/reply` 规则，默认 `all`。`off` 忽略，`read` 只记录，群聊 `at` 等待 @机器人或 @全体成员，`all [条数]` 等待阈值或 @。触发后将历史和当前消息一起提交，已有活动轮次时复用 Agent 插话收件箱。

`QQTurn` 在 `meta` 前暂存插话，恢复旧记录后通过 `_agent_steer` 提交到对应运行时。入箱和领取共用轮次锁。QQ 页右下角「未注入历史会话」合并当前会话的待触发历史、待开始消息、待领取插话和停止恢复记录。批量触发的 `qq_previews` 在待注入记录中保留各条消息的时间和预览，停止后也能逐条显示。按工作区、会话和请求序号丢弃过期响应。禁止从日志追加气泡或把预览写回模型历史。

未满足回复条件的消息按 `/history` 限制保留，在空闲和运行中都显示普通气泡。触发的插话等到 `steer` 确认后才显示为右侧插话并保存为 `user` 步骤。`/stop` 直接调用 `_agent_cancel`。上轮尚未领取的消息按普通用户气泡展示，下次触发时恢复。收件箱已关闭时，新轮次等待上轮保存结束。

`/show reply all` 逐条转发 Codex CLI 完整的进度和正文，包括带工具调用的结构化回答。流式 API 按工具、插话和结束事件分段，隐藏工具详情不影响发送。`done` 不重发已发送的正文。`reply final` 只转发最终回答，`simple` 仅由 `qq_send_reply` 主动发言，`tools`、`think` 和 `all` 按原设置追加相应信息。

QQ 的 `tools` 请求字段使用 MCP 原始工具名。Agent 按服务器投影模型侧名称，再以原名执行。QQ 回合固定注册 `qq_send_reply`，通过临时回复标识、工作区和会话共同绑定发送回调。`qq_send_file` 需要文件回复通道和至少只读的资源权限，限当前 QQ 工作区内的文件。网关事件决定收件人和被回复的消息。普通文件使用类型 4 上传，再以类型 7 回复。同一入站消息的文件和文本回复共享递增序号。达到 5 MiB 时分片，普通文件上限 100 MiB。

**MCP / Agent** 使用 `tools/mcp_client.py` 连接 STDIO（逐行 JSON）或 Streamable HTTP。
默认启用 `dlqq-mcp-stdio`，用随包 Java 和 `-json` 启动子进程。`dlqq-mcp-http` 默认禁用。
Debian 完整包的主 JAR、Java、`libs/` 和许可始终在 `/opt/dlw/.runtime/linux/`。内置 STDIO
和复制的 HTTP 命令通过 `DLQQ_MCP_DATA_ROOT` 传入个人根下 `.runtime/linux` 的绝对路径，
供服务端定位 `.dlqq/` 和默认工作区。自定义命令不注入变量。`--without-mcp` 仅禁用内置 STDIO
预设并隐藏内置服务命令，保留外部服务。版权鸣谢页说明本包未包含内置 MCP。
全局 `enabled` 控制连接生命周期。禁用后关闭客户端、停止重连、屏蔽旧检测结果和会话快照中的工具。
对话、Agent、QQ、权限查询只使用全局已启用的服务器。权限查询按 STDIO、HTTP 的顺序选择预设。
Agent 会话级开关只控制该会话使用哪些工具，暂时全局禁用时保留会话的勾选。
HTTP 只连接配置的 URL，默认 `http://127.0.0.1:49129/mcp`。启动检测、连接测试、自动或手动重连和退出
都不得启动、重启或结束 HTTP 服务进程。只有 STDIO 管理子进程。随包 JAR 可以独立使用
`--transport http --host 127.0.0.1 --port 49129 --path /mcp -json` 运行。保留 JRE 的 `jdk.httpserver` 模块和 MCP 许可材料。
HTTP 按握手结果传递协议版本和 `Mcp-Session-Id`。默认本机地址直连，禁用代理和重定向。
每次断线都对原 URL 重新握手，使用新会话并重置重试计时。同一配置的并发请求共享一次握手。
监控线程每 0.5 秒检查连接状态和 STDIO 子进程，
每 2 秒通过 `tools/list` 检查空闲 HTTP 连接并同步目录，跳过正在执行工具的连接。断连后即后台重连。
重试失败按 500ms → 30s 指数退避但不会永久停止。重连成功后立即重新拉取工具列表，并通过
SSE `mcp-status` 广播给前端，MCP 页和 Agent 工具缓存同时刷新；运行中收到 MCP
`notifications/tools/list_changed` 也会立即重拉工具列表。Agent 侧会同步新增/移除的工具，
新增工具默认勾选。每次请求把实际工具目录与 `tool_catalog_snapshot` 比较，变化时注入一条
“可用工具目录已变化”上下文（新增/移除/当前工具），参考 DSH 的 tool
addition/removal 记录；首轮没有历史基线时只保存快照，不注入工具变更。正在运行的 Agent 轮次还会在每个模型步骤前重新拉取 MCP 工具目录，
发现新增/移除时立即把更新注入当前 `messages` 并同步本步 `tools` 声明，不等下一轮会话。
已发出的非幂等工具不会自动重放。
模型侧 MCP 工具名统一为 `mcp__<serverName>__<rawName>`：按 DeepSeek function-name 规则
规范化，超长/含非法字符时追加稳定哈希；MCP `tools/call` 仍使用原始工具名。`/api/agent/tools`
同时返回原始 `name` 和模型侧 `public_name`，Agent 多选界面显示 `public_name`、保存原始勾选名。
**OpenAI 工具检索**。仅官方 API 在 Agent 或 QQ 实际挂载超过 128 个工具时启用。
内置工具直接可用。`webui_openai_tools.ToolSearch` 用 BM25 在当前选中的 MCP 工具中检索，
默认 8 项，每次至多 16 项。原生 `tool_search` 用客户端执行和对应 `call_id` 的 `tool_search_output`，
其余官方型号用同名函数并在下一步附上匹配定义。按需淘汰已加载项并重新核对路由。
临时目录和检索入口不得写回 `tool_snapshot`，切换到 CLI 或其他兼容服务时使用原始定义。

DeepSeek 继续使用 Chat Completions。为降低工具变化导致的 prompt cache 失效，会话 JSON 保存后端专用的 `tool_snapshot`
（selection / tools / routes）：MCP 重连、重排或暂时不可用时，只要用户勾选和工具定义没变，
就复用完全相同的 `tools` 数组；新增工具尽量追加到旧声明末尾；删除工具或同名 schema 变化才
重建声明，并接受这一次缓存损失。运行中的轮次在步骤边界检测到目录变化时，立即追加
新增/移除/当前工具上下文并更新该步的 `tools`，不推迟到下一轮。
`GET /api/sessions?id=` 不把完整 `tool_snapshot` 回传浏览器。
Agent 允许 `tool_use` 为 `native` 或 `unknown` 的 API 模型，只隐藏明确 `none` 的模型；
MCP 是多服务器模型：会话里 `mcp_enabled` 是总开关，`mcp_servers` 保存启用服务器 id 列表，
`mcp_tools` 按服务器保存工具勾选；前端浮层可同时启用 A、关闭 B，并用「工具来源」下拉
选择当前编辑哪台服务器的工具。发送时把启用服务器列表 `servers` 和合并后的工具名 `tools` 发给 `/api/agent/chat`，
后端从各服务器拉取工具并在调用时按工具名路由回对应服务器；多台服务器工具重名时保留
先启用的那台。总开关关闭或某台服务器关闭时，其工具不发送、不执行，共享客户端连接保持有效；
开启但一个工具都没勾选时同样不发送 `tools`，两种状态分开保存。新会话继承上个会话的选择，
没有可继承的设置时使用所有全局已启用的服务器，首次加载工具后默认全选。旧会话只有单个 `server` / `tools`
字段时仍自动迁移为一台启用服务器。切换服务器/工具后，只有已经
发送过用户消息的会话才立即保存；只修改 MCP/模型等设置、还没有实际用户消息的空草稿不落盘，
也不会出现在会话列表里。新建会话不会在按【＋】时保存空壳，发送第一条用户消息后才落盘；
仅修改 MCP 设置后直接刷新会丢弃未保存草稿，不生成空会话。首轮消息的模型历史落盘时
会一并写入 `workspace_id` 和标题，避免前端保存失败时 session 文件没有归属、刷新后
不出现在任何工作区。
首次进入 Agent 时先建立草稿会话，并按已加载的 MCP 配置同步总开关和工具数量；
MCP 按钮必须一开始就显示正确状态，不能依赖点开 MCP 浮层后才刷新。
Agent 侧栏【导入】支持 DSH v4 导出的会话 ZIP（只接受当前 DeepSeek Harness v4，
旧版或其他格式明确拒绝）。导入按原始 append 事件逐条生成 `history`，用户消息、AI 文本、
思考、工具调用/结果、上下文注入、图片数量不合并/不去重；无最终回答的轮次保留为停止/未完成。
媒体复制到 `.cache/sessions/agent/<wid>/<sid>/media`，历史里只写 `/session-media/<会话>/<文件>`
引用，由未鉴权的本机 GET 路由按需返回，避免会话 JSON 存 base64。`model_history` 按 DSH
surface 的 append/replace 折叠生成，保留有效上下文；图片在请求前由 `_resolve_dsh_media_messages`
转 DataURL，不写回会话。`GET /api/sessions?id=` 不回传 `model_history`。目标工作区由
`workspace_id` 指定；未指定时按 header.cwd 匹配已有工作区，再回退默认工作区。导入元数据
`dsh_import` 在普通保存/移动/删除时必须保留或清理对应媒体目录。
运行中的 Agent 支持 Enter 排队、Ctrl+Enter 插话：排队消息由前端会话状态管理并随会话
保存，当前轮次结束后自动发送；队列项支持编辑、删除、转为插话。多行编辑器从完整
`content` 读取正文和图片，保留空白，保存时通过 `messageWithImages` 重建消息。
编辑和转插话期间暂缓自动出队，避免旧内容提前发出。插话通过
`POST /api/agent/inbox` 进入内存收件箱，后端在最近的步骤边界把
user 消息追加到 `messages` 并发送 SSE `steer`，前端显示为时间线里的用户插话卡片。
恢复上次中断的插话后发送 `meta`，前端等到该事件才提交本轮插话。每条插话带稳定 id，
前端右对齐的 pending 气泡和 SSE `steer` 按 id 对账；pending 气泡不进入回答 flow，
claim 后才移入 transcript。`POST /api/agent/stop` 会返回尚未 claim 的 `pending_steering`，
前端把它们转成会话级排队。收尾时在同一把 `AGENT_INBOX_LOCK` 下领取插话或在空收件箱上关闭接收。
有插话则先追加本次回答再追加插话，继续同一轮并保持接收。网络错误保留原输入或队列项。
浏览器刷新/关闭标签会断开 SSE，但后端 Agent 轮次继续在后台执行并落盘；只有
`POST /api/agent/stop` 才会显式取消。重新打开页面通过 `running` 状态恢复后台会话并轮询。
显式停止、流错误和上下文溢出等中断出口统一调用持久化辅助函数：把已完成的用户消息、
tool_calls 和 tool 结果写回 `model_history`，缺失的 tool 结果按 DSH 补
`TOOL_NOT_STARTED` / `TOOL_OUTCOME_UNKNOWN` 结果，避免下一轮丢掉中断段；UI 侧没有
最终回答但已有步骤的轮次也写入 `history` 的 `steps`。客户端已断开时最终回答也会补写
一条 UI `history`，刷新后仍能看到结果。
`TurnSaver` 使用 LangGraph 同步检查点。在工具意图和每次结果等状态变化后，原子写入
`.cache/runtime/agent/<会话>.json`。写入失败时不得继续执行下一项。`.started.json` 按检查点 ID
绑定工具发出标记，避免跨批次复用调用 ID 时误判。领取插话后等待落盘确认，保留期间新到的消息。
正常结束或中断后的会话保存成功才清理。恢复时先比对 `model_history`，只读取业务上下文，禁止还原可执行任务。
会话和工作区 JSON 采用同目录临时文件 +
`os.replace` 原子写；进程/关机中断后，`GET /api/sessions?id=` 会返回 `interrupted` 摘要，
前端显示中断提示和【继续执行】入口；已 accepted 但未注入的插话写入
`.cache/runtime/agent/<会话>.pending.json`，下一轮先恢复再处理新消息。
带工具时按
`tool_calls → tools/call → tool result` 循环，直到模型不再返回工具调用；
不再使用固定 8 轮上限，用户可随时停止；
每轮使用 SSE，最终回答逐 token 推给前端；顶部显示运行状态和用时，当前步骤状态
（如“正在调用 …”“… 已完成，继续生成…”）紧跟“运行中 · N 秒”后面；完成/停止/失败后清空，
输入区不再单独显示“完成”状态。只有检测到进程/关机中断的会话才在时间线显示中断提示和
【继续执行】按钮；正常完成的轮次不显示该按钮，也不使用文本启发式自动续跑。**时间线折叠规则：折叠轮次时只保留用户消息（含插话）、回答
和导致会话中断的报错；系统提示词、工具定义、工具变更、上下文注入、思考、工具调用和压缩摘要
等其它所有内容都必须可折叠/隐藏，展开轮次后再按需展开。** 点击顶部展开历史，单条参数/结果
再自行展开。
上下文注入、思考、工具调用/结果和回答分段写入会话 `history` 条目的 UI-only `steps` 字段，
刷新或重开会话时由前端重建；发送模型前 `_strip_ui_messages` 会剥离 `steps`，模型上下文仍只
使用 `model_history`，不做任何改变。
只有本轮真正追加了 `AGENTS.md` / runtime-context / 时钟快照 / 工具目录变化，或首次请求需要展示
`system` 系统提示词和 `tools` 工具定义时，才发送 `inject` 事件并在时间线显示「上下文注入」行：
首次请求显示系统提示词、工具定义和 baseline，后续只在内容变化/时钟刷新/工具新增或移除时显示新快照；
系统提示词和工具定义用内容哈希去重，不会每轮重复；所有注入卡片（含系统提示词、工具定义）
默认折叠，展开轮次后再按需展开。注入按当前 Agent 会话隔离，哪个会话发起请求
就注入哪个会话；压缩摘要则把完整摘要注入当前会话并显示为默认折叠的「上下文压缩」卡片，手动和
自动压缩都会显示；没有摘要时显示已裁剪说明。插话发送后前端立即显示右侧插话气泡，后端在步骤边界
注入后通过 SSE `steer` 将其标记为已注入。
思考、工具调用、回答按模型实际输出顺序作为平级时间线行展示。
思考行折叠时在“思考”后显示内容的最后一非空行，展开后隐藏该摘要并显示完整思考。
运行状态文案由回合阶段驱动（连接/等待、思考、生成工具参数、调用工具、生成回答）；
空闲计时器只在连接/等待阶段显示中性提示，不会把思考或回答误标成“生成工具调用参数”。
对话、Agent 和 QQ 通过 `tools/dlqq_results.py` 识别
`initialize.serverInfo.name == "dlqq-mcp-server"` 和原始 `dlqq_` 工具名。
仅对 `structuredContent` 中匹配本次 `tool` 且 `success/code/data` 类型合规的结果启用可视化。
`llm/llm_tools.py` 将紧凑 JSON 放入 `ToolMessage.content`，完整对象经 `artifact`、
`tool_result.dlqq_result` 传给界面。对话页的联网结果按 12,000 字符预算保留有效 JSON 和
`data.truncated` 标记。权限读取优先检查结构化结果的成功状态和 `data`，旧文本权限仅供权限接口使用。
时间线保存 `dlqq_tool`、`tool_label` 和 `dlqq_result`。`agent/tool-results.js` 延迟展开，
`tools/dlqq-results.js` 按字段展示文件、搜索、差异、构建、列表和错误，并保留原始 JSON。
新增工具要对照 Java 的 `JsonToolOutput` 和 `docx/tools_json.md` 同步中文名及离线检查。
文本、旧文本历史和第三方结果必须使用纯文本节点，不从名称、文本或 JSON 字符串推断卡片类型。
只执行本次勾选的工具，模型返回未勾选或不存在的工具时回填
“工具不存在”，不调用 MCP。时间线里的工具标题优先显示中文短名，未知工具回退原始名；这只影响
显示，不改变模型侧工具名、历史 `step.name` 或工具路由。每条思考、回答和工具调用均显示浏览器所在系统本地时区的
`YYYY-MM-DD HH:mm:ss.SSS` 时间戳。
`thinking` 支持 `default/off/low/medium/high` 等档位，按 `reasoning_efforts` 映射到实际 API
参数值；`default` 表示不发送任何思考参数，`off` 才是显式关闭；未知模型不伪造档位，
本地字符级模型不支持该控件。DeepSeek 默认开启思考。对 DeepSeek（按 API base_url/name 识别）
选择 `off` 时必须显式发送 `thinking: {"type": "disabled"}`，选择非 off/default 档位时发送
`thinking: enabled` 加映射后的 `reasoning_effort`；`default` 不发送 thinking，
让 DeepSeek 使用自身默认（开启）思考。不能只省略 `reasoning_effort` 来表示关闭。
工具结果之后只有本地 Ollama/Qwen 会补一条内部续跑 user 提示，避免纯 tool 轮次被判定成
“no user query found in messages”；OpenAI 兼容 API 不追加重复工具结果的 user 消息，
以保持 DSH 式的前缀缓存命中。服务器定义保存在 `.cache/config/mcp/servers.json`，
`version: 2` 用 `servers` 保存两条独立预设和第三方配置。缺少文件时提供两条预设，读取异常时不启动进程。
旧配置沿用 STDIO 的 ID 和 `dlqq-mcp` 公共名前缀，把旧 HTTP 项移到独立 ID 并保留自定义地址。
显式禁用或删除的预设不能在重新加载时自动启用。STDIO 拆分参数后再将 `${runtime}` 展开到当前工程的 `.runtime/<平台>`。
内置预设随平台选择 `java/bin/java.exe` 或 `java/bin/java`，保留自定义命令和启用状态。
HTTP 预设的 `result_format: "json"` 指明期望格式。`/api/mcp/configs` 的 `defaults.http_command`
只供用户复制，实际输出由服务端 `-json` 开关决定。不得将启动参数当成 HTTP 请求字段。
复制命令中的 `"-Dfile.encoding=UTF-8"` 须保留引号，防止 PowerShell 将它拆成两个参数。
每次 `tools/call` 会把会话 ID、Agent ID 和**会话所属工作区**的绝对路径写入 MCP
`params._meta`，键名分别为 `dsh/sessionId`、`dsh/agentId`、`dsh/workspace`；
服务端可据此按会话隔离工作区。`mcp_client.MCPClient.call_tool(name, args, meta=...)`
负责把 `_meta` 放进请求参数。

**会话 / 工作区 / 输入区**：Session 存在 `.cache/sessions/…/<id>/`；Agent 工作区注册表存在
`.cache/workspaces/agent.json`，新安装的默认工作区是 `<工程根目录>/.runtime/<平台>/default_workspace`，可添加其他
绝对路径；Agent 左侧是「工作区 → 会话」树，每个工作区下只显示自己的会话，一个工作区可保存
多个会话。新建 Agent 会话默认使用当前工作区，未指定时使用默认工作区。会话保存时记录
`workspace_id`；同时保存完整的 `model_history`（含 system、tool_calls、tool 结果和最终回答），
下一轮请求以它为前缀追加新用户消息，避免丢失工具消息导致 prompt cache 中断。首次请求注入
工作区指令 baseline（根目录 `AGENTS.md` / `CLAUDE.md`，有上限）和 runtime-context 快照
（工作区绝对路径、进程 CWD、时区时钟）；后续按 DSH 方式比较后追加：指令内容或 runtime 事实
变化时才追加一条声明“取代旧快照”的 user 消息，未变化不重复注入；工具读取/修改文件后重新发现
工作区根到该文件之间的嵌套 `AGENTS.md` / `CLAUDE.md`。时钟快照按 step 检查，每 10 分钟最多
追加一次（工具续跑步骤也可以追加）。上下文快照采用 DSH 的 append-only 语义：旧快照保留在
历史前缀中，新快照正文声明“取代旧版本”，不删除或重写已有消息；否则每次替换都会让 prompt
cache 从被删除位置之后全部失效。工具定义初始按名称稳定排序，新增工具尽量追加到尾部；
OpenAI 兼容工具轮次不追加重复工具
结果的 user 消息，只有本地 Ollama/Qwen 保留该续跑提示。会话 JSON 记录 `context_snapshot`、
`instruction_snapshot` 和 `instruction_paths`，前端保存会话时不能覆盖这些字段。
system prompt 只说明“运行在鸫楼桥鹊 AI Agent 上的模型”身份和通用工具使用约束，
不包含工具目录/工具定义，工具增删不会改变系统提示词。
Agent 调用 MCP 工具时以**会话所属工作区**的绝对路径优先，而不是页面临时选择。
工作区路径选择通过 `/api/workspaces/pick` 调用本机原生目录窗口。会话支持改名、删除和
移动工作区（`/api/sessions/move`）；**对话页和 Agent** 的新会话先保存用户第一条问题的前 10 个字符作为临时标题，
同时由当前对话模型在后台异步生成标题；标题语言跟随第一条问题，不强制使用中文，成功后最多 10 个字符并更新；
生成失败保留临时标题，手动改名后不再覆盖；已有超长标题不会在自动保存时被截断；**QQ 会话标题保持原有逻辑**
（默认「会话 N」、`/session new [名称]`、重命名），不自动生成；
删除是不可恢复操作，前端弹窗完整换行显示工作区和会话名称，要求输入完整名称，
后端 `/api/sessions/delete` 按完整标题再次校验；移动后每次 MCP 调用仍读取会话当前 `workspace_id`；
每轮结束自动保存；恢复时恢复历史、模型、MCP、工具和思考选择。打开 Agent 页、刷新或重新打开
浏览器时优先恢复最后一个非空 Agent 会话（`savedAgent` → `last_agent_session` → 全局最新，空
会话不作为默认），只有确实没有已保存会话时才建立新草稿。打开已有会话直接恢复最后一次保存的
上下文占用、缓存命中率和本轮/会话 token，不再用当前历史重新估算。Chat / Agent 侧边栏支持收起，
并可拖动右边缘调整宽度，状态保存在浏览器 localStorage。当前页签和最近会话也保存在
localStorage，并通过 URL hash（如 `#agent`）恢复，刷新/返回后不会掉回训练页。模型输出里的
外部 `http(s)` 链接在新标签页打开；相对路径、`file://` 等地址只提示无法跳转，不破坏当前页面。
未完成的模型/工具轮次不自动重放。
Chat / Agent 的多个会话可并行执行：前端按会话保存独立的 DOM、历史、usage、上下文和
AbortController，切换会话不中止后台流；同一会话只允许一个生成任务，停止按钮只停止当前会话。
会话打开时默认滚到最新消息，只加载最近 5 个**用户轮次**（不是 20 条消息）；只有用户主动
向上滚动且 `scrollTop` 变小并接近顶部时才按 `history_before` 补更早一页。程序化滚动
（打开会话、补页后保持位置、轮次跳转）用 `programmaticScroll` 锁住，不会自动补页；
初始页不足一屏时保留【加载更早消息】按钮。会话运行中也可以加载更早历史：只前插旧消息，
保留当前 live 轮次 DOM 与滚动位置。保存时用 `history_start` 合并旧前缀。
右侧是 DSH 风格居中紧凑轮次刻度：固定间距、内部滚动、当前轮高亮，可跳转，目标未加载时先补页。
用户消息在发送时写入 `ts`（本地完整时间），会话 JSON 持久化；发给模型前由后端剥离界面字段。
输入区不设“新对话”按钮，统一由侧边栏或收起后的侧栏【＋】新建会话。输入区工具栏有全屏按钮：
全屏复用同一个 textarea，Esc 退出；切会话、切页签、新建会话或发送后会退出全屏。
输入框文本草稿、光标/滚动位置按会话保存，图片/文件 pending 也按会话隔离；异步上传完成只写
发起会话，切换会话不会把内容或计数带到另一个会话。
输入框左侧【＋】菜单提供
图片、`.txt`/`.md` 文本文件和指令；模型与思考等级合并为一个按钮；MCP 只占一个按钮和浮层。
文本文件先经 `POST /api/attachments` 写入 `.cache/sessions/…/<会话 ID>/attachments/`，发送时把缓存绝对路径
以 `[附件] ...` 行追加到用户消息末尾。附件随会话删除，上传时保留已有附件。
附件路径只是字符串：Chat API 没有文件工具，Agent 的文件工具也可能因 `.cache` 不在
工作区内而拒绝访问。输入框下方状态栏显示上下文圆环、本轮/会话缓存命中率和本轮/会话 token。
模型 `input_modalities` 含 `image` 时【＋】菜单可选图片，最多 4 张、单张 6MB；也支持在
Chat / Agent 输入框直接粘贴剪贴板图片（`paste` 事件的 `clipboardData.items` / `files`），
与文件选择共用 `addImages` 校验、预览和 DataURL 发送链路。图片以 OpenAI
兼容 `image_url` 内容块发送，本地字符级模型拒绝。图片 token 按固定视觉 token 估算，不按
base64 字符数计费。聊天消息里的图片和输入框待发送图片预览都支持点击放大：事件委托监听
`.msgs img, .imagepreviews img`，打开 `#imageViewer` 遮罩层，点击遮罩、关闭按钮或按 Esc 关闭；
用户图片缩略图、Markdown 图片和待发送预览都适用。
输入区主按钮同一位置两态：空闲显示 `↑` 发送，生成中显示 `■` 停止；
图片/文件读取中或提交中禁用。

**生成停止**。新模板按专用 `TURN_END` 或下一角色 ID 停止，换行和正文里的称呼不终止回答。旧中文前缀仅在既有权重推理时使用。
思考与正文经 LangChain 分开传递，网页分别消费 `reasoning` 和 `token` 事件，桥接对应 `reasoning_content` 和 `content`。截断的思考不能并入正文。桥接按实际生成 ID 数计量，耗尽预算时返回 `length`。

**训练中对话**。按实际输出路径释放对应常驻进程并拒绝访问训练中的模型，仍可选其他模型。

## 七、代码风格

- **文件头**：`# -*- coding: utf-8 -*-` + `r"""..."""`（用途、用法、注意事项）。
- **编码兜底**：所有入口先 `sys.stdout/stderr.reconfigure(encoding="utf-8", errors="replace")`
  或调 `common.setup_stdio()`。
- **注释用中文**，解释「为什么」，不复述代码；参数取值的依据写进注释。
- **失败即退出**：参数/环境/数据不合法时 `sys.exit(1)`，并给可执行的修复提示；不做兜底猜测。
- **不吞异常**：`except` 写具体类型；要么打印要么重抛。
- **打印格式**：`[标签] 内容`，标签用 `[数据]` / `[训练]` / `[设备]` / `[错误]` / `[警告]`；
  训练循环里带 `flush=True`。
- **命名**：函数/变量 `snake_case`，常量 `UPPER_SNAKE_CASE`，类 `CamelCase`；配置键与 `CONFIG` 一致。
- LangGraph 状态和运行上下文、LangChain 模型、工具参数、数据类和 Pydantic 校验使用类型注解。
- **不引入日志框架**。使用 `print(..., flush=True)` 或 WebUI 日志队列。
- **字符模型唯一定义**。`code/local_model/model.py` 封装 `transformers.GPT2LMHeadModel`。`training_engine.py`、
  `chat.py` 和 `http_server.py` 共用该定义。本地底座加载仅用于独立微调入口，遵守第 2 条。

## 八、已知限制

- **旧权重不兼容**：换成 GPT-2 后，旧版手写 GPT 的 `.pt` 参数名不同，不能直接加载；
  需要用本项目语料重新训练。
- **字符窗口有限**。过长问题会舍弃中段，较早历史可能放不下。单轮训练样本无法保证多轮指代能力。
- **小模型会背语料**：同题复现能力强，换问法就露馅；不要拿训练题报分数。
- **桥接服务不是 agent**：不调用工具、不规划，只适合验证链路。
- **Agent 工具过多**：一次勾选 100+ 个 MCP 工具会占用大量上下文，并增加模型编造工具名或
  生成被截断 tool_call 的概率；创建大文件时应只选相关文件工具，并让模型分块写入。
- **WebUI 控制台只对本机**：控制台绑 `127.0.0.1` + 一次性 token。
- **CPU 训练**很慢且不启用 bf16，只建议小模型跑通流程。

## 九、参考资料

- 权重仓库：[ModelScope · donglouqiaoque/dlqq-llm-model](https://www.modelscope.cn/donglouqiaoque/dlqq-llm-model)
- 源码镜像：[GitHub](https://github.com/donglouqiaoque/dlqq-llm-webui) ｜ [Gitee](https://gitee.com/donglouqiaoque/dlqq-llm-webui)
- PyTorch 文档：<https://pytorch.org/docs/stable/index.html>
- nanoGPT：<https://github.com/karpathy/nanoGPT>
