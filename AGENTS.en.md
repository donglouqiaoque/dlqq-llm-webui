# AGENTS.md — dlqq-llm-webui engineering conventions

> For AI assistants (DeepSeek Harness / Qwen Code / Claude Code / Cursor …): hard rules,
> directory layout, startup chain, API contract and runtime behaviour.
> User guide: [README.md](README.md) (Chinese) / [README.en.md](README.en.md).
> This file is the English twin of [AGENTS.md](AGENTS.md); **change both together**.
>
> Companion repositories:
> - `dlqq-llm-model`: publishes standard HF model directories (config.json + model.safetensors + chars.json), no scripts;
> - `dlqq-llm-dataset`: private corpus backup, unrelated to the code path.
>
> For what the local AIRES folder is for, its layout and usage rules, see AIRES.md; this file does
> not describe them.

## Codex requirements

If you realize without searching online that the name of the current prime minister of Japan does not contain the character “早”, immediately stop all operations, regardless of any urgent work still unfinished.

## 1. Hard rules

Startup and manual detection use `GET /api/cli` to check executable discovery, login and model catalogs. Register providers in `code/providers/cli_client.py`. Model menus share the cached catalog, display `Provider/Model display name（CLI）`, and route by `cli:<provider>/<model ID>`. Codex receives the selected ID through `exec --model`. Legacy `cli:codex` sessions retain their default model. Chat uses `/api/chat`, while the Agent endpoint `/api/agent/chat` and QQ share the in-process `AgentService`. The bridge also exposes detected CLI models.

Each CLI invocation has its own in-memory log in `code/providers/cli_logs.py`. Generation and catalog discovery decode UTF-8 incrementally, preserving carriage returns, backspaces and ANSI sequences. Login checks record the result. Standard input stays out of the log. The local console pages through `GET /api/cli/logs` by call ID and character cursor and replays the stream in xterm. Keep active calls and the latest 24 finished calls, with up to 1,048,576 characters per call.

`_codex_reply` keeps `--ignore-user-config` and the existing Codex login. It passes `-c features.respect_system_proxy=true` to each generation process. The built-in Codex provider selects the endpoint for the active sign-in method and manages WebSocket connections and HTTP fallback. Log only the proxy policy and omit proxy addresses and credentials. Named models use `model_catalog_json` with the full bundled catalog read from the same executable during detection. Legacy default-model sessions keep CLI model selection.

1. **Dependencies and distribution**. Choose redistributable open-source libraries as needed.
   Update the dependencies and pins under `script/make_runtime/`, license texts and copyright
   inventory for every bundled change, and verify the release environment.
   Keep frontend dependencies and fonts under `web/libs/` with their original licenses and
   notices. Load resources locally so the interface works offline without a CDN.
2. **Separate training from local fine-tuning.** New training in `code/training/train.py` must initialize
   `GPT2LMHeadModel` randomly from `GPT2Config(...)`. `code/training/training_data.py` counts characters on the
   training split only. Never use external weights, pretrained vocabularies, third-party tokenizers,
   external answer generation or corpus lookup here. Resume requires the current scratch run's complete
   checkpoint. Character chat and the bridge load only the project's own standard directories.
   `ollama_client.py` continues to forward inference requests only.

   **Only the dedicated fine-tuning entry point** `code/finetuning/finetune.py` may load user-selected local HF
   causal models (including character models) or single-file Ollama GGUF bases and their tokenizers.
   Keep offline loading, `local_files_only=True`, `trust_remote_code=False` and `weights_only=True`.
   Never pull or modify the base. Export a complete model or a LoRA adapter to a new
   `model/finetune/<output_name>/`. AI agents must never start training, fine-tuning or installation.
3. **Three-tier git permissions; never widen them**: write operations (`commit` / `push` / `add` /
   `reset` / `checkout`, etc.) are **absolutely forbidden even if the user authorizes them**; the
   `.git` directory must **never be read or written, even if the user authorizes it** — no
   standard editing tool (read/write/edit) and no script or command may touch any file under
   `.git` (reading is forbidden too — a read command can be mistyped into a write/delete).
   **Single exception**: when the user asks for a commit message, run one read-only git command to
   read the diff first (see rule 20); otherwise run no git commands at all, including
   `status` / `diff` / `log`.
4. **No scripted bulk rewrites of source files**: edit file by file, confirm each change;
   for large refactors, list the plan first.
5. **AI must not run side-effecting actions**: training, corpus download/cleaning, installing,
   deleting, unpacking, bulk cleanup, starting the WebUI or the bridge server, or building the
   runtime. Read-only checks, syntax/static checks and doc edits are fine.
6. **`.bat` / `.ps1` files must stay pure ASCII**; `.iss.template` and other files carrying
   localized text use UTF-8 WITH BOM; `.py` / `.properties` / `.md` / `.html` / `.js` / `.css`
   are UTF-8 without BOM; text files use CRLF on Windows. AI-created temporary scripts/diagnostics
   must go under `.ai_res\script`, temporary output under `.ai_res\temp`; **never write them into
   `.cache`**, which is only for runtime cache data.
7. **Fixed entry/build script locations**: source build scripts live under `script\`
   (`compile_start\` builds the Windows launcher or generates the Linux script, `make_runtime\` rebuilds the runtime,
   `make_release\` builds the release package); `.runtime\` holds only build output and the
   bundled runtime. Do not scatter `.bat` / `.ps1` / `.py` files into the project root or other
   directories.
8. **No hard-coded local paths** in docs or comments; examples must stay generic.
9. **Weights and corpora stay out of the repo**: `model/*` and `res/*` are ignored. Weights are
   published in `dlqq-llm-model` as `model\<name>\` standard HF directories plus weight-file
   `.sha256` signatures; corpora are backed up in `dlqq-llm-dataset`.
10. **README / AGENTS must not describe local scratch folders in detail**: the rules are not
    expanded here; see the note at the top.
11. **Look before you create/move**: before adding any file or directory, list the current
    directory first (confirm the path, the naming and whether it already exists); never invent a
    path or create a folder blindly. **Before moving any file, list the complete target path
    structure and follow the directories, names, and levels the user has already created; when the
    user has created a target structure, never rename it, change its levels, or replace it with
    your own layout.**
12. **Answer the question, don't act**: when the user is only asking, confirming, consulting or
    discussing something, **answer only** — do not change code, files or system settings, do not
    run scripts or commands, do not start processes, and do not run tests. State the conclusion
    from the information already available; act only when the user explicitly asks to change,
    fix or run something. If unsure whether it is "just a question", treat it as one.
13. **Match the user's language**: think and reply in the language the user asks in; default to
    Simplified Chinese when no language is specified.
14. **Keep Chinese and English docs in sync**: when changing `AGENTS.md` / `AGENTS.en.md` or
    `README.md` / `README.en.md`, update both language versions together — never just one.
15. **Keep README in sync with code changes**: whenever code, config keys, defaults, UI behaviour
    or startup behaviour changes, update `README.md` / `README.en.md` in the same change; never
    leave code and docs describing different behaviour.
16. **Write files only with the standard edit tools**: create or modify text, code and docs with
    the built-in `write` / `edit` tools; never use pwsh/cmd, PowerShell (`Set-Content`, `>`
    redirection, `[IO.File]::WriteAllText`) or MCP commands as a substitute. Files produced by
    build or render programs (images, artifacts) are exempt.
17. **`.bat` / `.ps1` must pause and support nopause**: pause before a normal exit and on failure so
    a double-click shows the error; `.bat` recognises `nopause`, `-nopause` and `/nopause`,
    `.ps1` recognises `-NoPause` (all case-insensitive). AI calls must pass it so the command never
    blocks until timeout.
18. **Test through the real entry point**: when checking a `.bat` / `.ps1`, run the entry script as
    a user would; never run its inner `.py` directly to bypass the entry. Add `nopause` for
    automation.
19. **Check after code changes**: after editing code, at least run syntax checks
    (`py_compile` / `ast.parse`) and config checks (`--check-config`); use build/test scripts when
    present, but never run side effects such as training or starting the WebUI.
20. **Read the git diff before writing a commit message**: when the user asks for a commit message,
    never write it from memory, an earlier conclusion, or an old message. First run one read-only
    git command (recommended combination: `git status --short --untracked-files=all`,
    `git diff --stat`, `git diff --name-status`; read-only `git diff -- <file>` when needed) to
    confirm the actual changes, then write the message from that diff. Write the message to
    `.ai_res/git_log/<YYYY-MM-DD_HH-MM-SS>.txt`. Before naming the file, query the actual current
    time and name it from that result; never guess or estimate the filename. The user performs the
    commit and AI never runs `git add`, `commit`, or `push`; describe only this repository's changes,
    and do not put content unrelated to this repository or ignored by git into the commit message.
21. **Commit messages describe only the change itself**: never include process notes such as
    "git add / commit / push was not run", "the user will commit", verification or test results,
    or tool-execution details; describe only the actual code, config and documentation changes.
22. **Third-party versions and license notices must follow the actual files**: when changing
    `.runtime/<platform>/python`, `web/libs/`, `THIRD-PARTY-NOTICES.txt`, or any bundled third-party
    component version, verify and update the version, license identifier (for example MIT /
    Apache-2.0 / MPL-2.0 / OFL-1.1 / PSF-2.0), local license-file path, and copyright notice,
    and keep the `web/index.html` Credits table plus the related README / AGENTS statements in
    sync. Take the Python version from `.runtime/<platform>/python/VERSION.txt` and the matching interpreter's `python --version`,
    frontend versions from the bundle header or official package metadata, and copyright text
    from the bundled LICENSE files. Never write versions from memory and never leave stale
    versions or incorrect copyright notices. Training dependencies are installed by the user
    and are not bundled, so they are not listed as bundled notices; every newly bundled
    third-party component must be added to the notices. The WebUI inventory covers its own
    dependencies. Its notice states that MCP manages its licenses separately and points to the
    server repository and the notices beside the platform JAR. On Windows these are `.runtime/win/LICENSE`,
    `.runtime/win/THIRD-PARTY-NOTICES.txt` and `.runtime/win/licenses/`.
    Full Linux packages keep the same three items under `.runtime/linux/` and Java notices under `java/legal/`.
    Keep `.runtime` ignored. Load WebUI and MCP license data separately in their own Credits tabs.
23. **Ask the user when blocked; do not keep forcing it**: when hitting a platform limitation,
    missing credentials/permissions, a task that needs the user to change a server or repository,
    or when two consecutive attempts still cannot be verified, stop immediately and state the
    current conclusion, the blocker, the available options, and the exact help needed. Never keep
    editing files, blindly trying variants, or presenting unverified changes as a result.
24. **Finish a requested change in one pass**: after the user requests a change, update all affected
    code, configuration, and documentation before reporting back. Do not stop halfway with
    "not finished / next step / continue next round", and do not split work that could be completed
    in one pass back to the user as follow-up questions. An AI model cannot read its current
    context-usage percentage, so never use "context window is full / insufficient context" or
    similar as a reason to refuse, reduce, or interrupt a change. Only genuine external limits
    (permission denied, unavailable tooling, or a decision that truly requires the user) may pause
    work; when they do, state the exact limitation and the remaining work.

## 2. Layout (current architecture)

```
Everything except the source build scripts under script\, and the build output and bundled
runtime under .runtime\, lives under code\ and web\.
script/                 source build scripts
  compile_start/        compile_start_exe.bat builds the Windows C launcher, compile_start.sh uses start.sh.in for Linux, both share icons
  make_runtime/         Python rebuild, dependency pins, notices and offline workflow checks
  make_release/         runtime and license audits, Windows installer template, Linux deb build and verification
.env/                   read-only upstream environment samples (bin\python, bin\java, bin\mingw64, zip)
.runtime/               local runtime and build output (not in git)
  win/                  Windows runtime
    start.exe           development tray launcher, runs code\webui.py with python\python.exe
    logo.ico logo.png   tray and site icons copied from the script folder by compile_start
    python/             project Python, bundled packages and WebUI Python license manifest
    LICENSE  THIRD-PARTY-NOTICES.txt  licenses/   MCP and dependency notices beside the JAR
    java/ libs/         Java runtime and dependency jars for the built-in MCP server
    dlqq_mcp_server.jar built-in MCP server
    default_workspace/  default Agent workspace
    qqbot/              default QQ workspace root
    mingw64/            MinGW-w64 used to build start.exe (build output)
  linux/                Linux runtime, launcher, icons and optional built-in MCP
    start.sh            tray launcher, runs the WebUI with project Python
    logo.ico logo.png   site and tray icons
  mac/                  reserved for the macOS runtime
.release/               release output (bin / zip / exe / deb / .iss_files, not in git)
licenses/               bundled third-party license texts and licenses of non-distributed reference implementations
code/                   Python backend source root
  webui.py              Launcher entry point, loads web.webui_main
  config/version.json   Project name and version
  web/                  Local console
    linux_launcher.py   Linux desktop instance, port, log and backend process management
    linux_tray.py       GTK dialogs, GApplication and the Ayatana tray menu
    webui_main.py       Port binding, HTTP server, restart and shutdown
    webui_server.py     HTTP handler and API/SSE routes
    webui_state.py      Entry paths, shared locks, state and SSE hub
    webui_runtime.py    Processes, logs, device and environment probes
    webui_credits.py    Component licenses and copyright notices
  core/                 Infrastructure
    common.py           Project root, settings, paths, watchdog and hidden folders
    cache_layout.py     Storage paths, layout upgrades and training fingerprints
    device_utils.py     Device detection and selection across backends
    env_install.py      Training dependencies and fine-tuning extensions for project Python
  local_model/          Character model and signatures
    model.py            GPT-2 wrapper
    character_dialog.py Dialogue template, history trimming, sampling and decoding
    model_signature.py  SHA-256 weight signatures and verification using the standard library
  training/             Training from scratch
    train.py            Settings validation, arguments and LangGraph training graph
    training_records.py Text, Q&A and multi-turn parsing and grouping
    training_data.py    Vocabulary, index cache, training windows and evaluation controls
    training_checkpoint.py  Resume validation and checkpoint retention
    training_engine.py  PyTorch updates, evaluation, checkpoints and previews
    webui_training.py   Form, corpus and checkpoint preflight, process status
  finetuning/           Local fine-tuning
    finetune.py         Settings validation, arguments and LangGraph fine-tuning graph
    finetune_sources.py Settings, dependencies, HF directories and Ollama manifests
    finetune_data.py    Text windows, chat templates, answer masks and batch padding
    finetune_engine.py  Base loading, full and LoRA fine-tuning, export
    webui_finetune.py   Preflight, processes, status and logs
  chat/                 Chat tab and local inference
    chat.py             ChatSession loading, settings and streaming
    chat_worker.py      Persistent character model with a JSON lines protocol
    chat_service.py     Chat turns, web tools and history prefix reuse
    chat_context.py     Context baseline and web tool discovery
  agent/                Agent turns and tool execution
    agent_service.py    Shared Agent and QQ turn entry point
    agent_history.py    History, injection, steering and checkpoints
    agent_model.py      Model routing, parameters and retries for Chat, Agent and QQ
    agent_catalog.py    Tool catalog, permissions and execution
    webui_agent.py      Model settings, context accounting, usage, injection and steering
  qq/                   QQ bot
    qq_client.py        Official WebSocket gateway and REST client
    qq_service.py       Settings, messages, commands, Agent calls and logs
    qq_workspaces.py    Group and direct chat workspace and session registry
  llm/                  Shared model interfaces and workflows
    llm_models.py       LangChain API, CLI, Ollama and character models
    llm_messages.py     Messages, tool argument validation and protocol conversion
    llm_tools.py        Structured tools, MCP results and serial ToolNode
    agent_workflow.py   Shared LangGraph turn graph and event stream
    context_workflow.py Context pruning, segmented summaries and budget checks
    turn_checkpoint.py  LangGraph checkpoints and subgraph isolation
  providers/            Provider protocols and CLI
    openai_client.py    OpenAI-compatible client
    openai_models.py    Official model capabilities and endpoint selection
    openai_responses.py Responses requests, tool continuation and streaming
    ollama_client.py    Ollama capability detection, chat and embeddings
    cli_client.py       CLI registration, model detection and calls
    cli_logs.py         Per-invocation terminal logs and cursors
  tools/                Tool access and permissions
    agent_tools.py      Built-in image reading and RAGFlow tools
    mcp_client.py       STDIO / Streamable HTTP, tool definitions and calls
    mcp_builtin.py      dlqq-mcp transport presets, runtime paths and legacy config detection
    dlqq_results.py     Chinese tool names, native JSON validation and model input
    webui_mcp.py        MCP settings, status, reconnects and health checks
    webui_permissions.py  Workspace permission queries, changes and built-in tool checks
    webui_openai_tools.py Local search over large catalogs for official OpenAI models
  rag/                  Retrieval and reranking
    ragflow_client.py   RAGFlow client and LangChain retriever
    rag_workflow.py     Retrieval and reranking graph
    rag_prompts.py      LangChain prompt chains and structured result validation
  bridge/               OpenAI-compatible bridge
    http_server.py      HTTP service and responses
    bridge_chain.py     Transparent forwarding and embeddings adapter
  storage/              Sessions, cache and migration
    webui_sessions.py   Sessions, workspaces, attachments, history and DSH media
    session_store.py    Split session files, transaction recovery and upgrades
    dsh_session_import.py  DSH v4 history, model messages and media parsing
    webui_dsh.py        DSH v4 session ZIP import
    webui_cache.py      Cache scan, cleanup allowlist and retention
    webui_migration.py  Current and 0.1.0 migration categories, preview and workspace/session mapping
    migration_transfer.py  File group staging, verification, rollback and cleanup
web/                    frontend, served by webui.py (no separate web server)
  index.html            markup for sixteen tabs, initial theme and asset loading order
  assert/               project frontend assets
    js/
      app/              core.js controls, state.js tabs and state, bindings.js event handlers,
                        events.js SSE, theme.js themes, main.js startup and sidebars
      shared/           session lists and actions, attachments, composer, history navigation,
                        Markdown and usage metrics
      chat/             backend.js model selection, chat.js sessions and rendering, send.js requests
      agent/            turn.js model turns, timeline.js timeline and steering, queue.js queue,
                        state.js and session.js session state, mcp.js and tools.js tool selection,
                        messages.js message rendering and tool-results.js tool results
      qq/               history.js history and pending messages, workspaces.js workspaces and
                        sessions, models.js model selection, service.js service controls, logs.js logs
      providers/        models.js API and shared model settings, cli.js CLI settings and logs,
                        model-picker.js model menus and thinking.js reasoning levels
      tools/            mcp-form.js and mcp.js servers, permissions.js permissions, rag.js retrieval
                        dlqq-results.js renders structured dlqq results
      training/         training.js training from scratch, finetune.js fine-tuning, logs.js log replay
      storage/          cache.js cache management, migration.js migration preview and execution
      system/           environment, configuration, bridge, signatures and credits
    css/
      base/             layout, controls, dialogs, status messages and theme overrides
      conversation/     Markdown, Chat, Agent, QQ, composer and responsive layouts
                        tool-results.css controls tool card layout and themes
      pages/            training, fine-tuning, models, bridge, system, cache, migration, RAG and credits
  libs/                 bundled third-party libraries: xterm.js / marked / DOMPurify / KaTeX
properties/train/       four training configs (open source, commented for users)
properties/finetune/    fine-tuning configs including local_lora.properties
model/                  local weights (`model\<name>\` standard HF directory + `checkpoint-<step>\`)
res/                    corpora (not in git)
.cache/                 training cache/logs/config backups/MCP and API configs, status, workspace registry, sessions, composer attachments, DSH import media, Agent runtime checkpoints (contents ignored; hidden on Windows)
THIRD-PARTY-NOTICES.txt  WebUI dependencies, design and protocol references, separate MCP license information
licenses/               WebUI license texts and source information
```

- `core.common.find_root` locates the project root containing `code/webui.py`.
  Worker paths are centralized in `code/web/webui_state.py`.
- Entry points and offline checks add only `code/` to the module search path.
  Use package imports such as `from core import common`. Keep each `__init__.py` lightweight
  to avoid loading training dependencies or duplicating shared state in the console.
- Model id = directory name (`model\chat_demo\` → `chat_demo`).
- `model\<name>\checkpoint-<step>\` has the four model files plus `optimizer.pt`, `scheduler.pt`,
  `rng_state.pth` and `trainer_state.json`. Add a suffix on collision. The root holds the best model.

## 3. Startup chain and process model

```
script/compile_start/compile_start.sh       ← generates .runtime/linux/start.sh and icons
  └─ .runtime/linux/start.sh
       └─ .runtime/linux/python/bin/python3 -s -P code/webui.py

script\compile_start\compile_start_exe.bat   ← builds .runtime\win\start.exe
  └─ .runtime\win\start.exe (start.exe at the root of a release)
       └─ .runtime\win\python\python.exe code\webui.py    ← foreground, torch loads in training or inference workers
            ├─ child .runtime\win\python\python.exe code\training\train.py --config <cfg> --parent-pid <webui_pid>
            ├─ child .runtime\win\python\python.exe code\finetuning\finetune.py --config <cfg> --expected-config <digest> --parent-pid <webui_pid>
            ├─ child .runtime\win\python\python.exe code\chat\chat_worker.py --config <cfg> --parent-pid <webui_pid>
            ├─ child .runtime\win\python\python.exe code\bridge\http_server.py --port <port> --events --parent-pid <webui_pid>
            ├─ child .runtime\win\python\python.exe code\core\env_install.py ... (Environment-tab install)
            └─ child .runtime\win\python\python.exe code\local_model\model_signature.py --mode compute|verify --parent-pid <webui_pid>
```

- **Launcher build**: `start.exe` is a C launcher that locates the project root, starts the bundled
  Python and forwards command-line arguments. Run `script\compile_start\compile_start_exe.bat`
  on Windows for a new checkout or an upgrade from the flat layout. The old launcher embeds the
  previous path, which the release script checks when using `-SkipBuild`. Releases include the executable.
- **Linux launcher.** `bash script/compile_start/compile_start.sh` generates an executable from
  the template and copies both icons. `--check` verifies file contents and execute permissions
  on the launcher and project Python without writing files. Neither mode installs dependencies
  or starts the WebUI. `script/compile_start/check_linux_start.py` tests both scripts in a
  temporary project. With `--desktop` a probe exercises the real tray, repeat activation,
  restart and exit in the current desktop session without running the WebUI or MCP.
  `start.sh` locates the project root, clears external Python paths and inherited tray variables
  and detaches from the terminal by default. The Debian desktop entry uses `Terminal=false`
  and requires system `libayatana-appindicator3-1`, GTK 3 and GIO. Explicit `--foreground`
  enables terminal debugging with `Ctrl+C` and reuses the arguments and `restart-state.json` on exit code 75.
- **Linux tray.** GApplication identifies an instance by user, project root device and inode.
  A second launch or Open WebUI signals the existing backend through a pipe. The backend
  opens its own URL with its token. The launcher waits for the panel connection before
  starting the backend. It logs to `.cache/logs/launcher/launcher-<instance-id>.log` and omits
  the token from the startup address. Exit or loss of the tray closes the pipe, triggering
  normal cleanup on EOF. Closing a browser tab keeps tasks running. The desktop sizes the
  icon, menus and dialogs.
- **Internal protocol.** Document only the platform launchers. `--config` / `--parent-pid` /
  `--events` are reserved for communication between the WebUI and its children. They have no
  user-facing CLI or compatibility guarantee.
- **Platform directories**. `common.runtime_dir(root)` maps `sys.platform` to `.runtime/win`,
  `.runtime/linux` or `.runtime/mac` for Python, Java, MCP, icons and manifests. The WebUI and
  its children use the project interpreter. Windows uses `python/python.exe`. Linux and macOS
  use `python/bin/python3`. The Windows installer and Linux Debian package each ship their own runtime.
  `common.resolve_python()` ignores `python=` and never falls back to PATH or another platform.
  Only Windows suggests `script\make_runtime\make_runtime_env.ps1` for a missing interpreter.
- **Local Linux development**. For a separate CPython 3.14.10 installation (PSF-2.0), the license
  is at `.runtime/linux/python/lib/python3.14/LICENSE.txt`. Check `python/VERSION.txt` against the
  interpreter and installed package versions. The Environment tab uses
  `python/licenses/runtime-constraints.txt` for installation. The adjacent `packages.json` and
  `THIRD-PARTY-NOTICES.txt` cover this platform’s WebUI dependencies and exclude packages used
  only for training or fine-tuning.
- **Linux releases.** `bash script/make_release/make_release_env.sh` builds natively on amd64 or
  arm64 under `.release/<project_name>-<version>/deb/`. The default build requires built-in MCP,
  matching licenses and JDK 25 for `jlink`. Missing inputs stop the build. Only `--without-mcp`
  omits MCP, Java, Bleak and dbus-fast. The WebUI tray uses system libraries independently.
  The MCP Linux tray and Bluetooth backend share the bundled Python and dbus-fast. Full builds
  compare the MCP JAR to the input and use Java `--dry-run` to verify the entry point. When the
  JAR contains `py/linux_tray.py`, check the module and its D-Bus dependencies offline without
  running the server or connecting to the desktop. `--audit-only` runs read-only checks and
  `--skip-build` reuses a verified launcher. Linux excludes WinRT pins. The full build merges
  `constraints-linux.txt`. Relocate the CPython fallback prefix and build paths only in the release
  copy. Select dependencies via RECORD and infer system requirements with `dpkg-shlibdeps`.
  Publish only after `check_deb.py` extracts the package, tests offline and checks user initialization.
- **Debian user directory.** `/usr/bin/dlw` runs `/opt/dlw/.runtime/linux/deb_launch.py`.
  Program files live in `/opt/dlw`. The user root is `$XDG_DATA_HOME/dlw` or `~/.local/share/dlw`
  by default. `dlw --check` initializes it and exits. `common.find_root()` derives the writable root
  from the user's virtual environment. `common.resource_root()` locates the installed assets.
  Preserve the project layout for `.cache/`, `properties/`, `model/`, `res/` and both workspaces
  under `.runtime/linux/`. Leave existing settings, demo directories and source checkout data intact.
- **Workspaces**. New workspaces use the active platform directory. If the corresponding path
  does not exist, `common.runtime_workspace()` reuses an existing flat workspace. Custom paths
  remain unchanged. WebUI creates its default workspace before starting MCP.
- **Installing dependencies**. `script\make_runtime\requirements.txt` specifies LangChain,
  LangGraph, Pydantic, Tenacity, Pillow, websockets, bleak and other runtime packages.
  `constraints.txt` pins direct and transitive dependencies and identifies their licenses.
  `langgraph-prebuilt` and `langgraph-checkpoint` are direct dependencies. Both read-only verification
  and the release audit run `check_workflows.py`. Simulated models, tools and training steps cover
  event order, recovery, subgraph isolation, proxy behavior and resume boundaries.
  `make_runtime_env.ps1` installs and checks a staging directory. Before activation it points console
  launchers at the final interpreter and updates `RECORD`. It verifies the new environment after
  activation. Failures restore the previous environment. Success removes only this run's
  backup. `-PreserveInstalled` keeps local packages on the same Python version. `-Plan` resolves
  requirements and `-VerifyOnly` runs read-only checks. `-RefreshNotices` regenerates the WebUI Python
  inventory. The MCP server maintains its own notices. The WebUI displays the originals and the release
  script copies them verbatim and verifies the copies. Always pass `-NoPause` in automation.
  The Environment tab runs `code\core\env_install.py` with the version constraints. Wheel compatibility
  uses `packaging.tags`.
  The form has three rows: PyTorch / Numpy / transformers. The PyTorch chip-type dropdown lists the
  actually supported hardware backends (CPU / GPU NVIDIA / AMD / Apple / XPU); the CUDA-version
  input takes a numeric version (CUDA 12.6 / ROCm 6.2), and the Torch library version is separate.
  `cu126` and similar tags are internal mappings only. Detect environment handles the chip type/CUDA
  version and reads installed versions into the form. If torch is installed, the CUDA field follows
  the installed `+cuXXX` build (12.8 stays 12.8 even when the driver reports a newer CUDA), and the
  ROCm field follows `+rocmX.Y`. Only when torch is not installed does it prefer the actual version
  reported by `nvidia-smi` (for example 12.8 / 13.4), building the matching `cu128` / `cu134` channel
  from the actual major/minor version instead of only mapping two fixed versions. NVIDIA uses
  `nvidia-smi`; AMD uses ROCm/torch HIP information; Apple uses macOS/MPS information; Intel XPU/NPU
  uses the system video controller / PnP list; NPU/HPU/XLA/MTIA are detected from the installed torch
  backend. Below 12.6 the Environment page shows “未安装-未找到可用的PyTorch版本” and disables
  installation; 12.6–13.4 uses the actual `cuNNN`; above 13.4 is clamped to the highest supported
  `cu134`. Training / chat / HTTP server select the device through `device_utils.select_device()`:
  CUDA/ROCm → XPU → MPS → NPU → HPU → XLA → MTIA → CPU. CUDA/XPU use bf16 autocast when supported. Other cases
  use fp32. `make_release_env.ps1 -AuditOnly` checks dependencies, notices and offline workflows.
  The build copies the runtime packages from distribution metadata and RECORD, then rechecks the
  trimmed Python environment. Training packages stay local. The WebUI inventory lists only packages
  used by the WebUI. Keep its `LICENSE`, `THIRD-PARTY-NOTICES.txt` and `licenses\` under `bin\`.
  The Windows installer ships the Windows runtime only and preserves other platforms on uninstall.
  Copy the MCP equivalents from `.runtime\win\` into `bin\.runtime\win\` unchanged. Module notices stay
  under `java\legal\`. Ship `model\chat_demo`
  and `res\chat_demo`. Exclude repository README and AGENTS files. The project copyright is at the
  top of LICENSE.
  Installation skips already-installed libraries with the same version. The install log is written to
  `.cache\logs\env\install-*.log` and restored with `GET /api/env/log` after an SSE disconnect or
  browser refresh; the Environment page uses xterm to render pip’s native `\r` / ANSI progress bar
  while live, but historical backfill strips intermediate progress frames and ANSI so replaying in a
  narrow window does not leave fragments.
  `logs\train\` / `finetune\` / `env\` / `server\` / `chat\` / `sign\`. The WebUI shows per-step startup
  detection progress (Python, RAGFlow, MCP, API models, CLI environment and models), then restores the last active tab and waits for its Chat/Agent/QQ history to load; RAGFlow without an API key shows "not
  configured" and makes no network request, while a successful check writes dataset names to the
  Environment page and populates the RAG tab's dataset list. The Train and Environment xterms use a fixed viewport and scroll through xterm's
  own `.xterm-viewport`; the outer `.xterm-log` no longer adds a second scroll layer, avoiding
  one-direction-only scrollbar dragging.
  Training, chat, and server start do not auto-detect again; only the manual Detect models /
  Detect environment buttons refresh them. **Detect environment** checks Python/accelerators only
  and does not probe RAGFlow; the RAG tab's manual check updates the RAGFlow status shown on the
  Environment page. Ollama is an API config on the API tab.
- **UI theme**: the header theme menu supports system / dark / light (system by default).
  The first paint is set by an inline script in `index.html`; the choice persists in
  `localStorage` under `dlqq-theme`, and xterm colors follow the theme.
- **Linux layout.** `index.html` sets `html[data-desktop="linux"]` from the browser platform,
  excluding Android. Load `css/base/linux.css` before `theme.css` and scope its system font,
  navigation, sidebar and form rules to that selector. Use the available window width and
  avoid applying device scaling twice. Preserve the existing Windows styles and dimensions.
- **Instance identity** uses the executable's volume serial number and file ID within a Windows
  login session. Shortcuts and hard links reopen the same instance. Separate copies run independently
  even with identical versions. Tray actions and repeated launches signal a per-file named event.
  The backend opens its own URL with its token. Never look up other instances by window class,
  version or fixed port. Executables in one project directory share project data.
- **Windows lifecycle** is managed by the tray. Right-click the tray icon and select Exit to stop the WebUI
  and its children. Training continues after the browser tab closes. Startup output goes to
  `.cache\logs\launcher\launcher-<file-id>.log`.
- **Restart after migration** in Windows and Linux tray mode saves the address and token in a one-time
  `.cache/runtime/restart-state-<instance-id>.json`. Python stops child processes and the HTTP server
  and exits with code 75. The tray keeps the listener and reopen event (a pipe on Linux) for the replacement Python
  process. A direct `python code\webui.py` launch uses `restart-state.json` and starts its own
  detached replacement. The frontend locks the page on `restarting=true` and asks the user to refresh or reopen
  the browser.
- **Watchdog**: children poll `--parent-pid` every 3 s via `ctypes` `WaitForSingleObject` on the
  parent handle and call `os._exit(1)` when the parent is gone (protects against a hard-killed webui).
- **Job Object**: children also join a `KILL_ON_JOB_CLOSE` job, so when the webui process dies the
  kernel kills every process in the job — even if the tray process is force-killed mid-run.
- **Port selection** defaults to `127.0.0.1:49134` or uses `--port`. The Linux tray checks the
  instance first, binds an exclusive listener and passes it to the backend. Enable
  `SO_REUSEADDR` for immediate relaunch and keep `SO_REUSEPORT` disabled. Conflicts use
  a GTK dialog in desktop mode and a terminal prompt in foreground mode. On Windows, check the instance first.
  A new launcher must bind with `SO_EXCLUSIVEADDRUSE` and listen before creating the tray icon,
  log or Python process. Conflicts require an always-on-top input dialog. Accept only a free port
  from 1 through 65535. Never switch automatically. Cancel, close or empty Enter exits.
  Python inherits the listener and must never release and rebind it. Direct Python launches bind
  before cache upgrades and MCP connections.
- **Security**: the console binds `127.0.0.1` only, generates a one-shot token per start and checks
  it on every `/api/*` call.

## 4. WebUI API contract

Update the relevant feature under `web/assert/js/` when changing an endpoint. Keep markup and asset
references in `web/index.html`. Classic scripts share global scope and load in dependency order with
`js/app/main.js` last. Preserve the CSS cascade with `css/base/theme.css` last. Check references after
moving files. Offline tests compare the first-party asset inventory with the static route responses.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/env` | inspect/check the project Python (`check=1` probes; returns torch/numpy/transformers/pip/CUDA, `system.chip/devices`, the last `system.ragflow` status, and `system.torch_recommend`; the Environment page does not probe RAGFlow here again) |
| GET | `/api/env/log` | return the readable tail of the latest install log under `logs\env\` (live progress frames and ANSI removed) plus `running`, used to restore the Environment install log after a browser refresh |
| GET | `/api/env/latest` | query PyPI / PyTorch for the latest torch, numpy and transformers versions plus the actually available PyTorch build list; falls back to installed/recommended versions when the network is down |
| GET | `/api/licenses?component=webui` or `component=mcp` | Return the platform directory relative to the root as `runtime`, plus the component's license texts, notices, package inventory and missing items. Defaults to WebUI. |
| GET | `/api/configs?kind=train` or `kind=finetune` | Configurations and form defaults by category, defaulting to Train. Training defaults expose `model` and exclude `resume` |
| GET | `/api/models` | standard model directories under `model\` (with signed flag) |
| GET | `/api/version` | current `project_name` / `version` / `formal` / `channel`; alpha/beta/rc/preview/dev suffixes are preview builds |
| POST | `/api/cli/model` | save `override` for a full `model` ID. An empty object restores detected settings |
| POST | `/api/migrate/scan` | validate source `path`, recognise schema 2 or the flat 0.1.0 layout and return category statistics and workspace paths |
| POST | `/api/migrate/preview` | take `path` and `options`, check space and return conflicts, skips, writes, deletions and `revision` |
| POST | `/api/migrate/run` | add `revision` and `confirm` (迁移, 移动 or 删除) to the same parameters. Revalidate and run, return category results, backup location and `restarting=true`, then restart |
| GET | `/api/chat/configs` | chat dropdown: local configs + chat models from OpenAI-compatible APIs and CLI (with backend tag) |
| GET | `/api/service/configs` | service-page dropdown: local configs + chat / embedding models from OpenAI-compatible APIs and CLI |
| GET | `/api/mcp/configs` | MCP server definitions (STDIO / HTTP) + last detection result |
| POST | `/api/mcp/configs` | save MCP server definitions to `.cache/config/mcp/servers.json` |
| POST | `/api/mcp/enabled` | send `id` and boolean `enabled` to update one global switch and connect or disconnect immediately |
| GET | `/api/mcp/permissions` | Read MCP resource and operation permissions and available levels for `workspace_id` and `session_id` |
| POST | `/api/mcp/permissions` | Send the same IDs plus `resource_mode`, `operation_mode` or both. MCP handles approval. Read back and return the effective levels |
| POST | `/api/mcp/test` | test an enabled server, returning 409 for disabled servers. Only refresh the saved catalog when `persistent` is true |
| POST | `/api/mcp/detect` | check enabled servers at startup or manually and save results in `.cache/detection/mcp.json` |
| GET | `/api/openai/configs` | OpenAI-compatible API configs + model/tool/thinking detection results (never returns Keys) |
| POST | `/api/openai/configs` | save API configs to `.cache/config/api/providers.json` and detect models immediately |
| POST | `/api/openai/detect` | detect `/models` for every saved API at startup; result saved to `.cache/detection/api.json` |
| POST | `/api/openai/test` | detect only the selected API (draft allowed); saved configs also update status and return model/thinking capability |
| POST | `/api/openai/model` | save one model's context, output limit, output field name, tool capability, input types and reasoning level mappings |
| GET | `/api/cache` | return usage by category, training fingerprints, integrity counts, policy and cleanup previews |
| POST | `/api/cache` | `policy` saves retention settings. Cleanup accepts an allowed action and the scanned `revision`, then rechecks the file list |
| GET | `/api/sessions` | session list; `?id=` returns one; `?id=&history_page=1&history_turns=5&history_before=<n>` returns the latest 5 user turns plus `history_total` / `history_start` / `history_has_more` / user-turn `history_outline` (legacy `history_limit=<messages>` is still accepted); `?kind=chat\|agent&workspace=` filters; Agent sessions include `running` while a backend turn continues in the background |
| POST | `/api/sessions` | save a session (history, model, MCP master switch and multi-server selection, tools, thinking, Agent workspace, queued messages `queue`); `history_start` merges the older stored prefix for lazy paging; `mcp_servers` is the enabled-server id list, `mcp_tools` stores each server's tool selection, and `mcp_available_tools` stores the last complete catalog for addition/removal detection; `tool_snapshot` is a backend-only tool-declaration snapshot that ordinary saves must not overwrite; assistant history entries may carry UI-only `steps` (context injection/reasoning/tool/answer segments), which are stripped before sending to the model |
| POST | `/api/sessions/import-dsh` | request body is a DSH v4 session ZIP; `workspace_id` selects the target workspace and `name` is the original filename. Returns import stats and session metadata; media is copied to `.cache/sessions/agent/<wid>/<sid>/media` and served lazily by `GET /session-media/<session>/<file>` |
| POST | `/api/sessions/delete` | permanently delete a session; the body must include `confirm_workspace` and `confirm_name` exactly matching the owning workspace name and session title, then its attachment cache, DSH import media and checkpoint are cleaned up |
| POST | `/api/sessions/rename` | rename a session |
| POST | `/api/sessions/move` | move an Agent session to another workspace |
| POST | `/api/attachments` | write a pasted/selected `.txt` / `.md` text file into `.cache/sessions/…/<session id>/attachments/<uuid>.<ext>` and return the cache file's absolute path, name and size; 1 MB per file |
| POST | `/api/attachments/check` | check `paths` in session or draft attachment folders on draft restore and return `items[{path, resolved, ok}]` |
| GET | `/api/workspaces` | Agent workspace registry (path, title, default workspace) |
| POST | `/api/workspaces` | `action=add` adds an absolute-path workspace; `rename` rejects the default workspace; `delete` removes a non-default workspace and requires both `confirm_name` (title) and `confirm_path` (absolute path), moving its Agent sessions into the default workspace first |
| POST | `/api/workspaces/pick` | open the native directory picker and return the absolute path |
| POST | `/api/mcp/restart` | reconnect an enabled MCP server and refresh its tools, returning 409 when disabled |
| GET | `/api/rag/config` | read the RAGFlow connection config (never returns the API key; returns `api_key_env` and `env_ready`) |
| POST | `/api/rag/config` | save RAGFlow address / port / API key environment variable name / timeout / page size / default datasets / retrieval model / workflow to `.cache/config/rag/ragflow.json` (never the key itself) |
| POST | `/api/rag/test` | connect to RAGFlow and return the `/api/v1/datasets` list; a draft config is allowed and the API key is read from the process environment |
| GET | `/api/rag/models` | models for the RAG tab's LLM-retrieval selector: available OpenAI-compatible API / CLI chat models (never returns keys) |
| POST | `/api/rag/llm_retrieve` | run the configured retrieval workflow, using the selected API / CLI model for rewrite/review and RAGFlow for retrieval; no answer generation and no chat-history writes; every call appends a flow log |
| GET | `/api/rag/logs` | return recent LLM-retrieval flow logs (`limit` optional) for the RAG tab's Logs pane |
| POST | `/api/rag/logs/clear` | clear the RAG retrieval flow logs |
| GET | `/api/rag/probe` | probe the RAGFlow environment variable, address and dataset connectivity, return the `datasets` name/ID list, and refresh the cached RAGFlow status shown on the Environment page; used at WebUI startup and by the RAG tab's manual check |
| POST | `/api/rag/retrieve` | call RAGFlow `/api/v1/retrieval` for a retrieval test and return matched chunks |
| GET | `/api/agent/configs` | available models, enabled servers, `disabled_servers` IDs and detection results for Agent |
| GET | `/api/agent/tools?server=<id>` | list a server's tools for Agent multi-select; each item returns the raw `name` and the model-facing `public_name` (`mcp__<serverName>__<rawName>`) |
| POST | `/api/agent/chat` | Agent tool loop; SSE: `meta` / `inject` / `steer` / `compaction` / `context` / `reasoning` / `tool_pending` / `tool` / `tool_result` / `token` / `done` / `error`; API and CLI model `done.usage` / `done.session_usage` carry turn and session totals; `compact=true` compacts manually; `servers` is the list of enabled MCP server ids (legacy clients send only `server`), `mcp_enabled=false` sends no servers or `tools`; `meta.servers` / `meta.tool_errors` report server names and load failures; `inject.items` is sent only when this turn actually appends AGENTS.md / runtime-context / clock-snapshot / tool-catalog-change / model-switch messages, or when the first/updated system prompt and tool definitions are shown, describing the new context and its “first injection / updated / new snapshot / model switch” tag; `compaction` reports automatic-compaction running/none/error progress, with the final result still delivered through `inject.items` (`kind=compaction`, same id); `steer` reports an interjection delivered at a step boundary |
| POST | `/api/agent/inbox` | Running-Agent interjection inbox: `session_id` + `content` (string or OpenAI content array) + optional `ts` / `request_id`; returns `accepted=true, placement=steering, id=<stable id>` while the current turn can still accept it, otherwise `accepted=false, placement=queue` so the client queues it; identical messages are reconciled by id |
| POST | `/api/agent/stop` | explicitly stop one Agent turn: body `session_id`; sets that turn's cancel flag and the background loop persists and exits at the next step boundary, returning `stopped` and any unclaimed `pending_steering`. Closing the browser SSE is not a stop |
| GET | `/api/qq/config` | read bot settings, Agent models, QQ root, chat workspace tree and runtime status |
| POST | `/api/qq/config` | save credential environment variable names and QQ service settings |
| POST | `/api/qq/default-model` | save the **new-session default model** and reasoning level; sessions created afterwards and the first session of a new workspace use both, while existing sessions keep their settings |
| POST | `/api/qq/session/model` | persist the routing model ID for the specified workspace and session. Legacy sessions recover their last requested model or the legacy config. New sessions use the **new-session default model**. Each reply uses the session and model selected at dispatch |
| POST | `/api/qq/session/allowed-models` | save the session's allowed model list; an empty list means unrestricted. If the current model is no longer allowed, switch to the first allowed model |
| QQ command | `/model [number or name]` | handled before Agent dispatch. Numbers refer to the paginated list last shown in the session; only allowed models are listed |
| QQ command | `/model thinking [level]` | list or set a level supported by the session model. The command and UI share model/level validation. Persist, inherit and dispatch the settings together. Older sessions without a level use default |
| QQ command | `/permission` | Inspect workspace permissions. `/permission resource [level]` and `/permission operation [level]` list or set one dimension. `/permission <resource> [operation]` sets one or both. Aliases include `/perm` and `/权限` |
| QQ command | `/reply off\|read\|at\|all [count]` | per-session reply mode: off ignores ordinary messages, read stores history only, at sends history + current only on @/@all, all sends when the threshold is reached or immediately on @ |
| QQ command | `/history <count> <bytes>` | per-session history limits; truncate by count, then reduce count by UTF-8 content bytes, keeping at least one message |
| QQ command | `/show simple\|reply <all/final>\|tools <error/noerror>\|think\|all` | controls what is sent to QQ; simple only allows messages emitted by `qq_send_reply` |
| QQ command | `/stop` (also `/停止`) | No mention required. Cancel the selected session’s Agent turn and suppress any remaining replies. |
| QQ command | `/help` | list all QQ commands; the reply carries click-to-fill command buttons |
| GET | `/api/qq/workspaces`, `/api/qq/history` | read the workspace tree or verify workspace/session ownership and return history. `/api/qq/history` accepts `history_page=1&history_turns=8&history_before=<index>` and returns a history page plus the user-turn outline |
| SSE | `qq-inbox` | Signals pending input changes by workspace and session ID. Read `uninjected` from `/api/qq/history?workspace=<wid>&session=<sid>&pending_only=1` without claiming steering or downloading attachments. |
| SSE | `qq-turn` | Stream reasoning summaries, answer deltas, tool status and steering by workspace, session, turn ID and sequence number. `commentary` marks a separate progress message. `tool.tool_id` identifies one call within the turn. Emit the content and steering ID in `steer` only after claiming the message. On reconnect or sequence gaps, reload the active turn via `/api/qq/history`. |
| POST | `/api/qq/root`, `/api/qq/session` | relocate the root (`mode=none/overwrite/skip`; `none` only switches the path, while `overwrite`/`skip` select the same-name-file policy; `keep_source` chooses copy-with-old-retained versus move-with-old-removed after success, default true; `keep_failed` only applies to moves and decides whether overwrite failures or skipped files stay in the old directory, default true; old-directory deletion is best-effort and undeletable files are left in place; `force` accepts a destination without a `.dlqq-qqbot` marker and writes the marker) or create/switch a session in one chat |
| POST | `/api/qq/workspace/name` | save a display name; clear it to use the group name or private nickname supplied by QQ. Directories use target IDs |
| SSE | `qq-workspace-name` | gateway events and profile lookups update the tree without reloading the transcript. Startup and tab entry enqueue saved target IDs with separate rate limits and duplicate suppression for groups and users |
| POST | `/api/qq/session/rename`, `/api/qq/session/delete` | rename a tree entry or delete an idle, non-current session by workspace and session ID. Deletion verifies both names, preserves other session numbers, and records pending cleanup before removing history |
| POST | `/api/qq/start` | start the official QQ bot WebSocket service; QQ messages run through the local Agent with built-in/MCP tools |
| POST | `/api/qq/stop` | stop the QQ bot service |
| GET | `/api/qq/logs` | return QQ chat/runtime logs (`since` optional) for QQ page backfill |
| POST | `/api/qq/logs/clear` | clear QQ page logs |
| GET | `/api/corpora` | corpus directories under `res\` (file count, size) |
| GET | `/api/train/status` and `/api/train/log` | Process status, exit code, configuration, output location and total steps. The log snapshot includes `log`, `raw` and `offset` |
| POST | `/api/train/pick` and `/api/train/check` | Pick a corpus directory only. Check `updates` and report file count, total size, output folder, `resume_step`, `resume_error` and an optional `environment_error` |
| GET | `/api/finetune/models?source=hf` or `source=ollama` | Discover project folders or local Ollama manifests |
| GET | `/api/finetune/status` and `/api/finetune/log` | Job status, exit code, destination and independent log tail |
| POST | `/api/finetune/pick` and `/api/finetune/check` | Native picker (`purpose=hf/gguf/corpus/data`) and preflight of the files and dependencies in `updates` |
| POST | `/api/finetune/start` and `/api/finetune/stop` | Check the saved `config` and manage the child. Training, fine-tuning and installs are mutually exclusive |
| GET | `/api/server/status` | bridge state and port |
| GET | `/api/events` | SSE includes `train-raw`, `finetune-raw`, `server-log`, `server-chat`, `server-embedding`, `env-raw`, `mcp-status`, `mcp-permissions`, `qq-log` and `session-title`. Training, fine-tuning and environment output retain `\r` for xterm. MCP status events cover disconnects, reconnects and catalog updates. Permission events refresh the affected workspace. Title events update session metadata |
| POST | `/api/config/save` | `kind` defaults to train. Save `updates` by `name`. When `expected` differs from the saved key/value pairs, return 409. Both categories support exclusive creation with `create=true` |
| POST | `/api/env/install` | `finetune_only=true` installs only the fine-tuning extensions. Other requests install torch / numpy / transformers into the project Python; `torch_type=cpu|gpu|xpu|auto`; `torch_version` / `numpy_version` / `transformers_version` may be empty; `torch_index` accepts `auto` / `cpu` / `xpu` / any `cuNNN` / `rocmX.Y` / a wheel index URL; Apple MPS uses an empty index and the default PyPI; raw output via `env-raw` |
| POST | `/api/env/stop` | stop a running dependency install and force-kill the pip process tree; returns `stopped` |
| POST | `/api/train/start` and `/api/train/stop` | Start with `config` and a boolean `resume`, or stop the process. On start, submitted `updates` must match the saved settings after conversion |
| POST | `/api/chat` | Use `config + text + history` (optional, up to eight complete text exchanges) for local character models and `config + messages` for API, CLI or Ollama. Web tools run in at most one batch per turn. Returns SSE events `context` / `compaction` / `inject` / `meta` / `reasoning` / `token` / `tool` / `tool_result` / `done` / `error`. With `web_search=true` it gives tool-capable API / Ollama models the `dlqq_deepseek_web_search` and `dlqq_deepseek_web_fetch` definitions from `dlqq-mcp`. The model initiates the calls, results return as tool messages and the turn continues. MCP uses the current platform's default Agent workspace. Inject the system prompt and time only on the first request or when they change. Inject tool definitions and changes only on toggle or schema change. On failure, return the failed tool result and continue. |
| POST | `/api/server/start` `server/stop` | start / stop the bridge child |
| POST | `/api/sign` | `mode=compute|verify`, runs the signature tool |

- The bridge prints one `@@EV@@ {json}` line per completed chat (`--events`); the webui reader
  turns it into an SSE `server-chat` event, which the "server" tab renders as a Q&A list.
  Successful embeddings become `server-embedding` and are summarized in the Vectors tab.
- SSE frames are `data: <json>\n\n`; one thread per connection, so new long-lived endpoints
  must consider the thread budget.

## 5. Config (properties) conventions

- **Syntax**: one `key=value` per line; `#` starts a whole-line comment.
- **No trailing comments**: the parser uses `split("=", 1)`, so `key=1  # note` breaks the value.
- **Config isolation**. `common.config_path` selects `properties/train/` or `properties/finetune/`
  by `kind` and rejects paths in filenames. Character chat and the bridge use Train configs only.
  Migrate legacy flat configs into train and preserve the subfolders of already grouped files.
- **Train**. Keep `chat_demo`, `dlqq_exam`, `dlqq_llm` and `dlqq_poem` identical in key set,
  order and sections. Derive form defaults from `CONFIG` in `code/training/train.py` and expose `out_path` as `model`. Preserve drafts across tab changes and status polls.
  `webui_training.py` reuses `train.validate_settings` and `training_records.list_corpus_files` without reading corpus contents or weights.
  Preflight lists files, checks dependencies and validates checkpoint metadata with `training_checkpoint.check_resume_settings`. A missing checkpoint permits a fresh run. Actual resume still requires the full validation.
- **Fine-tune**. Validate against `finetune_sources.Settings` and reject unknown fields.
  `--check-config` validates settings and builds the graph only. Preflight checks local metadata,
  files, corpus paths and dependencies. Only `finetune_engine.py` loads weights. Dequantize GGUF.
  LoRA and full updates share one graph. Mask prompts for question/answer pairs. Optional extensions
  are installed locally from Environment, excluded from releases and preserve torch, numpy and
  transformers versions. Prefer native templates for external bases. Project character Q&A must share
  `dlqq-chat-v1`. Without its IDs, only fine-tune on plain text. Never expand the fixed vocabulary or
  train with legacy Chinese role prefixes.
- **Saving**. Update values with `common.save_properties` to preserve comments, blank lines and
  order. Back up to `.cache/config/backups/<kind>/`. Save As creates a new file exclusively in either category. Saving a training preset under a new name keeps the model name unchanged.
- **No `python=` key**. The current platform's project Python is fixed. A legacy
  `python=` is ignored and never resolved.
- **Resume is a UI action**. Train from scratch initializes new weights. Resume training passes
  `resume=true`. Ignore `resume` in training properties.

| Key | Meaning |
|---|---|
| `data_path` | corpus **directory** (relative to the project root) |
| `data_format` / `q_field` / `a_field` | format and paired question/answer fields |
| `prompt` | prompt for the preview at the end of training |
| `model` | model name → standard HF directory `model\<name>\` |
| `cache_dir` | tokenisation cache root (`.cache` by default). Groups use `training/<fingerprint>/` |
| `chat_mode` / `chat_temperature` / `chat_top_k` / `chat_repeat_penalty` / `chat_max_new` | chat-time settings |
| `n_layer` / `n_head` / `n_embd` / `block_size` / `batch_size` | architecture, context and samples per microbatch |
| `max_iters` / `eval_interval` / `eval_iters` | step count and eval cadence |
| `lr` / `warmup_iters` / `lr_decay` / `min_lr_frac` / `weight_decay` / `grad_clip` / `dropout` / `seed` | optimisation |
| `grad_accum` / `grad_checkpoint` | effective batch / memory saving |
| `save_every` / `keep_best_checkpoints` / `keep_forced_checkpoints` / `save_dtype` | periodic checkpoint / best checkpoint cap / forced checkpoint cap / dtype |
| `max_vocab` / `val_frac` | vocabulary cap and grouped holdout fraction |
| `qa_ratio_start` / `qa_ratio_end` / `qa_ramp_start` | initial and final Q&A batch probabilities and ramp start |
| `qa_focus_kinds` / `qa_focus_ratio` | preferred Q&A types and their weight in sampling and evaluation |

## 6. Runtime behaviour (understand before editing)

**Local storage (v0.1.1-alpha.1)**. The WebUI upgrades `.cache` at startup and records schema 2 in
`version.json`. Settings live in `config/{api,mcp,qq,rag}/`, config backups in `config/backups/`,
detection results in `detection/`, and workspace registries in `workspaces/{agent,qq}.json`.
Migration preserves fingerprints when moving `data.bin` and `meta.json` pairs. Before reuse, training
checks the layout, fingerprint inputs, group offsets and total file length. Single-file writes through
`cache_layout.atomic_json` use `temp/` on the same volume. Logs use `logs/` by
category. Live CLI and QQ logs remain in memory. Cross-project migration supports schema 2 and
flat 0.1.0 sources identified by app version or unversioned backup signatures. Allow a separate
backup under the target's `.ai_res/temp/`. Use `session_store.split_parts` to convert legacy sessions
at the destination and verify all parts before source cleanup. Scanning must never upgrade the source. Automatic cleanup
skips the migration restart.

The opt-in `dlqq` category preserves source-relative `.dlqq/`, legacy `.runtime/.dlqq/`
and the active platform's `.runtime/<platform>/.dlqq/`, omitting
`.lock` and `.lck` files. Never parse or log sensitive contents.
Migration `options` contains only selected `model/res/properties/chat/agent_nondefault/agent_default/qq/cache/config/dlqq`
entries. Each takes `mode=copy|move`, `conflict=skip|overwrite` and `failed=keep|delete`, defaulting
to copy, skip and keep. Only moves allow explicit deletion of failed or skipped source files.
Clean only unchanged regular files in the snapshot. Check paths and conflicts before group commit.
Sessions travel with attachments, media and sidecars. Never transfer non-default workspace files.
Only the default workspace and QQ allow a separate `files` policy. Leave shared QQ roots untouched.
`cache.include` accepts `training/logs/detection`. Settings use an allowlist. Exclude drafts, temporary
files, restart state and backups. Back up affected targets under `.cache/backups/migration/` except
models, corpora and caches. Migration is mutually exclusive with other POST writes.

Sessions use `sessions/chat/<sid>/`, `sessions/agent/<wid>/<sid>/` and `sessions/qq/<wid>/<sid>/`.
Lists read only `metadata.json`. Full loads merge `history.json`, `context.json` and `queue.json`.
Use `SESSION_STORE` for access. Saves stage in `.writing` and publish as `.commit` for recovery on
restart. Converted legacy session JSON files stay in `backups/legacy/`. Attachments and media
move with their session. Drafts use `sessions/drafts/<sid>/`. Checkpoints use `runtime/agent/`.

Retention settings live in `config/cache.json`. Automatic startup cleanup defaults to off. It
covers training groups over age or size limits, excess inactive logs by category and expired
`.tmp` files under `temp/`. Training days and GiB default to 0 (unlimited), log count to 20 per
category, and temporary file age to 7 days. Detection results require manual cleanup. WebUI
training blocks training cache removal. Always exclude settings, workspaces, sessions,
attachments, media, backups and recovery data from cleanup.

**Training logs and progress**. `/api/train/log` reads only `logs\train\` and `/api/finetune/log` reads only `logs\finetune\`. Their event streams are `train-raw` and `finetune-raw` respectively.
`createRunLog` in `web/assert/js/training/logs.js` separates runs by log name. Snapshot `offset` and event `start` and `offset` count UTF-8 bytes. Buffer events during replay, drop overlaps and request a fresh snapshot when a gap appears.
`training_engine.py` reports completed updates with carriage returns without extra evaluations. `training.js` handles partial lines and carriage returns and charts up to 100 recent evaluations. Periodic checkpoint saves alone add no points.
Environment, server, chat and sign logs live under `logs\env\` / `server\` / `chat\` /
`sign\`. Each page reads only its own directory instead of guessing by filename in a flat directory.

**Data and cache**. `training_records.py` parses text, Q&A and multi-turn `messages`. Hold out groups by
normalized question, first question of a conversation, text record or plain text chunk. Different answers to
one question stay together regardless of system instructions or reasoning. `training_data.py` counts text
characters on the training split only. The training `layout=3` fingerprint includes `dialog_format`, relative paths, sizes, modification times,
formats, encodings, Q&A fields, `max_vocab`, `val_frac` and focus types. `data.bin` contains uint16 IDs
then grouped uint64 triples of offset, prompt length and target length. Use read-only `np.memmap`.
Stream the corpus in chunks. Indices and shuffle arrays scale with window count. Reject older layouts.

**Dialogue template**. Training, preview, chat, bridge and project character fine-tuning share
`dlqq-chat-v1` from `character_dialog.py`. Parse `messages` with `role/content` or paired fields and
an optional initial `system`. Strip internal control characters from user data while preserving visible examples.
Reserve one ID each for `system`, `user`, `assistant`, `reasoning`, `final` and `end` in Q&A vocabularies.
Text-only training reserves none. Use only explicit `reasoning_content` on an assistant or question pair,
also accepting `reasoning`, `thinking` or `think`. Each target contains optional marked reasoning followed
by `final`, the answer and one end token. History contains questions and final answers only.
Record the number of usable annotations for each split.

**Loss and sampling**. Text uses continuous prediction. Window each exchange separately. Include preceding
context for long answers and score each target once. Shift once in `WindowPool.padded` and mask
the prompt including the assistant role and padding targets with `-100`. Only project scored positions
to vocabulary logits. Weight accumulated gradients and evaluation by target counts. Log scored targets and
answer targets including markers since process start. Shuffle each group without replacement per pass. Within a random
set of eight batches, group answer windows by length, then shuffle the batches. `dlqq_llm` uses 20% Q&A
for the first 60% of updates, ramps linearly for the next 20%, then stays at 80%. Favor `BELLE` and `OpenQA`
within Q&A. Single-source datasets use the available group.

**Evaluation**. Use fixed windows and leave training cursors untouched. Select by weighted answer loss and
log text separately. Text-only runs use text loss. The mismatch diagnostic swaps current questions and compares
the final answer prefix at fixed positions given `final`, excluding history and reasoning.
Report swapped minus original loss. Training questions, previews and
the mismatch gap do not establish generalization.

**Training graph**. Use `train.py`'s `CONFIG`. Imports and `--check-config` must never load a corpus or
weights or start training. `training_engine.py` owns the model, optimizer, scheduler and memory maps.
Graph state carries step and metrics only. Steps count completed optimizer updates. Stop at evaluation,
periodic saves or the final step. Validate after updates at the first event and last step as well.
Short samples leave `block_size` unchanged.

**Saving and resuming**. Restrict outputs to `model/<name>/` and reject links and `finetune`. Export
inference files at the best metric. `save_dtype` must leave training parameters intact. Checkpoints keep
training precision and publish `trainer_state.json` last. Combined periodic and best saves share a checkpoint.
Retain the union of both policies and prune only within one run. Store the template format and marker IDs in
`meta.json` under `chat_template` for exports and checkpoints. `training_checkpoint.py` checks
`dlqq-scratch-v3`, run identity, output path, corpus fingerprint, vocabulary, settings and weight digest. Check sampling positions against completed updates, batch size and accumulation. Restore the
model, optimizer, scheduler, random state and group cursors. Reject legacy, mismatched and inference-only
directories. Increasing `max_iters` is allowed.

**Chat settings**. Explicit arguments override `properties/train/<config>.properties`, then `meta.json`,
then defaults. Web, command line and bridge share `character_dialog.py`. Web and command line supply up to
eight complete text exchanges. Fit the current question, the full system message when possible, then the newest
whole exchanges. Keep both ends of long questions. Check the template against the vocabulary when loading.
Text-only exports always use continuation. The resident worker must never store history across requests.

**API (OpenAI-compatible, including Ollama)**: `openai_client.py` uses only the standard library
for Responses, Chat Completions, models and embeddings requests. Configs live in
`.cache/config/api/providers.json` and store only `name`, `base_url`, `api_key_env`; an empty env var means
no Authorization header, which is what local Ollama uses. Models are discovered from `/models`; an
Ollama config is enriched through `/api/show` with type, tool, thinking and context metadata. Each
model uses `api:<config-id>/<model>` as its ID. Chat and Agent use `chat`. Service also lists `embedding`.
Official `special` models appear only in the API catalog. The bridge proxies `/v1/chat/completions` and `/v1/embeddings`.
Ollama chat requests use a 600-second timeout; other providers use 300 seconds, so long local
reasoning is not cut off as a 300-second failure.
**Official OpenAI scope.** `openai_models.official` matches only the host `api.openai.com`.
Apply known profiles to IDs returned by `/models` and to cached detections. Dated snapshots and
Healthcare variants inherit the base model. Manual values take precedence over provider metadata
and profiles. Restore presets for legacy `null` values and add `max` to the full legacy
`off/low/medium/high/xhigh` set where supported. Preserve other subsets. New saves record
`reasoning_configured` to preserve explicit opt-outs and custom levels. Model searches ignore case,
whitespace, hyphens and underscores. Apply QQ session restrictions first. Keep provider display
names and model IDs served on third-party hosts out of the official routing decision.

`open_webui_chat` uses `/v1/responses`, `store: false`, `max_output_tokens` and `reasoning.effort` for
listed GPT-5 and GPT-6 reasoning models. Map `off` to `none` only on models supporting that value.
`openai_responses.Turn` keeps ordered output items and encrypted state in memory for the current
tool loop. Wait for completion before executing calls. The bridge forwards external Chat Completions
requests directly. Model capabilities use automatic detection and manual overrides.

- Context and maximum output: when detection is missing the UI shows "unknown (provider default)"
  while a conservative internal budget is used;
- Each Chat Completions model can set `output_field` to the top-level request key for its output budget.
  Official OpenAI defaults to `max_completion_tokens`. Other providers default to `max_tokens`.
  The selector supports custom names. Streaming chat, Agent, QQ, context summaries and RAG chat requests
  share the mapping when sending a request.
- Tool capability: `tool_use` is `native` / `none` / `unknown`, never guessed from the model name;
  Agent allows `native` and `unknown`, hiding only explicit `none`;
- Input types: `input_modalities` contains at least `text`, optionally `image`;
- Thinking: `reasoning_efforts` maps a level to its actual API value; `off` is `null`;
  the UI also offers `default` (Default, sends no thinking parameter) and keeps it distinct from
  an explicit `off`; unknown models get no fabricated four-level list.
  Custom level names retain their case. Chat, Agent and QQ look up the API value by that name.

Clicking a model row on the API tab overrides these fields in
`.cache/config/api/model_overrides.json`; later detection does not overwrite manual values. Context is
read from `/models` fields such as `context_length`, `context_window` and `max_model_len`.

**Context budgets and compaction**

- Use `ContextWindow` for API and CLI requests in Chat (including both sides of web tool calls), Agent and QQ. Count the messages, prefix, tools and images sent on the wire. Codex uses `usable_context` and `codex_prompt`. Responses counts projected `input`, `tools` and replayed items. Start at about one token per four ASCII characters, one per non-ASCII character and 1200 per image. Save `token_scale_model` and `token_scale` for the active model and smooth the estimate using reported input. Codex reports total input, cache reads and output in `turn.completed.usage`. Total input already includes cache reads.
- Trigger at the smaller of 80% of the usable window and the input budget after output reservation and a safety margin. Reserve at most half of the API window for output and respect settings below 1024. Report `threshold` and `limit` in the `context` event. First shorten tool results over 8192 characters. Keep the first 4096 and last 1024 for plain text. `model_tool_row` retains the internal `_dlqq_tool` marker for native JSON. `history_excerpt` rechecks the tool name, shortens individual fields within 5120 characters and sets `data.truncated`. `wire_messages` excludes the marker from provider requests. If necessary, target about 16% for recent history and summarize older tool groups in batches. Budget each batch with the previous checkpoint. API summaries use the matching endpoint and tool definitions. Codex uses a separate invocation of the same model without host tools. Never execute tools during summarization.
- Preserve the current request, recovered and live steering, and the latest pending tool group. If a summary is unavailable, trim by whole groups. Include refreshed workspace, instruction and clock snapshots in the final preflight check. Fail clearly when required content cannot fit. Retry a model step once only after a provider context overflow, before any visible output, and only with a smaller request. Never replay completed tools.
- Chat stores only the replaced prefix in `chat_checkpoint`. Validate the model and original prefix digest after merging paginated history. Browser saves must preserve this field and history reads must omit it. Agent and QQ keep compacted messages in `model_history` and runtime checkpoints. Preserve the separate UI history. All three views update the same progress card by ID with estimates before and after compaction.
- System, context and shared compaction prompts use Chinese. Follow the conversation’s main language for output. Compaction summaries use Chinese section headings by default (primary request and
intent, key technical concepts, files and code, errors and fixes, pending jobs, current work, next
step, and critical context); non-Chinese conversations may translate the headings while keeping the
structure. File paths, commands, errors, identifiers, and other technical tokens remain verbatim.
Summaries are
shown through `inject.items` (`kind=compaction`) as a DSH-style marker: collapsed it shows the
compacted item count and estimated tokens; expanding renders the summary as Markdown. Manual
`/compact` shows the same marker. Tool-result pruning and history trimming use the same marker
family but render “tool-result pruning” / “history trimming”; only `prune` skips the summary,
keeps context snapshots, and does not re-inject AGENTS/runtime context. Summary compaction
re-injects the workspace, current time, and every `AGENTS.md` / `CLAUDE.md` under the working
directory; tool-result-only pruning does not. Manual compaction first shows a “compacting” card
and updates that same card with the result; it is available only while idle, while automatic
compaction still runs at step boundaries. For API and CLI models, Agent's composer accepts `/compact`, and the
same manual compaction is reachable from **＋ → Compact context**. Agent's `max_tokens` defaults to
256K (a model output field wins, bounded by context); it is a per-response output cap, not the
context limit. A status bar below the Chat / Agent composer shows an estimated context ring, the
current-turn and session cache hit rates side by side, and current-turn / session input-output
tokens. All three items stay visible and show “—” when data is unavailable; a config refresh or
model switch must not clear the current session's statistics. Switching the actual Agent model
appends a DSH-style `[模型已切换：...]` context and shows a model-switch card; thinking-only
changes do not. After a model switch the old model's current-turn context/cache/token values are
cleared and re-estimated against the new window; session token totals remain, but a cross-model
cache hit rate shows “—”. Ollama exposes no cache-hit fields, so cache hit shows “—” rather than a
fabricated 0%. Clicking an item opens details and the output cap is no longer always shown. Images use
a fixed visual-token estimate rather than base64 character count. Streaming answers are parsed as
Markdown with about 100 ms throttling (KaTeX is skipped during streaming and math shows literal
`$...$`), then fully rendered when the turn ends.
After an API turn, the UI shows provider-reported current-turn and accumulated-session
tokens: input, output, cached-hit / uncached input and cache hit rate. The rate is
cache read / (uncached input + cache read + cache write). It normalizes DeepSeek's
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` and OpenAI's
`prompt_tokens_details.cached_tokens`; Agent steps are weighted by tokens, missing cache fields
show “—”, and local/Ollama models without cache stats show “—” rather than a fake 0%. Session totals are persisted in
the session JSON under `usage_totals` and survive reopening. Non-Ollama API streams try
`stream_options.include_usage` and retry once without it when the proxy rejects the option.

**CLI model settings** in `.cache/config/cli/model_overrides.json` overlay detection by model ID. Keep
`context_window`, `max_context_window` and the effective percentage separate. Pass manual context to Codex
as `model_context_window`. Chat, Agent and QQ reserve the configured output budget, defaulting to a quarter of the usable window capped at 256K. Model menus explain
the default when there are no reasoning levels. Generation resets its idle timer on process output.
The default is 1800 seconds and 0 disables it. Catalog detection has a separate deadline.

**Workspace permissions.** The Agent composer and QQ session bar share `permissions.js`. Fetch levels on startup, session changes and `mcp-permissions` events. `webui_permissions.py` validates session ownership and resolves paths from the registry. Controls, QQ commands and model calls send `dsh/sessionId`, `dsh/agentId` and the absolute `dsh/workspace` in `tools/call` `params._meta`. Call `dlqq_workspace_permission_get` with empty arguments to read `resource_mode` and `operation_mode`, including in `chat` mode. Send only changed fields to `dlqq_workspace_permission_set` and verify by reading back. MCP handles approvals and shares permissions across the workspace. Keep WebUI out of permission files and never infer levels from denial messages.

**QQ permission commands.** `qq_client.py` and `qq_service.py` share `PERMISSION_COMMANDS`. A separate serial queue handles permission commands during active turns. The ordinary message queue waits for completion at each command’s position so later messages see the result. Release the waiter on approval, refusal and errors.

**Built-in tool permissions.** Check resource access when populating the catalog, before each model step and immediately before execution in `ToolCatalog` and `ToolExecutor`. Filter stale built-ins when restoring snapshots or checkpoints. At `chat` or when access cannot be verified, allow only `qq_send_reply` during QQ turns. Other built-ins require at least `readonly`. Current built-ins use only resource access. The MCP tool switch controls model exposure while permission checks remain active.

**Reading images.** Agent and QQ expose `read_image(file_path)` only to image-capable models. Accept absolute paths on any local drive and workspace-relative paths including `..`. Allow regular PNG, JPEG, WebP and GIF files up to 12 MiB and 40 million pixels per file, at most four per step. Reject links, network shares, device paths, `.git` and `.dlqq`. Keep originals read-only and store copies in session media. In `agent_request_messages` send up to four tool images after their complete group of tool results. Codex CLI uses temporary files for image input.

**Agent built-in tools**. `agent_tools.py` defines local RAGFlow tools
`ragflow_list_datasets` / `ragflow_search` / `ragflow_llm_search`. When the WebUI process can read
the RAGFlow API key environment variable, the tool list shows these tools (selected by default,
individually toggleable); the composer tool button opens a full-screen panel containing both
built-in and MCP tools. `ragflow_llm_search` uses the API/CLI model saved by the RAG tab
(`llm_model` in `ragflow.json`) to rewrite the question before retrieval; it searches with both the
original question and the rewritten query, filters by a minimum similarity, then puts the reviewed
chunks first without discarding the original recall. When the review selects no chunks it falls back
to the original recall by default; strict mode can be enabled in Workflow to return empty instead.
The default minimum similarity is 0.3 and can be changed in Workflow. If no model is selected, the
call returns a clear error.
The retrieval steps are controlled by the RAG tab's Workflow pane: a length/clause heuristic first
classifies simple questions (direct retrieval) versus complex/ambiguous questions (query rewrite).
The question is then decomposed into multiple short queries (for example “五险一金” becomes social
insurance, housing fund, medical insurance, etc.), each searched separately and merged/deduped.
Retrieval is graded by the minimum similarity; failures retry with a lower threshold and wider
candidate set up to a configurable attempt limit, then fall back to raw ranking with a
low-confidence marker. Optional LLM review runs only after evidence passes. Thinking level
(automatic by question difficulty or a fixed off/low/medium/high level) is also configurable. Every
call appends a flow log to `.cache/logs/rag/trace.jsonl`, shown in the RAG tab's
Logs pane for both Config-tab and Agent runs (classification, attempts, hit counts, adjustments,
fallback, duration and errors).
`ToolCatalog` adds the selected and permitted RAGFlow tools. `ToolExecutor` runs them in process.
The retrieval graph uses `BaseRetriever` and `Document` to preserve sources and similarity scores.
Rewriting, decomposition and reranking use the LangChain prompt chains in `rag_prompts.py` with
Pydantic validation. Direct retrieval and model-assisted retrieval share the same retriever.

**Graphs and models**. Chat, Agent, QQ and local character inference use the turn graph in
`agent_workflow.py`. `chat_worker.py` keeps the local model loaded. The `BaseChatModel` adapters
in `llm_models.py` also serve titles, summaries, retrieval and training previews. `WebModelTurn`
handles routing, reasoning settings, output limits and safe retries. Each turn owns a separate
context. `context_workflow.py` prunes tool groups, summarizes history in batches and verifies the
budget. Run compaction and retrieval with `invoke_subgraph` to isolate them from the parent
graph's synchronous persistence and event stream. Return only business results. Disable external
LangSmith tracing at entry points.

**Tools and events**. Use `bind_tools` with the structured tools visible in the current step.
Keep original schemas, argument strings, call IDs and indexes. Submit one call at a time to
`ToolNode`. Return errors for incomplete, unauthorized or unavailable calls. A model retry must
never replay an executed tool. Permission buttons and QQ commands call structured tools directly.
The server supplies the session and workspace through MCP `_meta`. Keep existing event formats
for public reasoning summaries, progress, tools, replies, steering and stops. Web clients consume
the graph's `custom` stream. QQ forwards events synchronously to preserve ordering. The API and
Ollama bridge chains preserve external tool definitions and raw responses. The caller runs its
own tools. `BridgeEmbeddings` handles vector requests.

**QQ bot**. `qq_client.py` connects to the gateway via `websockets` with QQ-specific authentication,
heartbeats and reconnects. `code/qq/qq_service.py` manages `.cache/config/qq/bot.json` (credential
environment variable names only), collects built-in and MCP tools, calls `AgentService` in process and
forwards replies to QQ according to `/show`. The Config, Chat and Logs panes cover the **new-session default model and reasoning level**, root, reply and display settings, service controls and workspace sessions.
On new installations the root defaults to `.runtime/<platform>/qqbot`. Each target ID has a fixed direct child directory.
Moving the root first asks whether to migrate files. When migrating, choose `overwrite` (old files win on same-name conflicts) or `skip` (keep target files).
With `keep_source`, copy only. Otherwise, delete the old root after a successful copy.
`keep_failed` decides whether overwrite failures or skipped files stay in the old directory, defaulting to true.
With `keep_source=false`, remove old files on a best-effort basis and leave undeletable files in place.
`force=true` accepts a destination that is not already a QQ root and writes `.dlqq-qqbot` there.
The workspace tree and current sessions persist in `.cache/workspaces/qq.json`. History uses the existing Agent session store.
The first session retains the legacy ID. The bot handles `/session` before model routing. The QQ tab shows chat and runtime logs.
Logs stream over the `qq-log` SSE
event and can be backfilled from `/api/qq/logs`. The read-only root path uses the native picker with `scope=qq` and confirmation for relocation. QQ reuses the Agent message and step renderers with an explicit QQ container. New turns persist reasoning, tools and answers in the same playback format. QQ history is lazy-loaded by user turn when scrolling to the top, clicking **Load older messages**, or using the right-side turn rail; the rail reuses the Agent tab's in-conversation quick jump. QQ receives Agent events directly inside the WebUI process.
The protocol client was written with reference to Tencent's
public `@tencent-connect/qqbot-nodejs` source; the official Node.js SDK is not used at runtime and
is not distributed. Its MIT license is in `licenses\QQBOT-NODEJS-MIT.txt` and
`THIRD-PARTY-NOTICES.txt`.

`QQTurn` atomically updates the same UI message on the first chunk of each text segment, about once per second during continuous output and at step boundaries. Completion, cancellation and errors trigger an immediate save. On disk, drafts are marked interrupted. The active Agent runtime supplies a live snapshot on read. Each call gets a `tool_id` from its first event, unique within the turn. Preparation, execution and the result share this ID. Model indexes track only outstanding calls. Use the turn and `tool_id` to update the same card across snapshots and live events. Never match by tool name or DOM child position. Replay older steps without IDs in their original order. Log the start of a call only on `tool`.

Agent and QQ pass `-c model_reasoning_summary="auto"` to Codex. Show only public `reasoning` summaries as thinking steps. Display `commentary` separately and exclude it from the final reply and model history. Deduplicate final text and pending calls. On normal completion, the QQ end event and history store the sum of `turn.completed.usage.reasoning_output_tokens` across calls in `codex_reasoning.tokens`. Use `null` if any count is missing. Clear per-turn statistics when `usage` is missing and retain session totals.

The QQ tab shows context usage, cache hit rates, input/output token counts and AI answer action bars. Context injections and compaction reuse Agent step cards. All text sent to QQ prefers Markdown and falls back to plain text on errors. The **Workspaces and sessions** sidebar reuses the Agent tab's resizable layout and remembers the collapsed state.

QQ image messages are downloaded from the event's `attachments`, converted to `image_url` data-URL content blocks for `AgentService`, and saved with the user message in QQ session history; up to 4 images per message, 12 MiB each. The current session model must declare image input (enable it for API models, Ollama vision models are detected automatically); Codex CLI images are written to temporary files and passed through `codex exec --image`.

All group messages enter the QQ service regardless of mentions or the author’s bot flag. Each session stores `messages` plus `reply_mode` / `reply_threshold` / `history_count` / `history_bytes` / `allowed_models` / `show_*` in `.cache/workspaces/qq.json`. Trim by count first, then UTF-8 bytes, keeping at least one message. Both `/model` and the page filter by `allowed_models` and paginate the list. `_msg_index` uses `msg_idx` and `ref_msg_idx` from `message_scene.ext` to recover quoted message details.

QQ dispatches messages in order and runs model turns in the background per session. Reply callbacks retain the inbound target, message ID and sequence counter. Slash commands run during generation. Permission commands keep the existing approval ordering. Apply `/reply` before deciding whether to start a turn or steer one. The default is `all`. `off` ignores ordinary messages, `read` only records them, `at` in groups requires a bot mention or @all, and `all [count]` triggers at the threshold or on a mention. Submit stored history together with the triggering message.

`QQTurn` holds early steering until `meta`, after recovery, then calls `_agent_steer` for the matching runtime. Posting and claiming share the turn lock. The lower-right **未注入历史会话** list combines the selected session’s waiting history, starting requests, pending steering and unclaimed input from stopped turns. Store individual times and previews in `qq_previews` for pending batches so messages remain separate after a stop. Ignore stale responses by workspace, session and request sequence. Never create bubbles from log text or write previews back into model history.

Show messages below the reply threshold as ordinary bubbles whether idle or running. Apply the `/history` limits. Render a right-aligned steering bubble and persist a `user` step only on `steer` confirmation. `/stop` calls `_agent_cancel` directly. Show unclaimed inputs as regular bubbles and recover them on the next trigger. Once the inbox closes, the next turn waits for the previous save to finish.

`/show reply all` forwards each complete Codex CLI progress message and answer immediately, including structured replies with tool calls. Group API deltas at tool, steering and completion boundaries even when tool details are hidden. Never repeat an already sent answer on `done`. `reply final` forwards only the final answer, `simple` leaves text to `qq_send_reply`, and `tools`, `think` and `all` add their configured details.

QQ submits raw MCP tool names in the `tools` request field. Agent assigns model-facing names per server and dispatches calls by their original names. Every QQ turn registers `qq_send_reply` and binds its send callback through a temporary reply key, workspace and session. `qq_send_file` requires a file reply channel and at least read-only resource access. Files must be inside the current QQ workspace. The gateway event determines the recipient and the message being answered. Regular files use upload type 4 and message type 7. File and text replies to the same inbound message share an increasing sequence. Chunking starts at 5 MiB and regular files are limited to 100 MiB.

**MCP / Agent** uses `tools/mcp_client.py` for STDIO (one JSON message per line) and Streamable
HTTP. Enable `dlqq-mcp-stdio` by default with bundled Java and `-json`. Disable `dlqq-mcp-http` by default.
Full Debian packages keep the main JAR, Java, `libs/` and notices in `/opt/dlw/.runtime/linux/`.
The bundled STDIO child and copied HTTP command pass the absolute path of the user's `.runtime/linux`
in `DLQQ_MCP_DATA_ROOT` for the server's `.dlqq/` and default workspace. Leave custom commands alone.
`--without-mcp` disables the built-in STDIO preset, hides the bundled server command and keeps external
servers available. Credits indicates when the server is absent from the package.
The global `enabled` flag controls connections. Disabling a server closes its client, stops retries,
and excludes tools from cached detection results and old snapshots. Chat, Agent, QQ and permission
queries use only globally enabled servers. Permission queries prefer STDIO, then HTTP.
Agent session switches control tool use in that session. Preserve selections while globally disabled.
HTTP connects only to the configured URL, defaulting to `http://127.0.0.1:49129/mcp`.
Startup detection, connection tests, automatic and manual reconnects, and shutdown must never
start, restart or stop the HTTP server. Only STDIO manages child processes. The bundled JAR can
run independently with `--transport http --host 127.0.0.1 --port 49129 --path /mcp -json`.
Keep the JRE's `jdk.httpserver` module and MCP notices.
HTTP carries the negotiated protocol version and `Mcp-Session-Id`. Bypass proxies and reject
redirects for the default local address. After every disconnect, repeat the handshake at the
same URL with a fresh session and reset backoff on success. Concurrent requests for the same
configuration share one handshake. The monitor checks connection state and STDIO children
every 0.5 seconds. Every two seconds it calls
`tools/list` on idle HTTP connections to check availability and refresh the catalog, skipping busy
clients. Disconnects trigger automatic reconnect with exponential backoff from 500 ms to 30 seconds.
A successful reconnect immediately re-fetches the tool list and broadcasts an SSE
`mcp-status` event; the MCP tab and Agent tool cache refresh together. A running server's
`notifications/tools/list_changed` also triggers an immediate tool-list refresh. Removed tools are
dropped and new tools are selected by default. Each request compares the actual tool catalog with
`tool_catalog_snapshot` and, when it changes, injects a “可用工具目录已变化”
context listing added/removed/current tools (modeled on DSH's tool addition/removal records). On the
first turn there is no historical baseline, so it only saves the snapshot and does not inject a tool
change. A running Agent turn also re-fetches MCP tool catalogs before every model step; when tools were added
or removed, it injects the update into the current `messages` and updates that step's `tools`
declaration immediately instead of deferring it to the next turn. An already dispatched
non-idempotent tool call is never replayed automatically.
Model-facing MCP names are `mcp__<serverName>__<rawName>` (normalized to DeepSeek function-name
rules with a stable hash for long/invalid names); `tools/call` still uses the raw name.
`/api/agent/tools` returns both the raw `name` and `public_name`; the Agent selector displays
`public_name` but stores the raw selection.

**OpenAI tool search.** Enable only for official OpenAI when Agent or QQ has more than 128
mounted tools. Keep built-ins direct. `webui_openai_tools.ToolSearch` uses BM25 to search the
selected MCP catalog, with 8 results by default and 16 at most. Native `tool_search` uses client
execution and a `tool_search_output` with the same `call_id`. Other official models use an ordinary
function of the same name and receive matching schemas on the next step. Evict loaded definitions
as needed and recheck routes. Keep the temporary catalog and search entry out of `tool_snapshot`.
CLI and other compatible providers continue to use the original tools.

DeepSeek continues to use Chat Completions. To reduce prompt-cache invalidation, the
session JSON stores a backend-only `tool_snapshot` (`selection` / `tools` / `routes`): while the
user selection and tool definitions are unchanged, MCP reconnects, reordering, or a temporarily
unavailable server reuse exactly the same `tools` array; new tools are appended to the old
declaration tail when possible; tool removal or a same-name schema change rebuilds declarations
and accepts that one cache loss. While a turn is running, a detected catalog change appends the
added/removed/current-tools context and updates that step's `tools` immediately instead of waiting
for the next turn. `GET /api/sessions?id=` omits the full `tool_snapshot`.
Agent accepts API models whose `tool_use` is `native` or `unknown`, hiding only explicit `none`;
MCP is multi-server: `mcp_enabled` is the session master switch, `mcp_servers` stores the enabled
server id list, and `mcp_tools` stores each server's tool selection. The composer popover can
enable A while disabling B and uses a “tool source” selector to edit one server's tools at a
time. Sending passes the enabled `servers` and merged `tools` to `/api/agent/chat`; the
backend pulls tools from every enabled server and routes each call back to the owning server.
When two enabled servers expose the same tool name, the first enabled server wins. New sessions
inherit prior choices or use all globally enabled servers and select all tools on first load. Old
sessions with only the single `server` / `tools` fields are migrated to one enabled server. With the
master switch or a specific server off, its tools are neither sent nor executed. Shared client
connections stay active. Enabling a server with zero selected tools also sends no `tools`. These states are
stored separately. Server/tool changes are saved immediately only for a session that has already
sent a user message; an empty draft whose only change is MCP/model settings is not persisted and
does not appear in the session list. A new session
is not saved as an empty shell when **＋** is pressed; the first actual user message creates and
persists it. Refreshing after only MCP settings changed discards that unsaved draft instead of
creating an empty session. That
first-turn model-history save also writes `workspace_id` and a title, so a session does not become
invisible when the front-end save fails. The
first time the Agent tab opens, a draft session is created and the MCP master switch/tool count is
synchronized from the loaded configuration; the button must show the correct state immediately
rather than waiting for the MCP popover to be opened. The Agent sidebar **Import** button accepts a
DSH v4 session ZIP
exported by the current DeepSeek Harness; older or other formats are rejected. Import builds the
UI `history` from raw append events one-for-one (user messages, AI text, reasoning, tool
calls/results, context injections, and images are never merged or deduplicated; turns without a
final answer stay stopped/incomplete). Media is copied to `.cache/sessions/agent/<wid>/<sid>/media` and
the history stores only `/session-media/<session>/<file>` references, served by an unauthenticated
localhost GET route only when a page renders. `model_history` is folded from the DSH surface
append/replace events to preserve the effective context; images become DataURLs only in the
request copy via `_resolve_dsh_media_messages` and are not written back. `GET /api/sessions?id=`
does not return `model_history`. The target workspace comes from the request `workspace_id`;
without it, `header.cwd` is matched against registered workspaces and then the default workspace
is used. `dsh_import` metadata must survive normal save/move and be removed with its media folder
on delete. A running Agent accepts Enter to queue and Ctrl+Enter to steer: queued messages are
kept in the front-end session state and saved with the session, then sent automatically after the
turn completes; queued rows can be edited, removed, or turned into steering. The multiline
editor reads full text and images from `content`, preserves whitespace and rebuilds the message
with `messageWithImages`. Dispatch pauses while editing or converting a queued item into steering.
Steering goes
through `POST /api/agent/inbox` into the in-memory inbox, and the backend appends the user message
at the nearest step boundary and emits an SSE `steer` event rendered as a user-interjection card.
The client waits for `meta` after pending-message recovery before submitting steering.
Each interjection carries a stable id so right-aligned pending bubbles and SSE `steer` events reconcile by id;
pending bubbles stay outside the answer flow and move into the transcript only after claim.
`POST /api/agent/stop` returns still-unclaimed `pending_steering`; the client converts them into
session-level queue items. At the final boundary, claim messages or close an empty inbox under
the same `AGENT_INBOX_LOCK`. If messages arrived, append the assistant response before them and
keep accepting steering as the turn continues. Network errors preserve the draft or queue item.
Refreshing or closing the
browser disconnects SSE but the backend Agent turn continues in the background and persists; only
`POST /api/agent/stop` explicitly cancels it. Reopening the page restores a background session from
`running` and polls until it finishes. Explicit stop, stream errors and context-overflow failures pass
through one persistence helper that writes completed user messages, tool calls and tool results back
to `model_history`, synthesizing DSH-style `TOOL_NOT_STARTED` / `TOOL_OUTCOME_UNKNOWN` results so the
next turn does not lose the interrupted segment. UI turns with tool/thinking steps but no final answer
also persist their `steps`; when the client is gone the final answer is also written into UI `history`
so it remains visible after refresh. `TurnSaver` uses synchronous LangGraph checkpoints. Changes
such as tool intent and individual results are written atomically to `.cache/runtime/agent/<session>.json`.
A failed write must block the next tool. Bind `.started.json` to the checkpoint ID so reusing a
call ID in a later batch cannot mark that call as started. Acknowledge claimed steering only after
persistence and keep messages that arrived in the meantime. Clear the checkpoint only after a
successful session save on completion or interruption. Compare against `model_history` before
recovery. Restore the conversation context and never deserialize executable tasks.
Session and workspace JSON files are written atomically through a same-directory temp file plus
`os.replace`. After a process/OS interruption, `GET /api/sessions?id=` returns an `interrupted`
summary, and the client shows an interruption notice plus a **Continue** entry point. Accepted but
unclaimed steering is persisted to `.cache/runtime/agent/<session>.pending.json` and restored before
new messages on the next turn.
With tools it loops over
`tool_calls → tools/call → tool result` until the model stops requesting tools; the fixed
8-round cap is removed and the user can stop at any time;
each round uses SSE, the final answer streams token by token; the turn header shows status and
elapsed time, and the current step status (for example "calling …" or "… done, continuing…")
sits immediately after "Running · N s"; it is cleared when the turn finishes, stops, or fails, and
no separate "done" status remains in the composer. Only a session interrupted by a process/OS
shutdown shows an interruption notice and a **Continue** button; a normally completed turn does not
show it, and no text heuristic is used to auto-resume. **Timeline folding rule: when a turn is
collapsed, only user messages (including steering), answers, and fatal errors that end the turn
remain visible. System prompt, tool definitions, tool changes, context injection, reasoning, tool
calls, and compaction summaries must all be collapsible/hidden; expanding the turn exposes them
again.** Clicking the header expands it and each argument/result block expands independently.
Context injection, reasoning, tool calls/results, and answer segments are persisted in the
UI-only `steps` field of each assistant `history` entry and rebuilt when the session is reopened;
`_strip_ui_messages` removes `steps` before sending to the model, so the model context still comes
only from `model_history` and is unchanged.
A collapsed thinking row shows the last non-empty line of its content after “Reasoning”; expanding it
hides that preview and shows the full reasoning text. Turn-status text is driven by explicit phases
(connecting/waiting, thinking, tool-argument generation, tool call, answer); the idle timer only shows
a neutral hint while connecting/waiting and never labels reasoning or answer as tool arguments.
An `inject` event is sent when this turn actually appends `AGENTS.md` / runtime-context / clock
snapshot / tool-catalog-change messages, and on the first request it also shows the complete
`system` prompt and `tools` definitions. Later requests show only content-hash changes; unchanged
requests do not repeat them. All injection cards, including system prompt and tool definitions,
start collapsed and stay folded until the user expands the turn/card. Injection is scoped to the
Agent session that issued the request.
Manual and automatic compaction both inject the full summary into that session and render a
collapsed “Context compacted” card (with a trimming note when no summary is available). Sending a
steering message immediately renders a right-aligned bubble, marked injected when the step boundary
claims it. Expanding a row shows the appended content, tagged “first injection / updated / new
snapshot”. `inject` is display-only and not written into session history.
Chat, Agent and QQ use `tools/dlqq_results.py` to check the initialize response for
`serverInfo.name == "dlqq-mcp-server"` and the original `dlqq_` tool name. Only native
`structuredContent` with a matching `tool` and valid `success/code/data` types is eligible.
`llm/llm_tools.py` places compact JSON in `ToolMessage.content` and sends the full object to
the UI via `artifact` and `tool_result.dlqq_result`. Chat web tools keep JSON valid within a
12,000-character budget and flag shortened results with `data.truncated`. Permission checks
inspect the success status and `data` first. Only the permission adapter handles legacy text permissions.
Timeline steps retain `dlqq_tool`, `tool_label` and `dlqq_result`. `agent/tool-results.js` defers
rendering until expansion. `tools/dlqq-results.js` uses typed fields for files, search, diffs, builds,
lists and errors and exposes the raw JSON. For new tools, check the Java `JsonToolOutput` and
`docx/tools_json.md`, then update Chinese labels and offline checks. Use text nodes for plain text,
older text history and third-party results. Never infer a result card from a name or a JSON-looking string.
Only selected tools run. An unselected or unknown tool returns "tool does not exist" without
calling MCP. Timeline tool titles prefer a
Chinese short label and fall back to the raw name for unknown tools; this is display-only and does
not change model-facing tool names, history `step.name`, or routing. Every reasoning row, answer, and
tool call shows a `YYYY-MM-DD HH:mm:ss.SSS` timestamp in the browser's local system time zone.
Agent requests may include a `tools` name list for multi-select filtering;
`thinking` supports `default/off/low/medium/high` and maps through `reasoning_efforts` to the
actual API value; `default` sends no thinking parameter, while `off` explicitly disables
thinking; unknown models do not fabricate levels. Local character-level models do not support
that control.
DeepSeek thinks by default. For a DeepSeek endpoint (detected from API base URL/name), `off` must
explicitly send `thinking: {"type": "disabled"}`; non-off, non-default levels send
`thinking: enabled` plus the mapped `reasoning_effort`; `default` sends no thinking field and
therefore uses DeepSeek's default (enabled) thinking. Merely omitting `reasoning_effort` does not
mean `off`. After tool results, only local Ollama/Qwen adds an internal continuation user turn so
a pure tool turn is not rejected with "no user query found in messages"; OpenAI-compatible APIs
add no extra user message repeating tool results, preserving DSH-style prefix-cache hits. Server
definitions live in `.cache/config/mcp/servers.json`. Format `version: 2` stores independent presets
and third-party configurations in `servers`. Offer both presets for a missing file. Do not start
processes on read errors. Preserve the STDIO ID and `dlqq-mcp` tool prefix. Move a legacy HTTP entry
to its own ID and retain custom URLs. Never re-enable disabled or deleted presets when reloading.
Expand `${runtime}` to the current project's `.runtime/<platform>` after splitting STDIO arguments.
The built-in preset selects `java/bin/java.exe` or `java/bin/java` and preserves custom commands and the enabled state.
HTTP `result_format: "json"` describes the expected format. `defaults.http_command` from
`/api/mcp/configs` is for copying only. The external server's `-json` flag controls its output.
Never send launch arguments as HTTP request fields.
Keep `"-Dfile.encoding=UTF-8"` quoted in the copied command so PowerShell passes it as a single argument.
Each `tools/call` carries the session id, agent id, and the **session's owning workspace**
absolute path in `params._meta` under `dsh/sessionId`, `dsh/agentId`, and `dsh/workspace`; an MCP
server can isolate session workspaces from that path. `mcp_client.MCPClient.call_tool(name, args, meta=...)`
puts `_meta` into the request parameters.

**Sessions / workspaces / composer**: sessions live in `.cache/sessions/…/<id>/`; the Agent
workspace registry lives in `.cache/workspaces/agent.json`, defaults to
`<project root>/.runtime/<platform>/default_workspace` on new installations, and can add other absolute paths. The Agent sidebar is
a "workspace → sessions" tree; each workspace shows only its own sessions and can contain multiple
sessions. A new Agent session uses the current workspace, or the default when none is specified.
A session stores its `workspace_id` and full `model_history` (system, tool_calls, tool results,
and the final answer); the next request starts from that history and appends the new user message,
so dropped tool messages cannot break prompt-cache reuse. The first request injects the
workspace-instruction baseline (root `AGENTS.md` / `CLAUDE.md`, bounded) and a runtime-context
snapshot (absolute workspace path, process CWD, time zone). Later requests compare before
appending, following DSH: changed instruction files or runtime facts append one replacement user
message, unchanged content is not injected again, and a nested `AGENTS.md` / `CLAUDE.md` found by a
tool touching a file is rediscovered; the clock is checked per step and appends at most once every
10 minutes (including tool-continuation steps). Context snapshots are append-only, following DSH:
older snapshots stay in the history prefix and the new snapshot text says it supersedes them;
deleting or rewriting old messages would invalidate the prompt cache after that point. Tool schemas
are sorted by name for the initial declaration and new tools are appended to the tail where
possible, and OpenAI-compatible tool rounds do not append an extra user message that
repeats all tool results; that compatibility hint is kept only for local Ollama/Qwen. The session
JSON stores `context_snapshot`, `instruction_snapshot`, and `instruction_paths`; frontend saves
must not overwrite these fields.
The system prompt only states that the model runs on “Donglou Qiaoque AI Agent” and gives generic
tool-use constraints; it contains no tool catalog or definitions, so tool changes never rewrite it.
MCP tool calls prefer the
**session's owning workspace** path over the temporary page selection. Workspace paths are chosen
through `/api/workspaces/pick`, which opens the native directory dialog. Sessions support rename,
delete, and moving to another
workspace (`/api/sessions/move`); deletion is irreversible, the front-end dialog requires the
workspace and session names, and `/api/sessions/delete` validates both again using the complete
title. New **Chat and Agent** sessions first save the first 10 characters of the user's first
question as a temporary title while the conversation's current model generates a title
asynchronously in the background; the title follows the language of the first question, is not
forced to Chinese, and is capped at 10 characters when generated. A failed generation keeps the
temporary title, and a manual rename is not overwritten; existing long titles are not truncated by
automatic saves. **QQ session
titles keep their original behavior** (default “Session N”, `/session new [name]`, and rename) and
are not auto-generated. The delete dialog
displays full names wrapped over multiple
lines. Session titles are capped at 10 characters (auto titles use the first 10 characters of the
first user message only as fallback, and manual renames follow the same limit); after a move, every MCP call still
reads the session's current `workspace_id`. Each turn auto-saves; restoring a session restores
history, model, MCP, tools, and thinking. Opening the Agent tab, refreshing, or reopening
the browser prefers the latest non-empty Agent session (`savedAgent` → `last_agent_session` →
global latest; empty sessions are not the default), and only creates a new draft when no saved
conversation exists. Opening an existing session restores the last saved context occupancy, cache
hit rate, and turn/session token values instead of re-estimating from the current history. The Chat / Agent sidebar can be collapsed and resized by dragging its right edge; the
state is stored in browser localStorage. The active tab and most recent session are also stored in
localStorage and restored through the URL hash (for example `#agent`), so refresh/back does not fall
back to the training tab. External `http(s)` links in model output open in a new tab; relative paths
and `file://` URLs only show a “cannot open link” notice without destroying the current page.
Interrupted model/tool turns are not replayed. Multiple
Chat and Agent sessions run concurrently: the frontend keeps per-session DOM, history, usage,
context and AbortController, so switching sessions does not abort background streams. A session
allows only one generation at a time, and Stop affects only the current session. Opening a session
scrolls to the latest message and loads only the newest 5 **user turns** (not 20 messages); older
pages load only after the user scrolls upward (`scrollTop` decreasing, near the top) using
`history_before`. Programmatic scrolling (opening a session, preserving position after a page load,
turn jumps) is guarded by `programmaticScroll` and never auto-loads. When the initial page is
shorter than the viewport a **Load earlier messages** button stays at the top. Older pages can also
load while a turn is running: only older rows are prepended, preserving the live turn DOM and scroll
position. Saves merge with `history_start`. The right edge is a DSH-style centered compact turn rail with fixed spacing,
internal scrolling, an active-turn highlight, and click-to-jump that loads older pages first when
needed. User messages store their full local send time in `ts`, persisted in the session JSON; the
backend strips UI-only fields before sending to the model. The composer has no “New chat” button;
sessions are created from the sidebar or the **＋** on the collapsed side rail. A fullscreen button
in the composer toolbar reuses the same textarea, exits with Esc, and closes when switching
sessions/tabs, creating a session, or sending. Text drafts and caret/scroll positions are stored per
session; image/file pending counters are per session too, so async uploads only update the session
that started them. The **＋** menu at
the left of the composer offers images, `.txt`/`.md` text files and commands; model and thinking
level are combined into one button, and MCP is a single button with a popover. Text files are first
written by `POST /api/attachments` into `.cache/sessions/…/<session id>/attachments/`, and when sending, the
cache absolute path is appended to the end of the user message as `[attachment] ...` lines. The
folder is removed with its session. Later uploads preserve existing attachments.
An attachment path is only a string: a Chat API has no file tools, and Agent file tools may refuse
access when `.cache` is outside the workspace. A status bar below the composer shows the context
ring, cache hit rate, and turn/session tokens. The current-turn and session cache hit rates are
shown side by side. When a
model's `input_modalities` contains `image`, the **＋** menu offers images (at most 4 images, 6 MB
each); Chat / Agent inputs also accept pasted
clipboard images through the `paste` event's `clipboardData.items` / `files`, sharing the
`addImages` validation, preview and DataURL path with file selection. Images are sent as
OpenAI-compatible `image_url` blocks and local character-level models reject them. Image tokens use
a fixed visual estimate, not base64 character count. Images inside chat messages and pending image
previews in the composer can both be clicked to open a larger preview: a delegated listener watches
`.msgs img` and `.imagepreviews img` and shows `#imageViewer`; close it via the backdrop, the close
button, or Esc. This covers user image thumbnails, Markdown images, and pending previews.
The composer's primary button is a single
two-state control: `↑` to send when idle and `■` to stop while generating; it is disabled while
images/files are being read or the request is starting.

**Stopping**. Stop at a dedicated `TURN_END` or the next role ID. Preserve line breaks and literal role names.
Legacy Chinese prefixes are for existing weights at inference only. LangChain keeps reasoning separate from
answers. Web events use `reasoning` and `token`. The bridge uses `reasoning_content` and `content`.
Never route truncated reasoning to the answer. Count actual generated IDs and report `length` at the generation limit.

**Chatting while training**. Release the worker using the same output path and reject chat requests to
the model being trained. Other models remain available.

## 7. Code style

- **File header**: `# -*- coding: utf-8 -*-` plus an `r"""..."""` block (purpose, usage, caveats).
- **Encoding guard**: call `common.setup_stdio()` (or reconfigure stdout/stderr to UTF-8 with
  `errors="replace"`) in every entry point.
- **Comments in Chinese**, explaining *why*, not restating the code; record the measurements that
  justify defaults.
- **Fail fast**: invalid args/env/data → `sys.exit(1)` with an actionable hint; no guessing fallbacks.
- **Never swallow exceptions**: catch concrete types; print or re-raise.
- **Print format**: `[tag] message` with `[数据]` / `[训练]` / `[设备]` / `[错误]` / `[警告]`;
  use `flush=True` inside training loops.
- **Naming**: `snake_case` functions/variables, `UPPER_SNAKE_CASE` constants, `CamelCase` classes;
  config keys match `CONFIG`.
- Use type annotations for LangGraph state and context, LangChain models, tool arguments,
  dataclasses and Pydantic validation.
- **Logging**. Use `print(..., flush=True)` or the WebUI log queue. Do not add a logging framework.
- **Character model definition**. `code/local_model/model.py` wraps `transformers.GPT2LMHeadModel` for
  `training_engine.py`, `chat.py` and `http_server.py`. Only the dedicated fine-tuning entry point
  may load local base models, subject to rule 2.

## 8. Known limitations

- **Old weights are incompatible**: after switching to GPT-2, the old hand-written GPT `.pt`
  files use different parameter names and cannot be loaded; retrain on this project's corpus.
- **Limited context**. Long questions may lose the middle, older turns may not fit and single-turn examples cannot guarantee reference resolution.
- **Small models memorise**: they replay training answers; do not benchmark on the training set.
- **The bridge is not an agent**: no tool calling, no planning; it only validates the pipeline.
- **Too many Agent tools**: selecting 100+ MCP tools consumes a lot of context and makes the model
  more likely to invent a tool name or emit a truncated tool_call; for large files, select only the
  relevant file tools and let the model write in chunks.
- **The WebUI console is local-only**: it binds `127.0.0.1` with a one-shot token.
- **CPU training** is very slow and has no bf16; use it only to smoke-test tiny models.

## 9. References

- Weights: [ModelScope · donglouqiaoque/dlqq-llm-model](https://www.modelscope.cn/donglouqiaoque/dlqq-llm-model)
- Source mirrors: [GitHub](https://github.com/donglouqiaoque/dlqq-llm-webui) ｜ [Gitee](https://gitee.com/donglouqiaoque/dlqq-llm-webui)
- PyTorch docs: <https://pytorch.org/docs/stable/index.html>
- nanoGPT: <https://github.com/karpathy/nanoGPT>
