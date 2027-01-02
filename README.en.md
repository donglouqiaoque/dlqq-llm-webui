# dlqq-llm-webui · Comprehensive local AI toolchain

[中文](README.md) ｜ **English**

## 🎬 Agent demo

<video src="https://www.donglouqiaoque.com/git_res/dlqq-llm-agent.mp4" controls></video>

[▶ Play the Agent demo (MP4, 27 s)](https://www.donglouqiaoque.com/git_res/dlqq-llm-agent.mp4)

Weights trained by this project ｜ [ModelScope model hub](https://www.modelscope.cn/donglouqiaoque/dlqq-llm-model)

**dlqq-llm-webui** is a comprehensive local AI project: it covers character-level GPT-2 corpus
training and chat, an Agent with a tool system, the official QQ bot, OpenAI-compatible
API/CLI models, a local bridge service, MCP/RAGFlow, environment installation, weight
signature verification and release packaging.

Core capabilities:

- **Local models** include GPT-2 training from scratch with a character vocabulary, chat and sampling. Fine-tune supports full and LoRA updates on local HF and Ollama / GGUF text models.
- **Agent / QQ**: the Agent supports built-in tools, MCP tools and RAGFlow retrieval; the official QQ bot supports groups, private chats, images, quotes, reply policies and command keyboards.
- **External models**: OpenAI-compatible APIs, Ollama and Codex CLI; an OpenAI-compatible bridge serves DSH and other clients.
- **Engineering**: a 16-tab WebUI, bundled project Python, environment detection/installation, MCP/RAG configuration, SHA-256 model signing and release packaging.

**Project history**: This project was migrated here from the `dlqq-llm` repository and was then named **`dlqq-llm-train`**. The old repository was deleted and rebuilt; this is a new repository with a fresh commit history; the open-source license was changed from Apache 2.0 to MIT. It has since grown into a comprehensive local AI project and is now further renamed **`dlqq-llm-webui`**.

```
Corpus → grouped holdout → training vocabulary → random GPT-2 → AdamW updates → evaluation and sampling
```

Train builds a character vocabulary from the training split and initializes `GPT2LMHeadModel(GPT2Config(...))` with random weights. Use `chat_demo` to test the workflow. The `dlqq_llm` preset learns both text and dialogue with a single model.

> The old hand-written GPT `.pt` files use different parameter names and **cannot be loaded
> directly**; retrain after switching.

---

## Contents

- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Training a model](#training-a-model)
- [Chatting with a model](#chatting-with-a-model)
- [Using your own corpus](#using-your-own-corpus)
- [Tiers and parameters](#tiers-and-parameters)
- [Runtime modes and VRAM](#runtime-modes-and-vram)
- [Cache management](#cache-management)
- [Directory layout](#directory-layout)
- [FAQ](#faq)
- [Serving the model to DSH](#serving-the-model-to-dsh)

---

## Quick start

Each platform has its own runtime directory. Windows uses `.runtime/win/`, Linux uses
`.runtime/linux/`, and `.runtime/mac/` is reserved for macOS. The Windows installer and Linux
Debian package each include their own runtime. For a Linux source checkout, see
[Checking a Linux runtime](#checking-a-linux-runtime).

On Windows, first run `script\compile_start\compile_start_exe.bat` in a source checkout
(add `-ai` for automation), then double-click `.runtime\win\start.exe`.
In a release, double-click `start.exe` at the installation root.
The launcher first tries to bind `127.0.0.1:49134` exclusively.
If the port is in use or unavailable, an always-on-top dialog shows the executable path and the
conflicting port. Enter a free port from 1 through 65535 and click **Start**. The dialog stays
open on invalid or busy ports. Click **Cancel**, close the dialog, or press Enter on an empty
field to quit. **The launcher starts Python and opens the browser only after a successful bind.**

Double-clicking the same executable again opens that instance's current URL. Separate copies can
run on different ports even when their versions match. Hover over a tray icon to see its port and
launcher path. Copies in one project directory share project data. Use separate directories for
independent data.

**Linux Debian package.** Open the `.deb` that matches your architecture and system libraries
in your system package installer. Open **DLQQ LLM WebUI** from the application menu. The app
runs in the system tray and opens your default browser without a terminal. Tasks keep running
when you close the tab. Click the application icon again or choose **打开 WebUI** (Open WebUI)
in the tray to reopen the same instance. The tray also opens the log or the data directory.
Choose **退出** (Exit) to stop the WebUI and its children. The directory is your user directory
for the package and the project root for a source launch. Startup logs are in `.cache/logs/launcher/` there.
With built-in STDIO MCP enabled, tray-capable server builds also provide a separate icon
for opening the MCP console.
`dlw --check` initializes the user directory and prints its path without starting a service.

The application lives in `/opt/dlw`. User data defaults to `~/.local/share/dlw` or uses
`$XDG_DATA_HOME/dlw` when `XDG_DATA_HOME` is absolute. The user directory retains the relative
paths `.cache/`, `properties/`, `model/`, `res/` and `.runtime/linux/`. The latter holds the
default Agent and QQ workspaces in `default_workspace/` and `qqbot/`. The launcher seeds only
missing configuration, demo model and demo corpus directories. Upgrades and removal preserve
user data. Files in a source checkout stay where they are.

**Linux source checkout.** Run the generator from the project root before first use and
after updating the launcher template or icons.

```bash
bash script/compile_start/compile_start.sh
```

The generator places an executable `start.sh`, `logo.ico` and `logo.png` in `.runtime/linux/`
without installing dependencies. Both `.runtime/` and `.runtime/linux/` must be real directories.
You can create a symbolic link to `start.sh` elsewhere.
Add `--check` to verify the launcher and icon contents and the
execute permissions on the launcher and project Python. This check runs without writing files,
checking packages or starting services.
Once the project Python has the WebUI dependencies from `script/make_runtime/requirements.txt`,
run `./.runtime/linux/start.sh` from the project root. Both launchers detach from the terminal
and use the tray by default. The default address is `127.0.0.1:49134`. You can relaunch on the
same port immediately after exiting from the tray. If another program is using that port,
a dialog lets you enter a free port or cancel. The launcher never switches ports automatically.
For debugging or headless use, pass `--foreground` to `dlw` or `start.sh` and press `Ctrl+C` to quit.

Linux desktop mode uses system GTK 3, GIO and Ayatana AppIndicator (Debian package
`libayatana-appindicator3-1`). The panel controls tray icon sizing and menu fonts. On Linux
desktops the WebUI adapts tab spacing, sidebars and forms to the available browser width,
respecting system and browser scaling. Windows keeps its existing layout and proportions.

The WebUI has sixteen tabs.

| Tab | What it does |
|---|---|
| Train | Edit a character GPT configuration, check the corpus and checkpoints, start from scratch or resume, and follow progress, training and validation loss, and logs |
| Fine-tune | Choose a local HF or Ollama / GGUF model and corpus, check the inputs, monitor loss and export a new result |
| Chat | pick a config and type; the reply streams character by character, and reasoning uses the same collapsible timeline as Agent and is saved with the session; stop at any time |
| Agent | pick a tool-capable API model; run with MCP tools and built-in RAGFlow retrieval tools, or chat without tools |
| QQ | start the official QQ bot service; QQ messages are handled by the local Agent with built-in and MCP tools, and the page shows chat and runtime logs |
| API | connect any OpenAI-compatible service; only the API Key environment variable name is stored |
| CLI | inspect Codex login status, the installed catalog and call logs. Click a model to edit settings |
| Server | run a local OpenAI-compatible bridge; every request shows up on the page in real time |
| Environment | Check Python and accelerators, install training dependencies and optional fine-tuning extensions, and review the last RAGFlow check |
| Config | Edit the separate Train and Fine-tune settings in `properties/train/` and `properties/finetune/`. Saves preserve comments and key order |
| Cache management | see disk usage, preview cleanup, and manage training data, logs, temporary files and detection results |
| Data migration | copy or move selected categories from a current or 0.1.0 project. Preview conflicts and source cleanup before running |
| Signature | compute or verify SHA-256 for the standard weight file in every `model\<name>\` |
| MCP | enable or disable individual servers, configure STDIO / HTTP and inspect tool lists |
| RAG | configure a RAGFlow address, port and API key environment variable; test the connection and load datasets; use the Workflow tab to control retrieval and the Logs tab to inspect each retrieval flow |
| Credits | Open separate WebUI and MCP tabs for project licenses, third-party notices, dependency versions and license texts. The WebUI tab also lists design and protocol references. |

> **Right-click the `start.exe` tray icon → Exit** to stop everything: training, the bridge and any
> signature job. Closing the browser tab is not an exit — training keeps running; reopen the URL.
> The tray menu also opens the WebUI, the current instance's startup log and the install folder.
> Each executable has its own log in `.cache\logs\launcher\`.

The WebUI uses `--config` and `--parent-pid` internally to communicate with its child processes.

## Requirements

On Windows, the WebUI, training, chat, bridge and signature tools use the bundled interpreter.

```text
.runtime\win\python\python.exe
```

| Item | Requirement |
|---|---|
| WebUI | no system Python required; `start.exe` runs the project runtime directly |
| Training / chat / server | also run on the same project Python; a user Python is no longer consulted |
| Build time | `script\compile_start\compile_start_exe.bat` builds the launcher; `script\make_runtime\make_runtime_env.ps1` rebuilds the runtime |
| torch | 2.x; install from the WebUI Environment tab (PyPI / CUDA / ROCm / XPU) |
| transformers | 5.x; installed from the Environment tab together with torch and numpy |
| Accelerator | NVIDIA CUDA, AMD ROCm, Apple MPS, Intel XPU, Ascend NPU, Habana HPU, XLA/TPU and MTIA (requires the matching torch backend); CPU fallback when none is available |

### First-time training dependencies

1. Open the WebUI using the [Quick start](#quick-start) instructions for your platform.
2. Open the **Environment** tab;
3. Press **Detect environment** next to Project Python: it detects the chip type and the
   accelerator exposed by the installed torch (NVIDIA CUDA, AMD ROCm, Apple MPS, Intel XPU,
   Ascend NPU, Habana HPU, XLA/TPU, MTIA), and fills the currently installed
   Torch / Numpy / transformers versions. If torch is already installed, the CUDA field follows
   the installed `+cuXXX` build (for example `2.11.0+cu128` fills 12.8) and the ROCm field follows
   `+rocmX.Y`; the actual detection policy is used only when torch is not installed;
4. Fill the install form row by row:
   - **PyTorch**: choose the chip type; enter the numeric CUDA version
     (e.g. CUDA `12.6`); the Torch library version may be empty (= latest) or pinned;
   - **Numpy**: empty means latest, or enter `2.5.4`;
   - **transformers**: empty means latest, or enter `5.22.2`;
5. Press **Install / update training dependencies** and wait for pip to finish;
   already-installed libraries with the same version are skipped;
6. Press **Detect environment** again to confirm the chip type/driver version and installed versions.

Detect environment handles the chip type/CUDA version and reads installed versions. If torch is
installed, the CUDA field follows the installed `+cuXXX` build (12.8 stays 12.8, even when the driver
reports a newer CUDA). Only when torch is not installed: below 12.6 shows
“未安装-未找到可用的PyTorch版本” and disables installation; 12.6–13.4 uses the actual version
(`cu128`, `cu132`, …); above 13.4 is clamped to the highest supported `cu134`.
Install PyTorch, NumPy and transformers locally for training. The release script builds a separate
environment from the reviewed requirements. It omits local training packages and keeps dependencies
that the WebUI also needs.
Empty version fields mean latest, or pin them manually.
The CUDA PyTorch package is large; pip’s native progress bar is rendered directly in the Environment
page’s terminal log, with an installing indicator and a Stop install button. The log uses xterm’s own
scroll viewport, so dragging works in both directions.
The install log is also written to `.cache\logs\env\install-*.log`; a browser refresh restores it
even after the SSE connection was lost. Live installs keep pip’s native progress bar, while historical
backfill strips intermediate progress frames and ANSI so replaying in a narrow window leaves no fragments.
`2.14.1` is only an example.

Ollama is no longer detected on the Environment tab; it is an OpenAI-compatible API config on the
**API** tab. The WebUI detects it at startup together with Python / MCP / other APIs, then does not
auto-detect again before training, chat, or server start.

The Environment tab installs training packages into the project Python for the current platform.
Windows uses `.runtime/win/python/Lib/site-packages` and CPython 3.14 on Linux uses
`.runtime/linux/python/lib/python3.14/site-packages`. The training process loads torch, so the
WebUI stays available during installation. The installer matches wheels
to the interpreter and platform with `packaging.tags` and applies the bundled version constraints.

`script\make_runtime\requirements.txt` lists runtime requirements. `constraints.txt` records exact
versions and license identifiers. These include bleak and its Windows packages for MCP Bluetooth,
LangChain, LangGraph, Pydantic, Tenacity, Pillow and websockets. `langgraph-prebuilt` provides
the tool node and `langgraph-checkpoint` provides the checkpoint interface. The build follows
installed package metadata to check dependencies, licenses, copyright notices and vendored components.

### Rebuilding the project Python

If the runtime is missing or broken, run in PowerShell:

```text
script\make_runtime\make_runtime_env.ps1
```

The script stages a copy of the read-only `.env\bin\python` sample, installs the runtime requirements
and runs `pip check`, license checks, import tests and offline workflow tests. Before activation,
it points console launchers such as pip at `.runtime\win\python\python.exe` and updates their hashes
and sizes in `RECORD`. It switches to `.runtime\win\python` after staging passes. A failed check at
the final path restores the previous environment. On success it removes only this run's
`python.old-…` backup and reports any cleanup failure.

When upgrading from the flat layout, exit the application and move the Windows runtime,
toolchain, icons and MCP notices together into `.runtime\win\`. Recompile the launcher.
The old `start.exe` contains the previous interpreter path. To keep using the console
commands in `python\Scripts`, rebuild the runtime with a matching Python sample and
`-PreserveInstalled`. The WebUI uses the project interpreter with `-m pip`.
Custom workspace paths stay unchanged. Existing `.runtime/default_workspace` and
`.runtime/qqbot` directories remain usable if the corresponding platform directory is absent.

- **To keep training packages**, pass `-PreserveInstalled` when the Python versions match. This copies
  `Lib\site-packages`, `Scripts` and `share` before applying the pins. A default rebuild requires
  reinstalling training packages.
- `-Source <dir>` selects another CPython sample. `-Packages` adds local packages. Use `-NoPause` or
  `-Ai` for unattended execution.
- `-Plan` only resolves dependencies. `-VerifyOnly` checks the current environment without writing
  files. `-RefreshNotices` regenerates the notices from installed packages and verifies the result.

### Building the release package

#### Windows

```text
script\make_release\make_release_env.ps1
```

Use `-AuditOnly` to check the runtime, license files and offline workflows before compiling or
packaging. Both this mode and `-VerifyOnly` run `script/make_runtime/check_workflows.py`.
The offline checks compare first-party scripts and styles with the references in the home page
and verify that each static route returns the corresponding file.
Tests with simulated responses and in-memory training steps cover streaming, tool order, steering,
cancellation and recovery, compaction, retrieval, local character dialogue, the bridge and training schedules.
With NumPy installed, they also check answer masking, long answers, sampling and resume order on in-memory fixtures.
They never start services, contact providers, read real corpora or train a model. Packaging
copies only files recorded for reviewed distributions and rechecks the environment, workflows and notices.

The script reads `project_name` / `version` from `code\config\version.json`, builds
`.runtime\win\start.exe`, then creates `.release\<project_name>-<version>\`:

- `bin\`: launcher, `code`, `web`, `properties`, `.runtime\win` (minimal Python / Java / MCP jar),
  `model\chat_demo`, `res\chat_demo` and licenses; README files are intentionally not included;
- `zip\`: `*-win-x86_64-bin.tar.xz` (falls back to zip when `tar.exe` is unavailable);
- `exe\`: Inno Setup installer (pass `-Iscc <path>` when `ISCC.exe` is not on PATH). The default
  install directory is `D:\Soft\dlqq\dlw\<version>`. The uninstaller removes `__pycache__`
  under `code\` and its Python packages and offers **Keep / Delete / Cancel**.
  **Keep** preserves `.cache`, `model`, `res` and the Agent workspace. **Delete** removes that data too.
- `.release\.iss_files\`: Inno Setup scripts generated from
  `script\make_release\installer.iss.template`; the template is the only source of the Chinese UI
  text, and `make_release_env.ps1` stays pure ASCII;
- `bin\LICENSE`, `bin\THIRD-PARTY-NOTICES.txt` and `bin\licenses\` belong to the WebUI. The root
  notice points to the [MCP Server project](https://github.com/donglouqiaoque/dlqq-mcp-server-java-server)
  which manages its own licenses.
- The MCP `LICENSE`, `THIRD-PARTY-NOTICES.txt` and `licenses\` sit beside `dlqq_mcp_server.jar` in
  `.runtime\win\` during development and `bin\.runtime\win\` in releases. Java module notices stay under
  `.runtime\win\java\legal\`.

The Python inventory at `.runtime\win\python\licenses\packages.json` covers the packages used by the
WebUI. Under Credits, the MCP tab displays the server's own license files. The release script
copies them verbatim and verifies their contents. When updating MCP, keep the original notices for that version
beside the JAR. Before publishing, check matching source and build materials against
`licenses\SOURCE-AVAILABILITY.txt` and the license terms supplied with each component.

The project copyright notice is at the top of `LICENSE` (`Copyright (c) 2026 鸫楼桥鹊`); there is
no separate `COPYRIGHT` file. Third-party copyrights and licenses, plus the non-distributed
design/protocol references (DSH and the QQ official Node.js SDK), are in
`THIRD-PARTY-NOTICES.txt` and `licenses\`.

Add `-NoPause` or `-Ai` for automation. When packaging an existing launcher with `-SkipBuild`,
the script rejects launchers that still point to the old interpreter path.

#### Linux Debian package

Build on the target Linux architecture (amd64 or arm64) with Bash, coreutils, diffutils, dpkg,
dpkg-dev, binutils and desktop-file-utils. [Check the project Python and notices](#checking-a-linux-runtime)
and run the following command from the project root.

```bash
bash script/make_release/make_release_env.sh
```

The default full build requires Microsoft Build of OpenJDK 25 with `jlink` and `jmods`,
`dlqq_mcp_server.jar`, `libs/`, `LICENSE`, `THIRD-PARTY-NOTICES.txt` and `licenses/` under
`.runtime/linux/`. The server must support `DLQQ_MCP_DATA_ROOT` as described below. The build
uses `jlink` to create a reduced Java runtime and keeps `java/legal/` and the original server
notices. Missing inputs stop the build with an error. To use only the WebUI and external MCP
servers, run the following command.

```bash
bash script/make_release/make_release_env.sh --without-mcp
```

- `--without-mcp` omits the server, Java, Bleak and dbus-fast. Bleak supports Bluetooth.
  The MCP Linux tray also uses dbus-fast. The WebUI tray is available in both packages.
  Both variants share a package name. The full build upgrades the `~nomcp1` build of the same version.
- Add `--audit-only` to either command for read-only checks of the existing launcher, dependencies,
  licenses, demo model signature and offline workflows. A build regenerates the launcher and icons
  by default. Use `--skip-build` to validate and reuse them.
- Output goes to `.release/<project_name>-<version>/deb/`. Before publishing, set `DEB_MAINTAINER`
  to a real `Name <email>` in place of the default `鸫楼桥鹊 <noreply@localhost>`.
  `dpkg-shlibdeps` derives dependencies from the binaries. Prepare the runtime and build on the
  oldest system you plan to support. Check compatibility with `dpkg-deb -f filename.deb Depends`.
- The build trims its copy of CPython, relocates its fallback prefix and build paths and selects
  package files from `RECORD`. It excludes local training packages, caches and personal workspaces.
  For a full build it compares the MCP JAR with the build input and checks the entry point with
  the bundled Java runtime. If the JAR includes a Linux tray module, the build checks that module
  and its D-Bus dependencies with the CPython interpreter shared by the WebUI and built-in MCP.
  It extracts the result in a temporary directory, checks dependencies, licenses and offline workflows
  and runs user initialization twice. It replaces an existing package only after verification succeeds.
  Packaging does not install software or start services.

### Which Python is used

The platform determines the interpreter path. Linux source checkouts and macOS need a separate native runtime.
The Debian launcher creates a per-user virtual environment based on the bundled CPython. Training
dependencies installed from the Environment tab go into this user environment.

```text
Windows  .runtime/win/python/python.exe
Linux    .runtime/linux/python/bin/python3
macOS    .runtime/mac/python/bin/python3
```

- Train and Fine-tune use the project Python and ignore any legacy `python=` override.
- PATH is no longer searched for `python` / `python3` / `py`;
- a missing interpreter reports the expected path. On Windows, rebuild it using
  `script\make_runtime\make_runtime_env.ps1`.
- training, chat, server and signature all use the same project Python;
- restarting the WebUI clears environment-check results, so run the check again.

### Checking a Linux runtime

For Linux x86-64 development, place native CPython in `.runtime/linux/python/` and Microsoft Build
of OpenJDK 25 in `.runtime/linux/java/`. The executable paths are `python/bin/python3` and
`java/bin/java`. For the built-in MCP server, keep the matching `dlqq_mcp_server.jar`, `libs/`,
`LICENSE`, `THIRD-PARTY-NOTICES.txt` and `licenses/` alongside `java/`.
Generate the launcher and site icons as described in [Quick start](#quick-start).
Run `bash script/compile_start/compile_start.sh --check` to verify them separately.

For a local CPython 3.14.10 installation (PSF-2.0), the license is at
`.runtime/linux/python/lib/python3.14/LICENSE.txt`. The `python/VERSION.txt` file lists the
interpreter and locally installed package versions. The Credits tab reads this platform’s WebUI
package inventory from `python/licenses/packages.json`. The full notices in the adjacent
`THIRD-PARTY-NOTICES.txt` exclude separately installed training and fine-tuning packages.
The Environment tab also requires `runtime-constraints.txt` in that directory to install packages.

- **GPU compatibility.** The CUDA version reported by the driver describes driver support.
  For PyTorch 2.11.0 on a Tesla V100 (compute capability 7.0), choose `cu126` for `sm_70`.
  Even if the Environment tab fills in 13.0 from the driver, enter `12.6` for CUDA and
  `2.11.0` for Torch. The `cu128` and `cu130` builds of this release require at least 7.5. See the
  [PyTorch architecture support matrix](https://dev-discuss.pytorch.org/t/dropping-volta-support-from-cuda-12-8-binaries-for-release-2-11/3290).
  Training from scratch uses FP32 on V100. After changing GPUs, repeat detection and confirm
  that a tensor operation runs on the device with the selected build.
- **Dependency resolution.** With `transformers==5.25.1` and `huggingface-hub==2.5.0`,
  `tokenizers==0.23.3` satisfies both packages' constraints. Pinning `tokenizers==0.23.1` requires Hub below
  2.0 and prevents resolution.
- **Scope of checks.** The training and fine-tuning `--check-config` paths validate settings
  and build the workflow without loading weights or training. The offline workflow suite skips
  data tests when NumPy is missing. Review the skip count and verify GPU and bundled MCP separately.
- **Platform limits.** Native file and folder dialogs and cancellation of the installer process tree use
  Windows interfaces. On Linux, enter local paths directly where the field allows editing.
  If the bundled MCP Bluetooth tool reports a missing `python/python.exe`, check that the server
  version supports `python/bin/python3` on Linux. The Bluetooth backend needs Bleak and dbus-fast.
  Installing these packages alone cannot change how the server locates its interpreter.

### Environment checks

- The **Environment** tab is the single source of truth; the shortcut check buttons on Train / Chat /
  Server all check the same project Python;
- The check reports Python version, architecture, torch / numpy / transformers, pip / ensurepip and CUDA;
- If training dependencies are missing, Train / Chat / Server refuse to start until they are installed
  from the Environment tab;
- There is no longer a “different Python per config” case, so multiple-interpreter conflicts are gone.

If the check has not run or fails, training / chat / server do not start; there is no PATH fallback.
CPU is selected automatically when CUDA is unavailable, at the cost of speed.

---

## Training a model

### Train from scratch or resume training

1. Open **Train** and select a file from `properties\train\`. The first descriptive comment appears above the corpus selector. Choose a corpus from `res\`, browse for a folder or type its path. Relative paths start at the project root.
2. Enter a model name and check the output path below it. Set the learning rate, total updates, batch size and model shape. The effective batch size is the batch size times the number of gradient accumulation steps. Expand the other groups to tune vocabulary, Q&A sampling, the optimizer, checkpoints, caching and the dialogue preview. Hover over a field for its configuration key and help.
3. **Preflight** checks even an unsaved draft. It reports the corpus file count and size, training dependencies, output directory and the step available for resuming or the reason it cannot resume. It checks file listings and checkpoint metadata without loading weights, reading corpus contents or testing GPU memory.
4. **Train from scratch** initializes random parameters and asks for confirmation before replacing existing inference files. **Resume training** requires a complete checkpoint from the same run. Both buttons indicate when they will save edits first. Training, fine-tuning and dependency installation are mutually exclusive.
5. The monitor shows completed updates and the latest training and validation losses. After two evaluations, the chart shows up to 100 recent evaluations. During long intervals, the trainer reports progress about every five seconds after completing an update. Loss, throughput and learning rate refresh on evaluation. Collapse the form to widen the log. On refresh or reconnect, the page restores the recent log tail from `.cache\logs\train\`.
6. **Stop** interrupts the process. Only progress saved in a complete checkpoint can be recovered. To resume, select the same configuration and model name with a total update count above the checkpoint step.

### Where the configs are and how to edit them

All under **`properties\train\`**, one `key=value` per line, `#` starts a comment:

| File | Corpus | Tier | Notes |
|---|---|---|---|
| `chat_demo.properties` | `res\chat_demo\` | 4 layers, width 128 | 30 hand-written questions for testing the workflow |
| `dlqq_exam.properties` | `res\dlqq_exam\` | 6 layers, width 384 | 4,562 exam questions |
| `dlqq_llm.properties` | `res\dlqq_llm\` | 8 layers, width 512 | Chinese text and dialogue |
| `dlqq_poem.properties` | `res\dlqq_poem\` | 6 layers, width 384 | Classical and modern poetry |

Both **Train** and **Config** let you edit parameters. Saving preserves comments, blank lines and key order and backs up the previous file under `.cache\config\backups\train\`.
Switching tabs keeps your training draft. Reloading or changing configurations asks before discarding edits. If the same file changes elsewhere, compare your changes before reloading or saving under a different name.

| Key | Meaning |
|---|---|
| `data_path` | Corpus **directory** relative to the project root or an absolute folder path |
| `model` | Model name (no suffix; saved as the HF directory `model\<name>\`) |
| `cache_dir` | Root for `training/<fingerprint>/` (`.cache` by default) |
| `n_layer` / `n_head` / `n_embd` | Model shape |
| `block_size` / `batch_size` | Context length / samples per batch |
| `max_iters` / `eval_interval` | Training steps / evaluate every N steps |
| `lr` / `dropout` / `weight_decay` / `grad_clip` / `seed` | Optimisation |
| `max_vocab` / `val_frac` | Vocabulary cap / validation split |

To add a configuration, select a similar one, change the parameters and use **Save as**. The file name must be new. **Save as only changes the configuration name.** Change `model` as well to keep the existing model.

### What happens without a config

If `data_path` is empty, training stops with a clear error asking for a corpus directory;
it never downloads data.

LangGraph prepares data, builds a randomly initialized model, optionally restores a checkpoint and schedules PyTorch updates and evaluations. `max_iters` counts actual optimizer updates. Evaluation runs after updates, including at the first evaluation or save point and the final step. The final preview uses the last step. The root directory holds the best validation model.

Train never imports an external model, tokenizer or vocabulary. It uses no external inference or answer retrieval. Only Fine-tune can start from a specified base model.
Resume checks the run identifier, corpus fingerprint, vocabulary, output directory, training settings, weight digest and sampler progress before restoring weights, optimizer, scheduler, sampling positions and random state. Inference files alone and older checkpoints cannot be used to resume.
`--check-config` validates settings and builds the graph without loading a corpus, model or training libraries.

---

## Fine-tuning local language models

The Train tab initializes a character-level GPT from scratch. Fine-tune runs supervised training on an existing local causal language model in a separate process. Each tab has its own settings, logs and output locations. Fine-tuning loads local files only. It does not download weights, call an Ollama server or enable model-provided Python code.

1. Use Environment to check and install the training dependencies. For LoRA, GGUF or SentencePiece, select **Install fine-tuning extensions**. This installs PEFT, Accelerate, GGUF and SentencePiece while retaining the installed PyTorch, NumPy and Transformers versions. These optional dependencies are installed locally and excluded from the release.
2. Open Fine-tune and select `properties/finetune/local_lora.properties`. The example expects a previously trained `model/chat_demo` and `res/chat_demo`. If those weights are unavailable, choose your own local base, corpus and output name.
3. Select a model format and pick a discovered model or enter a path. Relative paths start at the project root.
4. Start with a small batch and `max_steps=1` to check memory use. Choose a fresh output name for a longer run. **Preflight** checks files, dependencies and the destination without loading weights. Architecture support and available memory can only be confirmed during loading.
5. **Save** updates a config. **Save as** creates another one. **Save and start** persists edits before running. Training, fine-tuning and dependency installation are mutually exclusive. The latest log under `.cache/logs/finetune/` is restored on refresh. Stopping the process ends the run. Partial runs cannot be resumed.

| Source | Local files and limitations |
|---|---|
| HF | A folder with `config.json`, tokenizer and `model.safetensors` or `pytorch_model.bin`. Standard sharded indexes and the project's `chars.json` are supported. Choose a non-quantized causal model supported by the installed Transformers version. |
| Ollama / GGUF | Use a downloaded `model:tag` (default tag `latest`) or a standalone GGUF path. The registry is read from `OLLAMA_MODELS` or `.ollama/models` in the user's home. Use a complete text model and tokenizer that Transformers can load. Cloud models, shards, extra adapters and vision projectors are excluded. |

[Transformers GGUF loading](https://huggingface.co/docs/transformers/gguf) covers dequantization. Expanding quantized weights for fine-tuning can require several times the file size in memory. LoRA also needs space for this expanded base.

### Data and settings

Choose a UTF-8 file or directory. TXT is trained as contiguous text. JSON accepts a single object or array. JSONL and NDJSON use one object per line. These are example JSONL records.

```jsonl
{"text":"Plain text for continued training."}
{"input":"How many days are in a week?","target":"Seven."}
{"messages":[{"role":"user","content":"How do I greet someone?"},{"role":"assistant","content":"Hello!"}]}
```

Other pairs include `instruction/input/output`, `question/answer` and `prompt/response`. External models use their own chat template when available and readable English role markers otherwise. Prompts and padding are masked. Long answers keep preceding context across windows. Each target token contributes to the loss once.

Project character models reuse their fixed vocabulary and skip unknown characters. Conversation fine-tuning shares `dlqq-chat-v1` with training from scratch. Character bases without these markers still support plain-text fine-tuning. For structured Q&A, start with a model trained from scratch on Q&A using the new format.

| Settings | Meaning |
|---|---|
| `source`, `base_model`, `data_path`, `output_name` | `hf` or `ollama`, local base, corpus path and output folder name |
| `method`, `export` | `lora` or `full`. Use `merged` for a complete model or `adapter` for a LoRA adapter |
| `lora_rank`, `lora_alpha`, `lora_dropout`, `lora_targets` | Rank, scale, dropout and target layers. Use `all-linear` or comma-separated module names |
| `epochs`, `max_steps`, `learning_rate`, `seed` | Passes, total optimizer step cap (0 uses epochs only), AdamW learning rate and seed |
| `batch_size`, `grad_accum`, `max_length` | Microbatch, accumulation and sequence limit. Effective batch size is the product of the first two. Partial batches are normalized by actual supervised token count |
| `device`, `precision`, `grad_checkpoint` | `auto/cpu/cuda`, `auto/fp32/fp16/bf16` and gradient checkpointing. CPU uses FP32. Mixed precision requires compatible CUDA or ROCm hardware. FP16 gradient overflow reduces the loss scale. Skipped updates do not count toward the step cap |

Each run needs a new `model/finetune/<output_name>/` directory. A complete HF export includes the model, tokenizer and `finetune.json`. Models with a standard tokenizer also receive a `Modelfile`. For supported architectures run `ollama create my-tuned -f Modelfile` in the output folder, following the [Ollama import guide](https://docs.ollama.com/import). Character models keep `chars.json`. A LoRA adapter requires the original base. GGUF adapters require a dequantized base from the same file. Local character-model lists in Chat and the bridge continue to use Train configs. Generic HF exports are not automatically added.

To check only settings and the workflow, run `.runtime\win\python\python.exe code\finetuning\finetune.py --config properties\finetune\local_lora.properties --check-config` from the project root.

## Chatting with a model

### Chat through Codex CLI

Install Codex CLI under the account that starts the WebUI and sign in with `codex login`. The fifth startup check locates the executable, checks login status, and reads the visible entries from its installed catalog with `codex debug models --bundled`. The **CLI** provider menu currently lists **Codex**. Click **检测模型** (detect models) to refresh.

Select a specific model in **Chat**, **Agent**, or **QQ**, for example **Codex/GPT-6.2 Astra（CLI）**. The adapter passes its ID, `gpt-6.2-astra`, to `codex exec --model` and uses the existing login. Images use temporary files and `--image`. Agent and QQ show public reasoning summaries, progress messages and tool status as the CLI emits events. WebUI runs the tools selected for the session. CLI models are also available in the Service bridge and RAG LLM retrieval.

WebUI passes `features.respect_system_proxy=true` to each `codex exec` generation process. No changes to your global `config.toml` are needed. Codex follows system proxy rules and uses its built-in provider's WebSocket support and HTTP fallback. In **CLI → Logs**, “遵循系统代理设置” indicates that WebUI requested this policy. System rules may still select a direct connection. When a specific model is selected, generation reuses the bundled model catalog from the latest detection and skips the per-turn remote catalog refresh.

Click a row in **CLI → Models** to set context, output budget, idle timeout, tool support, image input and reasoning levels. Saved changes survive catalog refreshes. Use **恢复检测值** to clear overrides. When no levels are configured, the model picker explains that the model default applies.

- The catalog lists the default and maximum context windows separately. Click **使用最大值** and save to pass the maximum to Codex. Chat, Agent and QQ use the catalog’s effective percentage and reserve room for output. If neither a setting nor the catalog provides an output budget, WebUI reserves a quarter of the usable window, capped at 256K. Codex controls the actual response length.
- The idle timeout defaults to 1800 seconds. Each chunk of process output resets the timer. Set it to 0 to disable the timer. Manual stop remains available.

**Agent and QQ workspace permissions.** Open **权限 (Permissions)** next to Tools in the Agent composer or between the session title and model in QQ. Check the workspace path, refresh the levels, or change resource and operation permissions separately. WebUI calls `dlqq_workspace_permission_get` at startup, when switching workspaces and after saving. Both levels are available even in `chat` mode. Saving sends only changed fields. Approve any increase in the MCP server window. Sessions in the same workspace share permissions. In QQ, changes apply to the selected group or private chat’s workspace.

At resource level `chat`, the only available built-in tool is `qq_send_reply` for QQ text replies. Image reading, RAGFlow retrieval and QQ file sending require at least `readonly`. If WebUI cannot verify resource access, only the QQ text tool remains available. Operation permissions govern MCP actions involving the keyboard, mouse, screen and peripherals. Turning off the session’s MCP tool switch keeps permission checks active for built-in tools.

**Reading images in Agent and QQ.** With image input enabled, `read_image(file_path)` reads local images accessible to the WebUI process. Absolute paths may be on another drive. Relative paths start at the workspace and can use `..` to reach a parent folder. It accepts regular PNG, JPEG, WebP and GIF files up to 12 MiB and 40 million pixels each, up to four per step. Links, network shares, device paths, `.git` and `.dlqq` are blocked. The original is read-only. Session media stores a copy and subsequent requests include up to four recent tool images. Codex CLI uses temporary files for image input.

**Image privacy.** QQ messages can prompt the model to read images outside the workspace. Remote models receive these images. QQ file delivery through `qq_send_file` stays limited to files inside the current workspace.

Open **CLI → 日志 (Logs)** to inspect startup checks, manual checks and individual Chat, Agent or QQ calls. The view follows the latest call by default. Pick a call from the menu to follow its output and exit status separately. Progress updates redraw in place. Login checks show only the result to protect account information. WebUI keeps running calls and the latest 24 finished calls in memory, with up to 1,048,576 characters per call. History survives page refreshes and starts fresh when WebUI restarts.

Use the **Chat** tab:

1. Select a local training configuration with available weights. The app matches names in `properties/train/` to `model/<name>/`.
2. Adjust `chat_temperature`, `chat_top_k`, `chat_repeat_penalty` and `chat_max_new` for that configuration under Config.
3. type and press Enter — the reply streams character by character; the bottom-right button is a
   single send/stop control (↑ when idle, ■ while generating) that stops the current session.

- Switching models does not need a page reload: the old model is released first (VRAM included);
- Starting training releases the resident character model at the same output path. Other models remain available.
- Web chat and the command line supply up to eight recent complete text exchanges. Both paths and the bridge use the training template and fit whole pairs within `block_size`, newest first. Long questions keep both ends and role markers. History includes questions and final answers only. Each request supplies its own history.
- Chat shows a separate reasoning card when the model produces that segment. The bridge accepts an initial `system` message. Both streaming and non-streaming responses use `reasoning_content` for reasoning and `content` for the final answer. Hitting the generation limit during a reasoning segment keeps it separate.
- Unknown characters are skipped. A prompt with no recognized characters produces an error. In the new template, a dedicated end or role ID stops generation. Line breaks and literal role names in ordinary text are preserved. Continuation uses only the current input.
- assistant replies are rendered as Markdown, including `$...$` and `$$...$$` math via local KaTeX;
  user messages and steering messages are also rendered as Markdown, including code blocks,
  tables, lists and safe links;
  every user message and AI answer offers **Show raw / Show Markdown / Copy raw**;
  the buttons are folded by default and expand when the message is clicked; on both non-final
  and final AI answers only the buttons fold, while the answer text stays visible; empty answers
  still expose the actions; the final AI answer also shows this turn's cache hit rate and
  input/output token counts;
- the header shows the current version and whether it is a **stable** or **preview** build;
- the header theme menu offers **Follow system / Dark / Light**; the choice is stored locally
  and follows the OS theme when set to system;
- The **Data migration** tab lets you choose copy or move, conflict handling and retention by
  category. Sessions travel with attachments and recovery records. Refresh after the backend restarts.
- API models (including Ollama) combine the model and thinking level into one composer button
  based on metadata or manual settings. With no levels, a notice at the top explains the model default. The first thinking
  option, `Default`, sends no thinking parameter and lets the provider use its own default; only
  `Off` explicitly disables thinking.
- A **Web tools** toggle sits to the right of the model button and is available for API / Ollama
  models that support tools. When enabled, the WebUI gives the model the
  `dlqq_deepseek_web_search` (search) and `dlqq_deepseek_web_fetch` (page fetch) tool definitions
  from `dlqq-mcp`; the model initiates the calls, results return as `tool` messages and the turn
  continues. Tool failures are returned as failed results and do not abort the turn. The system
  prompt and time are injected only on the first request or when they change; tool
  definitions/changes are injected only when the toggle or tool schema changes, and can be
  expanded from the turn header. Chat sessions use the current platform's default Agent workspace
  for MCP.

### Two modes

- **Dialogue mode** uses the model's dialogue template and predicts the assistant response.
- **Continuation mode** writes on from the current text. New models trained solely on plain text use this mode automatically.

---

## Using your own corpus

**All corpora live in one directory** (`data_path` accepts directories only, not single files).

Create a folder under `res\`, e.g. `res\my_corpus\`, and drop files in:

```
res\
  my_corpus\
    part1.jsonl
    part2.jsonl        ← multiple files, with text and questions identified per record
    notes.txt
```

Supported files:

| File | Handling |
|---|---|
| `.jsonl` with Q&A fields such as `input` and `target` | Converted to structured exchanges. Optional `system` and `reasoning_content` fields go on the same record |
| `.jsonl` with `messages` | Optional initial `system` message followed by alternating `user` and `assistant` messages. Score each answer separately and split by first question |
| `.jsonl` with `text` or a `.txt` file | Predict the next character of plain text |

Existing question and answer fields still work. For new JSONL data, use one object per line with a `messages` list. Each message carries `role` and `content`. Separate records do not share history. Put follow-up questions in the same record.

```jsonl
{"input":"什么是过拟合","target":"模型在训练集上表现很好，换成新样本时表现变差。"}
{"messages":[{"role":"user","content":"我想种薄荷。"},{"role":"assistant","content":"先选一个排水好的花盆。"},{"role":"user","content":"它需要光照吗？"},{"role":"assistant","content":"需要，可以把花盆放在有阳光的窗边。"}]}
{"messages":[{"role":"system","content":"用中文回答。"},{"role":"user","content":"三盒笔，每盒两支，共几支？"},{"role":"assistant","reasoning_content":"3 × 2 = 6","content":"一共六支。"}]}
```

Put the final answer in `assistant.content`. Only explicit text annotations in `reasoning_content` or its aliases `reasoning`, `thinking` and `think` train a reasoning segment. Ordinary examples train direct answers. The trainer neither generates annotations nor treats XML examples in the body as control tokens.

**Leave control markers out of your dataset.** These two readable `dlqq-chat-v1` sequences omit the optional system message.

```text
<|user|>你好<|end|><|assistant|><|final|>你好！<|end|>
<|user|>三盒笔，每盒两支，共几支？<|end|><|assistant|><|reasoning|>3 × 2 = 6<|final|>一共六支。<|end|>
```

With Q&A data, the vocabulary reserves one ID each for `system`, `user`, `assistant`, `reasoning`, `final` and `end`. Each marker above occupies a single token. The prompt ends with `<|assistant|>`. Prediction starts at the next marker. Ordinary text still uses character encoding. Text-only training reserves no dialogue IDs.

**Use a new model name and train from scratch to adopt the template.** Existing character weights still support inference in their original format. The new vocabulary and sample indices prevent resuming old checkpoints. The first run builds a new cache automatically. Keep the old cache and existing Q&A files as they are.

On **Train**, select the corpus folder, choose a new model name, set the total updates and use **Save as**. This example trains for 5,000 updates.

```properties
data_path=res/my_corpus
model=mymodel
max_iters=5000
```

A small sample can verify the workflow. Size alone cannot predict dialogue quality. Test relevance, paraphrases of new questions, follow-ups that depend on history and natural stopping.

Encodings are detected per file (UTF-8 / utf-8-sig / gb18030 / big5), so Notepad's GBK
files work as-is.

### Clean downloaded corpora first

Wikipedia dumps and web crawls cannot be fed directly (`{{templates}}`, `[[links]]`,
mixed languages and ads). Cleaning strips wiki markup, normalises whitespace, filters by
length and Chinese ratio, and de-duplicates lines. The helper scripts that do this are local
tools, not shipped with the repo — usage in AIRES.md.

It strips wiki markup, normalises whitespace, filters by length (`--min-chars`) and
Chinese ratio (`--min-zh`), de-duplicates lines, and writes a `.txt` (blank line between
paragraphs) or `.jsonl` the trainer can read.

---

## Tiers and parameters

| Preset | Layers | Heads | Width | Context | Batch | Use |
|---|---|---|---|---|---|---|
| `chat_demo` | 4 | 4 | 128 | 256 | 8 | Workflow check, prone to memorization |
| `dlqq_exam` | 6 | 6 | 384 | 512 | 16 | Exam questions, options and explanations |
| `dlqq_llm` | 8 | 8 | 512 | 512 | 16 | General Chinese text and answers |
| `dlqq_poem` | 6 | 6 | 384 | 256 | 32 | Continuation |

Edit the settings on **Train**, on **Config** or in the properties file.

```properties
n_layer=6
n_embd=384
lr=0.001
max_iters=5000
```

Common keys:

| Key | Default | Meaning |
|---|---|---|
| `data_path` | none | Corpus directory; training errors out when it is empty |
| `model` | `mymodel` | Output under `model/<name>/`. The training config maps `model` to the script's `out_path` |
| `max_iters` | 2000 | Training steps — the simplest "how long" knob |
| `batch_size` | 32 | Samples per step; lower it when VRAM is tight |
| `block_size` | 128 | Model context, at least 16. Right padding keeps the model shape fixed |
| `lr` | 3e-4 | Learning rate |
| `dropout` | 0.1 | Raise it for small corpora |
| `eval_interval` | 200 | Evaluate (and maybe save) every N steps |
| `max_vocab` | 8000 | Training characters including reserved dialogue characters. Zero allows up to 65,536 |
| `val_frac` | 0.05 | Target holdout fraction by question or text group. Actual counts vary |
| `qa_ratio_start` / `qa_ratio_end` | 0.20 / 0.80 | Initial and final probabilities of a Q&A batch in a mixed corpus |
| `qa_ramp_start` | 0.60 | Start of the transition. Ramp linearly for half the remaining steps, then hold |
| `qa_focus_kinds` | empty | Comma-separated, case-insensitive `kind` values to prioritize |
| `qa_focus_ratio` | 0.80 | Sampling probability and validation weight of the focus group when both groups are present. Strictly between 0 and 1 |
| `cache_dir` | `.cache` | Root for tokenised pairs in `training/<fingerprint>/` |
| `prompt` | empty | Sampling prompt after training; auto-picked when empty |
| `data_format` | `auto` | `auto` / `txt` / `jsonl`; auto sniffs extension and header |
| `q_field` | empty | jsonl question field; inferred when empty |
| `a_field` | empty | jsonl answer field; inferred when empty |
| `eval_iters` | 50 | Budget for fixed evaluation batches. Small sets are sampled without repetition |
| `grad_accum` | 1 | Gradient accumulation to fake a larger batch |
| `warmup_iters` | 0 | LR warmup steps; 1000–2000 for long runs |
| `lr_decay` | `cosine` | `cosine` decay / `none` constant |
| `min_lr_frac` | 0.1 | Decay floor = `lr × this` |
| `grad_checkpoint` | `False` | Checkpointing: less VRAM, ~20–30% slower |
| `save_every` | 0 | Extra forced save every N steps (0 = only keep the best model) |
| `keep_best_checkpoints` | 1 | Keep the latest N validation-best checkpoints; 0 = keep none, -1 = unlimited |
| `keep_forced_checkpoints` | 1 | Keep the latest N forced checkpoints; 0 = keep none, -1 = unlimited |
| `save_dtype` | `fp32` | Export precision for best weights. Options include `fp16` and `bf16`. Resume checkpoints retain training precision |
| `chat_mode` | `True` | `False` enables continuation without dialogue markers |
| `chat_temperature` | 0.8 | Sampling temperature; higher is wilder |
| `chat_top_k` | 40 | Sample from the top K; 0 = no truncation |
| `chat_repeat_penalty` | 1.0 | Penalize repeats among the last 64 generated characters. Set to 1 to disable. Prompt characters are excluded |
| `chat_max_new` | 180 | Maximum new tokens per turn, including optional reasoning, answer and control tokens |

`chat_*` keys are **dialogue parameters** stored in the checkpoint. Both the web chat and the
bridge resolve them by this priority (editing properties takes effect without retraining):

```
explicit parameter  >  properties\train\<config>.properties  >  value in the checkpoint  >  default
```

---

## Training `dlqq_llm` longer (optional)

`dlqq_llm` trains directly from `properties\train\dlqq_llm.properties`; to train longer, edit
that file — no extra config needed:

| Parameter | Effect |
|---|---|
| `max_iters` | Total optimizer updates. `batch_size × block_size × grad_accum` is an upper bound on positions per update. The log reports scored targets |
| `grad_accum` | Accumulate gradients to fake a bigger batch |
| `warmup_iters` / `lr_decay` / `min_lr_frac` | Warmup + cosine decay; a must for long runs |
| `grad_checkpoint` | Checkpointing: less VRAM, 20–30% slower |
| `save_every` | Extra forced checkpoint every N steps (0 = only keep the best model) |
| `keep_best_checkpoints` | Keep the latest N best checkpoints; 0 = none, -1 = unlimited |
| `keep_forced_checkpoints` | Keep the latest N forced checkpoints; 0 = none, -1 = unlimited |

For example, raise `max_iters` from 150000 to 180000 and select **Resume training**. Learning rate and sampling schedules use the new total. After changing data, vocabulary, window, batch size or sampling settings, choose a new model name and train from scratch.

---

## A tiny exam demo (`dlqq_exam`)

Repo size is limited (Gitee caps a single file at 50 MB). `chat_demo` is 30 hand-written
Q&A pairs (13 KB) — enough to smoke-test the pipeline, but thin to play with.
`dlqq_exam` uses an **exam question bank** instead: far more information per byte.

Two steps:

```bat
REM 1) Prepare the exam corpus: merge C-Eval / gaokao / biology into res\dlqq_exam\dlqq_exam.jsonl
REM    (the corpus is not in the repo — download and merge it yourself)

REM 2) Train and chat
REM    Double-click .runtime\win\start.exe, pick dlqq_exam on the Train tab.
REM    Then pick dlqq_exam on the Chat tab to chat.
```

Staying under 50 MB comes down to these lines in `properties\train\dlqq_exam.properties`:

```properties
# half-precision weights, half the size
save_dtype=fp16
# checkpoints always keep the optimizer; cap best and forced snapshots separately
keep_best_checkpoints=1
keep_forced_checkpoints=1
```

`model\dlqq_exam\` only holds the best weights and never contains an optimizer; checkpoints are for
resuming training.

With the current corpus and settings, 4,478 of 4,562 questions go to training and 84 to validation. Check the logs for counts on your data.

> **Attribute the sources**, including C-Eval and gaokao-benchmark where applicable.
> Duplicate questions stay together, but near duplicates may remain. Do not claim independent benchmark results on this material.
> C-Eval is licensed CC BY-NC-SA 4.0 (non-commercial); do not redistribute this corpus.

### Where corpora come from (ModelScope only, direct in mainland China)

| Dataset (ModelScope repo) | Size | Use |
|---|---|---|
| `philexohf/LLM-Pretrain-Data` | ~24.6 GB / 4.96 B tokens | **Preferred pretraining**: web 55% + news 27% + wiki 12% + encyclopedia 6%, cleaned and deduped, one document per line |
| `AI-ModelScope/chinese-fineweb-edu` | ~290 GB | Subset when you only want web text |
| `OmniData/C-Eval` | 1.5 MB | 52-subject multiple choice |
| `opencompass/gaokao-benchmark` | 5.7 MB | Gaokao multiple choice |
| `pandayi/Biology_subject_of_college_entrance_examination` | 0.2 MB | Gaokao biology (with explanations) |
| `SHPDataGR/medical-exam-question-bank-json` | 35 MB | Medical exam bank |
| `tongyi_dianjin/CFLUE` | 66 MB | Finance qualification questions |

Downloads:

```bat
REM Exam data: download C-Eval / gaokao-benchmark / gaokao biology from ModelScope and merge
REM            (ModelScope only — no GitHub, no HuggingFace, no login)

REM Pretraining text: download, clean into jsonl, drop it into the corpus folder the config points at
```

Downloading and cleaning are done by local helpers (not shipped with the repo) — usage in
AIRES.md. The resulting jsonl goes straight into the corpus folder the config points at, so
download and train.

### How big is the pretraining corpus, and why 2 GB by default?

The helper can list the corpora and their sizes — usage in AIRES.md:

```
mix      philexohf/LLM-Pretrain-Data
         1 file available, 12.72 GB total
fineweb  AI-ModelScope/chinese-fineweb-edu
         302 files available, 311.44 GB total
```

| Corpus | Total | Notes |
|---|---|---|
| `mix` (train.txt) | **12.72 GB** ≈ 4.5 B tokens | web + news + wiki + encyclopedia, one doc per line |
| `fineweb` | **311 GB** (302 parquet shards) | Education-oriented web text, shard by shard |

The 2 GB limit sets a download budget. `dlqq_llm` processes at most 8,192 positions per update or about 1.23 billion over 150,000 steps. Prompts, padding and unsampled text do not contribute targets. Check answer quality, scored character counts and held-out performance before downloading more.

For the full set pass `--max-mb 0` (download until done), or `--max-mb 8000`.

---

## Training on GB-scale corpora

### Training on both text and answers

1. Stream the files in batches. A stable hash assigns questions or text groups to training and validation. Identical questions with different answers stay together, as do all answers in a multi-turn record. Only the training split supplies vocabulary counts.
2. In `.cache/training/<fingerprint>/`, `data.bin` contains 16-bit character IDs and 64-bit sample indices. `meta.json` records groups, counts and vocabulary. The first run builds the new layout. Later runs reuse matching caches through read-only memory maps.
3. Plain text uses next-character prediction. For dialogue, only the current assistant's optional reasoning, final answer and corresponding markers contribute to loss. Mask the system message, history, question, assistant role and padding. Independent exchanges stay separate. Longer answers use overlapping context and score each target once.
4. Each group is shuffled without replacement per pass. Nearby batches group answers of similar lengths to reduce padding. Gradient accumulation and loss aggregation use the number of scored targets.

For `dlqq_llm` the Q&A batch probability starts at 20% for the first 60% of updates, increases linearly to 80% over the next 20% and stays there for the last 20%. Within Q&A, 80% of batches prioritize `BELLE` and `OpenQA`. Actual character shares vary by length. Single-source datasets use the available group throughout.

### Checking whether answers improve

- The data log shows how many training and validation examples carry reasoning annotations. It reports the number and percentage of answer targets, including optional reasoning, final answers and their markers. Counters restart on resume.
- Evaluation uses fixed held-out windows. With Q&A data, `val` combines answer losses using their group weights and selects the best model. Text loss is separate. Text-only models use text loss.
- The question mismatch gap compares final answer prefixes after swapping the current questions in a held-out subset. It excludes history, reasoning and control markers from scoring. Positive values suggest the original questions help the model predict the answers. Near zero, a falling loss may only reflect common phrasing.
- Try unseen questions, paraphrases and follow-ups that refer back to the conversation in Chat. Check relevance and natural stopping. The training preview and validation loss cannot establish conversation quality on their own.

### Adding data: drop files into the directory

`data_path` accepts a directory; `dlqq_llm.properties` points at one:

```properties
data_path=res/dlqq_llm
```

Files are read in filename order. Each record is classified separately.

| What you put in | Handling |
|---|---|
| `*.jsonl` with Q&A fields or `messages` | Index independent exchanges or multi-turn records |
| `*.jsonl` with `text` | Group by text record |
| `*.txt` | Learn continuation from chunks of text |
| Subdirectories | Scanned too (hidden ones skipped) |

Adding, removing or editing files changes the cache fingerprint, so **the next run
re-tokenises automatically** — no manual cache cleanup.

To grow the corpus, download from ModelScope (no GitHub / HuggingFace / login); downloading
and cleaning are done by local helpers — usage in AIRES.md.

It filters by length and Chinese ratio, de-duplicates lines, and writes
`pretrain-mix-000.jsonl`, `pretrain-mix-001.jsonl`, … at ~200 MB each. **Existing files are
never overwritten** (numbering continues). A progress bar runs during download and it prints
"corpus directory now has N files / X GB" at the end. Then double-click `.runtime\win\start.exe` and
pick `dlqq_llm` on the Train tab.

---

## Training a poetry model (`dlqq_poem`)

`dlqq_poem` uses a six-layer character model with width 384. The corpus includes classical Chinese poems, Song ci and modern poetry.

The corpus holds **poem text only — no `诗：` / `词：` labels**, so the model writes poems
instead of repeating labels.

### 1. Download the corpus

The three sources (poems 43 MB, ci 19 MB, modern 57 MB) are downloaded and cleaned by local
helpers — usage in AIRES.md.

| Source | Repo | Size | Content |
|---|---|---|---|
| `shici` | `modelscope/chinese-poetry-collection` | 43.4 MB | Tang to Qing poems |
| `songci` | `peaceminuczy/songci` | 18.7 MB | Song ci |
| `modern` | `Iess/chinese_modern_poetry` (hf-mirror.com) | 56.6 MB | Modern poetry (Chinese poets + translations) |

Everything lands in `res\dlqq_poem\` as `shici-000.jsonl`, `songci-000.jsonl`,
`modern-000.jsonl`. Existing files are kept, a progress bar runs, and lines break at
punctuation.

> Older corpora carried `诗：` / `词：` prefixes. The script detects such files and **stops,
> telling you to delete them** (`del res\dlqq_poem\*.jsonl`); otherwise old and new files
> mix the labels into the text.

### 2. Train

```bat
REM Double-click .runtime\win\start.exe, then pick dlqq_poem on the Train tab.
```

`properties\train\dlqq_poem.properties` is tuned to the actual corpus:

| Item | Value | Rationale |
|---|---|---|
| Shape | 6 layers, width 384 | Character model |
| `block_size` | 256 | Maximum continuation window |
| `batch_size` | 32 | Up to 8,192 positions per step |
| `max_iters` | 15000 | About 123 million positions |
| `max_vocab` | 7000 | Counted on the training split |
| `chat_mode` | `false` | Continue without adding role markers |

The root holds the best validation model in fp16. A periodic checkpoint is saved every 2,000 updates.

### 3. Let it write

The corpus is bare text, so "chatting" means **give it a start and it continues**:

```bat
REM Double-click .runtime\win\start.exe, then pick dlqq_poem on the Chat tab.
```

```
你  > 春
它  > 风暖鸟声碎，日高花影重。
      ...
```

- One or two characters → it starts a line from there;
- A line of poetry → it continues;
- A modern-poetry sentence → it continues in that style.

`code\chat\chat.py` reads `chat_mode=false` from the model configuration and continues directly from the input text.

Sampling parameters also live in `properties\train\dlqq_poem.properties` and take effect
**without retraining**:

```properties
chat_mode=false
# Allow more variation in continuation
chat_temperature=1.0
# 0 = sample from the full vocabulary
chat_top_k=0
chat_repeat_penalty=1.0
chat_max_new=160
```

The Chat and Server tabs both read these; to change them temporarily, edit the same keys in the
properties file and restart that tab/service.

---

## Runtime modes and VRAM

The training log reports the device and selected precision. The Environment tab lists detected accelerators.

`code\core\device_utils.py` checks devices in the following order.

```text
cuda (NVIDIA CUDA or AMD ROCm)
  → xpu (Intel)
  → mps (Apple)
  → npu (Ascend)
  → hpu (Habana)
  → xla (TPU)
  → mtia
  → cpu
```

CUDA and XPU use mixed precision if the backend supports bf16. Other devices use fp32. Training falls back to CPU when there is no supported accelerator.

If VRAM is tight, halve `batch_size` and double `grad_accum`. For `dlqq_llm`, try 8 and 2 to preserve a 512-character context and 16 samples per update. You can also enable `grad_checkpoint` to save memory. Start from scratch after changing batch size or architecture.

---

## Cache management

Starting with `v0.1.1-alpha.1`, the WebUI organises existing data on first startup and records
schema 2 in `.cache/version.json`. Exit the old version and back up important data first. Avoid
sharing the directory between versions. Converted session JSON files are kept under
`backups/legacy/`. Unreadable legacy sessions stay in place. Training files move under their
existing fingerprints. Training checks the tokenisation settings, corpus fingerprint and binary
length before reuse. Cross-project migration accepts the current directory layout and the flat
0.1.0 layout. Legacy sessions are split into parts at the destination.

| Directory under `.cache` | Contents |
|---|---|
| `config/`, `workspaces/` | API, MCP, QQ, RAG, retention settings, configuration backups and the Agent and QQ workspace registries |
| `sessions/` | Chat uses `chat/<id>/`. Agent and QQ use `agent/<workspace ID>/<id>/` and `qq/<workspace ID>/<id>/`. Metadata, history, context, queue, attachments and imported media are stored separately. Unsaved attachments start under `drafts/<id>/` |
| `runtime/agent/`, `backups/` | Recovery data and historical backups |
| `training/<fingerprint>/` | Rebuildable `data.bin` and `meta.json` pairs. Custom `cache_dir` roots use the same layout |
| `detection/`, `logs/`, `temp/` | Detection results, logs by category and temporary files. Live CLI and QQ logs remain in memory |

Cache management scans this installation’s `.cache` only. Remove individual training groups or
save a policy and review the resulting cleanup plan. Training age and size limits both default
to 0 (unlimited). The oldest unused groups go first when over the size limit. The default policy
keeps the latest 20 logs per category for training, environment, bridge, chat and signing, and
keeps temporary files for 7 days. **Automatic startup cleanup is off by default** and applies only
to these three groups. Detection results require manual cleanup. WebUI training blocks training
cache cleanup. Avoid cleaning the corresponding cache during standalone command-line training.

Manual cleanup asks you to confirm the file count and estimated space savings. Cache management
preserves sessions, attachments, settings, workspaces, recovery data and backups. The integrity
check reports incomplete training pairs, drafts, media folders missing session metadata and
unconverted legacy sessions. **Keep the `.cache` directory intact.**

### Moving data between installations

1. Exit the source WebUI. Stop training, environment installation, the bridge and the QQ bot in the
   target installation and wait for active conversations to finish.
2. In Data migration, scan the source directory containing `.cache`. The current layout requires an app version and
   `.cache/version.json` (schema 2). Legacy sources are recognised by the 0.1.0 version or flat cache signatures.
   You can also select a separate backup directory under the target's `.ai_res/temp/`.
3. Select categories and set the transfer method and conflict rules in bulk or individually.
   Copy and skip conflicts are the defaults.
4. Preview the source, workspace paths, conflicts and deletions. Type the requested confirmation
   word, review the result and refresh after restart. Automatic cleanup skips the migration restart.

| Choice | Effect |
|---|---|
| Copy | Keep source data in place |
| Move | Clean up transferred source files after writing the target and update relevant registrations |
| Skip / overwrite | Keep the target or replace it with the source. Sessions are grouped by ID and training pairs by fingerprint |
| Keep failed or skipped files | Default for moves. Files that did not transfer stay at the source |
| Delete failed or skipped files | Available only for moves. Typing “删除” explicitly authorises removal even after a copy failure or skipped conflict. The only copy may be lost. Locked or changed files are retained and reported |

Migration places legacy flat `properties/` files under `properties/train/`. Files already in Train and Fine-tune retain their subdirectories and may share a filename. Recheck external model and data paths on the destination machine.

Models, corpora, properties, chat, Agent, QQ, caches and settings are independently selectable.
Sessions carry history, context, queue, attachments, media and recovery files. Non-default Agent
workspaces transfer registration and sessions only, keeping the original path and name. The default
maps to the target's active default directory, `.runtime/<platform>/default_workspace` on new
installations. QQ reads its registered root from each installation,
using `.cache/qq_workspaces.json` for legacy projects.
Shared QQ roots are left untouched. Default and QQ workspace files have separate transfer options.
QQ file transfer requires a `.dlqq-qqbot` marker at the source and at any non-empty destination.

Cache options cover training pairs, historical logs and detection results. Training fingerprints
are preserved, so a new corpus path can trigger tokenisation. Settings cover API, CLI, Ollama, MCP, QQ,
RAG and retention policy. Temporary files, drafts, backups and restart state stay out of migration.
The separate `.dlqq` option is off by default. It preserves the relative locations of `.dlqq/`,
legacy `.runtime/.dlqq/` and the active platform's `.runtime/<platform>/.dlqq/` under the
selected root, skipping `.lock` and `.lck` files. Close related programs and
check both paths first, as these directories may contain private settings and runtime data.
Overwrites are backed up under the target’s `.cache/backups/migration/`, except models, corpora and
caches. Completed groups can remain after an interruption. Back up important source files before
moving them. Target backups cannot restore deleted source files.

## Directory layout
```
script\                 source build scripts (launcher, runtime, release)
  compile_start\        build the Windows launcher or generate the Linux script and copy icons
  make_runtime\         rebuild Python, pin dependencies, generate notices and test workflows offline
  make_release\         release checks, runtime trimming, packaging scripts and installer template
.env\                   read-only upstream environment samples (bin\python, bin\java, bin\mingw64, zip)
.runtime\               local runtime and build output (not in git)
  win\                  Windows runtime
    start.exe           development tray launcher, runs code\webui.py with python\python.exe
    logo.ico logo.png   tray and site icons
    python\             project Python, WebUI and MCP Bluetooth dependencies, WebUI Python license manifest
    LICENSE  THIRD-PARTY-NOTICES.txt  licenses\   MCP server and dependency license materials
    java\ libs\ dlqq_mcp_server.jar   built-in MCP server runtime
    mingw64\            Windows launcher toolchain
    default_workspace\  default Agent workspace
    qqbot\              default QQ workspace root
  linux\                Linux runtime, launcher and icons, plus built-in MCP in the full package
    start.sh            tray launcher, runs the WebUI with project Python
    logo.ico logo.png   site and tray icons
  mac\                  reserved for the macOS runtime
licenses\               bundled third-party license texts and licenses of non-distributed reference implementations
.release\               release output (bin / zip / exe / deb / .iss_files, not in git)
code\                   Python backend organized by feature
  webui.py              WebUI entry point used by the launcher
  config\version.json   Project name and version
  web\                  HTTP server, routes, shared state, processes, logs and credits
  core\                 Project paths, settings, cache layout, device detection and dependency setup
  local_model\          Character GPT-2, dialogue template and weight signatures
  training\             Training from scratch, corpus index, checkpoints and training tab (train.py)
  finetuning\           Local HF / Ollama model sources, fine-tuning and its tab (finetune.py)
  chat\                 Chat tab, context, character inference and persistent worker (chat_worker.py)
  agent\                Agent turns, history injection, model routing and tool execution
  qq\                   QQ bot protocol, message handling and workspaces
  llm\                  LangChain models and messages, LangGraph turns, compaction and checkpoints
  providers\            OpenAI-compatible API, Ollama and CLI clients, CLI logs
  tools\                Built-in tools, MCP client, permissions and tool search
  rag\                  RAGFlow connection, retrieval workflow and prompt templates
  bridge\               OpenAI-compatible bridge (http_server.py) and upstream forwarding
  storage\              Sessions, attachments, DSH imports, cache management and data migration
web\                    frontend served by webui.py
  index.html            markup for sixteen tabs, initial theme and asset loading order
  assert\               project frontend assets
    js\
      app\              startup, tabs, global state, theme, control bindings and SSE events
      shared\           session lists, composer, attachments, Markdown, message actions and usage
      chat\             model switching, rendering and sending messages in Chat
      agent\            Agent turns, timeline, queue, steering, tool selection and results
      qq\               QQ bot settings, workspaces, sessions, history, models and logs
      providers\        API and CLI model settings, model picker, reasoning levels and CLI logs
      tools\            MCP configuration, workspace permissions and RAGFlow retrieval
      training\         training from scratch, fine-tuning and shared log replay
      storage\          cache management and cross-project migration
      system\           environment, configuration, bridge, weight signatures and credits
    css\
      base\             layout, controls, dialogs, status messages and theme
      conversation\     Chat, Agent, QQ, composer, Markdown and narrow-screen layouts
      pages\            training, fine-tuning, models, bridge, system, cache, migration and RAG styles
  libs\                 bundled third-party libraries: xterm.js / marked / DOMPurify / KaTeX
properties\train\       four training configs
properties\finetune\    fine-tuning presets including local_lora.properties
res\                    corpora (not in git)
model\                  training output (model\<name>\ standard HF directory + checkpoint-<step>\ + .sha256)
                        character models contain config.json / model.safetensors / chars.json / meta.json
  finetune\             complete models or LoRA adapters exported separately
.cache\                 training cache/logs/config backups/MCP and API configs/workspace registry/sessions/composer attachments/DSH import media/Agent runtime checkpoints (directory tracked, contents ignored)
.ai_res\                AI scratch area (not in git, never used for training)
THIRD-PARTY-NOTICES.txt  WebUI notices, design and protocol references, separate MCP license information
licenses\               WebUI dependency licenses and source information
```

- The application locates the project root using `code\webui.py`. Preserve the directory layout when moving the project.
- Model id = directory name: `model\chat_demo\` → `chat_demo`.
- The resume directory `model\<name>\checkpoint-<step>\` contains `config.json`, `model.safetensors`, `chars.json`,
  `meta.json`, `optimizer.pt`, `scheduler.pt`, `rng_state.pth` and `trainer_state.json`. Name collisions add a suffix.

## FAQ

**Q: Double-clicking shows no window and no tray icon.**

On Linux, check for a port dialog and make sure the panel supports AppIndicator. In GNOME,
check that the AppIndicator extension is enabled in Extensions. If the launcher cannot connect
to the tray at startup, it displays an error and exits before starting the backend.

`start.exe` runs in the notification area without a console window. Check for the always-on-top
port dialog first, then check the notification area. While waiting for a port, the launcher has
yet to start the backend or write a new log. If the backend fails, the error dialog gives the
path to `.cache\logs\launcher\launcher-<file-id>.log`.

**Q: "Missing dependency" at startup.**

Open the WebUI **Environment** tab, press **Check environment**, then **Install / update training
dependencies**. Dependencies go into the bundled project Python; do not install into a different
Python on PATH.

**Q: Training reports missing dependencies after rebuilding `.runtime\win\python`.**

The default rebuild installs only the bundled requirements. Reinstall training packages on the
Environment tab. Pass `-PreserveInstalled` next time if the Python versions match.

**Q: Running from an IDE's Run button fails with "cannot read keyboard input".**

That mode has no interactive terminal, so `input()` gets EOF and the number prompt cannot
work. Two options:

1. **Double-click** `.runtime\win\start.exe` (a tray icon, no console window);
2. If you run `code\webui.py` directly and the port is busy, there is no terminal to enter a new
   port. Use `.runtime\win\start.exe` or free the port first.

**Q: Will retraining with a different corpus collide with the model name?**

Yes. Saving a new best model replaces inference files under that name. Choose a new `model` name before training to keep the existing results.

**Q: I want to train but not with `chat_demo`.**

Create a corpus folder under `res\`. In **Train**, choose the folder, change the model name and use **Save as**. The new configuration will contain entries like these.

```properties
# properties\train\my_corpus.properties
data_path=res/my_corpus
model=mymodel
```

**`data_path` accepts directories only**. Training scans recursively for `.txt`, `.jsonl`, `.ndjson` and `.json`. Automatic mode infers the format from the extension and header and detects Q&A fields. It treats single-field records such as `{"text": ...}` as plain text.

**Q. How can I change one parameter and keep the original configuration?**

In **Train**, update `model` and the parameter you want to change, then use **Save as**. This keeps the original configuration and its model.

**Q: The model still parrots after a long training run.**

Check for Q&A windows and answer targets in the log. If `train` keeps falling while `val` rises, test new questions with the best validation model to check for overfitting.
If the mismatch gap stays near zero, look for misaligned pairs and repeated answers. For loops during sampling, try a small increase in `chat_repeat_penalty`.

**Q: Can I train on CPU?**

Yes. CPU runs use fp32 and can be slow. Start with `chat_demo` to check the workflow.

**Q: How do I know a weight file was not altered or corrupted?**

Double-click `Verify on the Signature tab`: it walks every standard model directory under `model\`,
recomputes the weight file's SHA-256 and compares it with the adjacent `<weight-file>.sha256`; every
file must print PASS. Run it after training, or before uploading weights to the model hub.
Re-generate signatures with `Compute on the Signature tab` (mandatory once the weights change).

---

## Serving the model to DSH
On the **Server** tab, first confirm in the **Environment** tab that the project Python passes the
check. The server no longer checks a Python per config and has no “all configs / multiple Python”
conflict. With "check on server start" ticked, a missing check is done automatically before launch.
Set the port (default 49128) and press Start. The page shows `http://127.0.0.1:49128/v1`, which you put
into the DSH provider settings. Every request then appears in the session list below (fed by the
`@@EV@@` lines the service prints to stdout), so you debug from the page instead of the console.
Press Stop to shut it down — exiting the tray icon also stops it.

The service is OpenAI-compatible: `/v1/models`, `/v1/chat/completions` (with `stream`) and
`/v1/embeddings` (API embedding models). Local models generate and send token by token when
`stream=true`; API models proxy the upstream SSE and embeddings. The service page distinguishes
chat / embedding from API / CLI detection results, and embedding requests write the **Vectors** log with
model, count, dimensions, latency and the complete first vector in a collapsible detail; full
high-dimensional vectors are not placed in chat bubbles. Models come from the `properties\train\`
configs whose `model=` points at an existing standard model directory (no more directory
scanning), and chat parameters are read from the same config. Models load only on first use.
Detected Codex CLI models also appear on the Service tab; the bridge adds
`cli:<provider>/<model>` to `/v1/models` and answers through Codex CLI. CLI returns final text
only and does not support tool calls; with `stream=true` the answer is sent once after completion.

### Ollama as an API config

Ollama is merged into the OpenAI-compatible API and no longer uses separate `ollama/` model ids:

```text
name             Ollama
Base URL         http://127.0.0.1:11434/v1
Key env var      (leave empty)
```

At startup the WebUI requests `http://127.0.0.1:11434/v1/models`, then uses Ollama's `/api/show`
to enrich type, tool and thinking metadata. Models appear as:

```text
Ollama/qwen3.5:4b (API)
Ollama/bge-m3:latest (API · embedding)
```

Embedding models only appear on the Service page, never in Chat / Agent.

### MCP / Agent (optional)

The **MCP** tab includes two independent dlqq-mcp presets for JSON tool results.

| Name | Transport | Default | Connection |
|---|---|---|---|
| `dlqq-mcp` | STDIO | Enabled except in the Debian package without built-in MCP | WebUI runs `dlqq_mcp_server.jar -json` with bundled Java and stops the child when disabled |
| `dlqq-mcp-http` | HTTP | Disabled | Connects to the external service at `http://127.0.0.1:49129/mcp` and disconnects only the client when disabled |

The switch next to the server selector takes effect immediately for a saved configuration and
leaves other form edits unsaved. New entries start disabled. Disabled servers receive no probes,
reconnects, Chat, Agent, QQ or permission requests. Agent retains session tool choices. When
both presets are enabled, workspace permission queries prefer STDIO. The STDIO placeholder
`${runtime}` resolves to the active platform directory at startup, for example `.runtime/win`.
The built-in preset selects `java/bin/java.exe` or `java/bin/java` for that platform and
preserves custom commands and the enabled state.

The full Debian package keeps the main JAR, `libs/`, Java and licenses in `/opt/dlw/.runtime/linux/`.
The STDIO child and the HTTP command from **Copy launch command** set `DLQQ_MCP_DATA_ROOT` to the
absolute path of `.runtime/linux` under the user directory. Servers supporting the variable store
`.dlqq/` and the default `default_workspace/` there. Explicit workspace settings take precedence.
The `--without-mcp` build disables the bundled STDIO preset and hides the bundled server command.
External servers remain available.

To use HTTP, select `dlqq-mcp-http`. For an existing server, enter its URL, save and enable it.
To run the bundled server separately at the default address, select **Copy launch command**
and run it in a terminal. This Windows example uses PowerShell from the WebUI root.

```powershell
.\.runtime\win\java\bin\java.exe "-Dfile.encoding=UTF-8" -jar .\.runtime\win\dlqq_mcp_server.jar --transport http --host 127.0.0.1 --port 49129 --path /mcp -json
```

The server's `-json` startup flag controls JSON output. Clients cannot change a running server's
output mode. Multiple WebUI instances can share an HTTP server. WebUI never starts, restarts
or stops it. Follow each third-party server's own instructions.

Chat, Agent and QQ sessions share the same result viewer. WebUI recognizes dlqq JSON using
the server handshake and the MCP `structuredContent` field. No format switch is needed.
All 145 current tools have Chinese titles. Expand a call to see numbered file lines, directory
trees, search matches, edits, build steps, logs, device lists, permissions or error details.
You can also view and copy the original JSON. Plain dlqq text, text in older sessions and
third-party output stay literal, even when the text looks like JSON.

The model receives compact JSON with the original field names, status codes, types and structure.
Labels and layout are for display only. Chat continues to offer only web search and fetch.
For a JSON web result over 12,000 characters the model receives a shorter JSON object marked with
`data.truncated`. The full result remains available in the viewer. Agent and QQ retain their
own permissions and tool selection.

Definitions live in `.cache\config\mcp\servers.json`. Use **Connect and list tools** to test an
enabled server. Unsaved settings preview the tool list without replacing the active catalog.
Startup detection checks enabled servers and writes `.cache\detection\mcp.json`. **Detect enabled**
runs it again. WebUI monitors STDIO child processes and calls `tools/list` every two seconds
on idle HTTP connections to check availability and refresh the catalog. If an HTTP server is
offline at startup or disconnects later, WebUI repeats the handshake at the same URL. Failed
attempts back off from 500 ms to 30 seconds. Success resets the delay. This works after every
disconnect. Select **Reconnect** to try immediately.
A successful reconnect or a `notifications/tools/list_changed` event refreshes
the MCP tab and Agent tool list. New tools are selected by default and removed tools are dropped.
During an Agent turn, WebUI injects catalog changes before the next model step and updates the `tools`
declaration for that step. It never automatically replays a non-idempotent call already dispatched.

### Connect RAGFlow (optional)

The **RAG** tab connects to a local or remote RAGFlow HTTP API:

- enter the service address and port (default `9380`), plus the **environment variable name** for
  the API key generated in RAGFlow under the avatar → **User settings → API**; the default name
  is `RAGFLOW_API_KEY`;
- the API key is read only from the WebUI process environment, never written into the page or
  config file. For example set `$env:RAGFLOW_API_KEY = "ragflow-..."` and restart WebUI; a
  persistent `setx` value also requires a restart;
- press **Test connection / load knowledge bases** to list the datasets accessible to the
  account; Ctrl/Cmd-click selects multiple datasets; retrieval requests default to a 30-second
  timeout and automatically widen to 60 seconds with one retry when RAGFlow is cold or candidates
  are slow;
- enter a test question to call `/api/v1/retrieval` and inspect the matched chunks; this is only a
  connection check and does not write to chat history;
- in the retrieval panel you can also pick an API or CLI model and press **LLM retrieval**: the model
  rewrites the question into a retrieval query, then RAGFlow is called with that query and the
  matched chunks are returned. The model only rewrites the query; it does not generate an answer
  and does not write to chat history. This model choice is saved and the Agent's built-in
  `ragflow_llm_search` tool uses the same model; CLI models run through the local Codex adapter;
- LLM retrieval searches with both the original question and the rewritten query, filters by a
  minimum similarity, and then asks the model to review the chunk topics, putting the reviewed
  chunks first. The review does not discard the original recall; when the review selects no chunks,
  it falls back to the original recall by default (returning empty only in strict mode, which can be
  enabled in Workflow). If the best score is too low or nothing is relevant, it reports that no
  sufficiently relevant chunks were found. The default minimum similarity is 0.3 and can be
  changed in Workflow;
- only the address, port, environment variable name, timeout, page size, default datasets and
  retrieval model are stored in `.cache\config\rag\ragflow.json`; the API key itself is not stored.

The **RAG** tab connects to a local or remote RAGFlow HTTP API and has three inner tabs:

- **Config**: address, port, API key environment variable name, timeout, page size,
  knowledge bases and retrieval tests;
- **Workflow**: simple questions use direct retrieval; complex/ambiguous questions are rewritten.
  The question is then split into multiple short queries (for example “五险一金” becomes social
  insurance, housing fund, medical insurance, etc.), each searched separately and merged/deduped.
  Retrieval is graded by similarity, retried with a lower threshold and wider candidate set up to a
  configurable attempt limit, then falls back to raw retrieval with a low-confidence marker. LLM
  review runs only after evidence passes. Minimum similarity, maximum subqueries, maximum attempts
  and thinking level are configurable;
- **Logs**: shows the detailed flow of each LLM retrieval from the Config tab or Agent
  (classification, query decomposition, rewrite, per-query hit counts, similarity filtering,
  retries, fallback, review result, duration and errors).

Connection and retrieval steps:

- enter the service address and port (default `9380`), plus the **environment variable name** for
  the API key generated in RAGFlow under the avatar → **User settings → API**; the default name
  is `RAGFLOW_API_KEY`;
- the API key is read only from the WebUI process environment, never written into the page or
  config file. For example set `$env:RAGFLOW_API_KEY = "ragflow-..."` and restart WebUI; a
  persistent `setx` value also requires a restart;
- press **Test connection / load knowledge bases** to list the datasets accessible to the
  account; Ctrl/Cmd-click selects multiple datasets; retrieval requests default to a 30-second
  timeout and automatically widen to 60 seconds with one retry when RAGFlow is cold or candidates
  are slow;
- enter a test question to call `/api/v1/retrieval` and inspect the matched chunks; this is only a
  connection check and does not write to chat history;
- in the retrieval panel you can also pick an API or CLI model and press **LLM retrieval**: the workflow
  runs classification, direct or rewritten retrieval, evidence grading, retries and optional LLM
  review; the model only rewrites/reviews and does not generate an answer or write to chat history.
  This model choice is saved and the Agent's built-in `ragflow_llm_search` tool uses the same model;
  CLI models run through the local Codex adapter;
- LLM retrieval searches with both the original question and the rewritten query, filters by a
  minimum similarity, and then asks the model to review the chunk topics, putting the reviewed
  chunks first. The review does not discard the original recall; when the review selects no chunks,
  it falls back to the original recall by default (returning empty only in strict mode, which can be
  enabled in Workflow). If the best score is too low or nothing is relevant, it reports that no
  sufficiently relevant chunks were found. The default minimum similarity is 0.3 and can be
  changed in Workflow;
- only the address, port, environment variable name, timeout, page size, default datasets,
  retrieval model and workflow are stored in `.cache\config\rag\ragflow.json`; the API key itself is not
  stored.

The RAGFlow server address, API key permissions and datasets must be prepared on the RAGFlow side.
At WebUI startup the boot overlay shows per-step progress (Python, RAGFlow, MCP, API models, CLI environment and models, and restoring the last tab and page history);
the **Skip detection** button enters the UI immediately without waiting for the remaining checks.
after RAGFlow is checked, the Environment page shows the dataset names and the RAG tab's dataset
list is populated as well. Press **Test connection / load knowledge bases** on the RAG tab to
re-check manually; the Environment page's **Detect environment** button does not probe RAGFlow
again. If datasets can be listed but retrieval reports `Network is unreachable` / `Errno 101`,
RAGFlow itself cannot reach its embedding/rerank model or the external network; check the RAGFlow
model-provider settings, whether the model has been downloaded, and Docker-container connectivity
to that model, not this WebUI connection.

### Connect a QQ bot (optional)

The **QQ** tab connects the local Agent to an official QQ bot. It uses three panes — **Config / Chat / Logs**: Config holds start/stop, default model, root and credential variables; Chat holds the workspace tree, current session and messages; Logs shows runtime logs.

1. create a bot on the QQ Open Platform and set its AppID/AppSecret environment variables before
   starting WebUI, for example `QQ_BOT_APP_ID` / `QQ_BOT_APP_SECRET`; the page stores only the
   variable names, never the secret;
2. Press **Start QQ** on the QQ tab. On new installations the read-only root path defaults to
   `.runtime/<platform>/qqbot`. Click **浏览工作区目录** to open the directory picker and choose a destination while the bot is idle.
   **Do not migrate files** only switches the path. After choosing **Migrate files**, select
   **Overwrite conflicting files** or **Skip conflicting files**, then **Keep old workspace** or **Do not keep old workspace**.
   When discarding the old workspace, choose **Keep failed files** or **Delete failed files** for skipped or failed copies.
   Defaults are to switch the path only, keep the old workspace and keep failed files.
   If you discard the old workspace, the program removes the old root after a successful copy and leaves any undeletable files in place.
   Select **Force migration** for a destination that is not already a QQ root. It receives the `.dlqq-qqbot` marker. Cancel to keep the current root.
3. QQ private messages and group messages enter the local Agent, which uses the same built-in
   tools and enabled MCP tools as the Agent tab. The bot sends replies through the QQ API according to
   `/show`. Use `/reply at` to require a mention in groups.
4. The first group or private message creates a fixed workspace at `<root>/<group ID or user ID>`. The tree shows the group name or private contact nickname when available. Use the pencil to set a display name while keeping the ID directory. Group members share the group’s current session. Each private chat has its own sessions. Select a session for a read-only Agent view with message bubbles, Markdown answers and recorded tool steps, or click **设为当前会话** to use it for the next reply. The **Workspaces and sessions** sidebar on the QQ tab can be collapsed/expanded and resized by dragging, just like the Agent tab, and the collapsed state is remembered.

The tree displays `<path>（QQ group name or private nickname）`. Starting the bot or opening the QQ tab while it runs queues profile lookups for saved group and user IDs. Incoming messages update names immediately or queue a lookup when the event omits the name. Changes are pushed to the page. A local alias changes only the heading. Failed lookups retain the last name and appear in the QQ log. Group profiles require platform allowlisting and user profiles require a friend relationship.

Ask the bot in a group or private chat to “send me `report.pdf` from this workspace.” The built-in `qq_send_file` tool replies to that message with the attachment. You can also ask the bot to generate a file with an MCP tool and send the result. The tool accepts a path inside the current chat's workspace and supports nonempty files up to 100 MiB. Files of 5 MiB or more use chunked upload. After QQ confirms the send, the tool step shows the filename and QQ message ID.

Every QQ turn also registers the `qq_send_reply` tool for sending a text message to the current chat. Under `/show simple` the automatic final answer is suppressed and only messages emitted by this tool are sent.

The QQ tab shows reasoning summaries, progress messages, tool calls and answers as they arrive. Click the turn header to expand reasoning and tool steps. Each call keeps one card from preparation through completion. Repeated calls to the same tool have separate cards. Refreshing the page or returning to a session restores its current progress.

Agent and QQ request public reasoning summaries from Codex CLI. The reasoning level controls effort. The model decides what summary to return. If a completed turn has no summary, QQ displays “Codex 未返回思考摘要” (Codex returned no reasoning summary). If every call reports a reasoning token count, the turn header also shows the total. A turn can use reasoning tokens without returning a summary.

The status dock shows context usage, cache hit rates and input/output token counts for the turn and session. Missing turn statistics are blank or shown as a dash. Context injections and compaction use the same step cards as Agent. Scroll to the top or click **Load older messages** to load earlier turns. Use the right-side rail for quick jumps. QQ receives the final reply and attachments by default. Enabling all replies also sends progress messages. `/show think` controls which reasoning and tool messages reach QQ. The WebUI timeline displays them independently. Text sent to QQ uses Markdown with a plain-text fallback on API errors.

**Choose which replies reach QQ.** With `/show reply all`, the bot sends each complete Codex CLI progress message or answer as soon as it arrives. Replies before a tool call go out even when tool details are hidden. The bot groups streaming API fragments into a single message per segment. Use `/show reply final` for automatic final answers only or `/show simple` for text sent explicitly through `qq_send_reply`.

**Steer a running turn.** Each session’s `/reply` rules still apply. With `/reply at` in a group, ordinary messages accumulate until someone mentions the bot or everyone. With `/reply all 3`, the third message triggers the whole batch, and a mention can trigger it earlier. `off` ignores ordinary messages and `read` only records them. Receiving all group messages requires the corresponding QQ Open Platform permission.

Open **未注入历史会话** in the lower right of **QQ → 会话** to see messages that have yet to enter the selected session’s model context. The count shows individual messages. Entries include arrival time, sender, text, quotes and image count. If a turn stops before accepting a batch, the list still shows each message separately. Opening the list leaves messages in place and never triggers a reply.

- Messages below the `/reply` threshold appear as ordinary user bubbles. They neither start a turn nor steer a running one. The waiting history follows the count and byte limits set by `/history`.
- Once the condition is met, an idle session starts a new turn. During generation, eligible messages wait in the list until Agent accepts them at a step boundary. They then leave the list and appear on the right of the timeline as delivered steering messages.
- When a turn ends or stops, unclaimed messages appear as ordinary bubbles until the next trigger. Messages arriving after the turn closes follow the rules for a new turn. Switching sessions also switches the list.

Commands starting with `/` run while the model is busy. Send `/stop` or `/停止` without a mention to stop the selected session’s turn. The bot will not resend earlier progress. Unclaimed messages are saved for the next model trigger.

The **new-session default model** control at the top of the QQ tab is a dropdown button. Long model names scroll horizontally. The model menu is paginated and searchable. **Allowed models** next to the session selector limits which models that session may switch to. Buttons in model and command lists fill the chat input with the command; press send to apply. The session list under each workspace can be collapsed independently.

The QQ bot supports these session commands:

- `/model [number|name]`: paginated model list and switch; `/model list <page>`.
- `/model thinking [level]`: inspect or set reasoning level.
- Send `/permission`, `/perm` or `/权限` to see workspace permissions. Send `/permission resource` or `/permission operation` for levels and shortcut buttons. During a running turn, a permission change applies to subsequent tool calls. Completed actions stay in effect.
- `/permission resource readonly` changes just resource access. Choose `chat`, `readonly`, `workspace`, `approval`, `highrisk` or `full`.
- `/permission operation approval` changes just operation access. It accepts the same levels except `workspace`. Use `/permission readonly approval` to set both levels in resource, operation order.
- `/reply off|read|at|all [count]`:
  - `off`: ignore ordinary messages (commands still work);
  - `read`: receive and store history only, never call the model;
  - `at`: only a bot mention or @all sends stored history plus the current message to the model;
  - `all [count]`: send immediately when the threshold is reached; @ messages bypass the threshold and send immediately.
- `/history <max count> <max content bytes>`: per-session history limits. Truncate by count first, then reduce count if content is too long, keeping at least one message.
- `/show simple|reply <all/final>|tools <error/noerror>|think|all`: controls what is sent to QQ. `simple` only sends messages explicitly emitted by the `qq_send_reply` tool; `reply` selects final or all answers; `tools` adds tool progress and optionally failed tool results; `think` adds reasoning and tool progress; `all` also adds context-injection messages. Session-interrupting errors are always sent.
- `/session [number|new]`: list or switch sessions.
- `/stop`: stop the current reply.
- `/help`: list all commands.

Group `@all` triggers the same path as a bot mention. Tool and model lists are paginated so large catalogs are never dumped into one message.

Images sent to the bot are downloaded from the message attachments and passed to the Agent as `image_url` content blocks. They are saved with the user message in the QQ session history and remain visible after a refresh. Up to 4 images are read per message, each up to 12 MiB. The current session model must support image input: enable image input for API models under **API → model settings**, Ollama vision models are detected automatically, and Codex CLI images are passed through `codex exec --image`.

If generation fails, the connection drops or the turn stops, the session keeps the content received so far and marks the turn as interrupted or stopped. After a forced WebUI shutdown, reopening the session shows the last saved progress.

QQ discovers tools from globally enabled MCP servers before each conversation turn. The QQ status shows separate built-in and MCP tool counts. Session tool steps show calls and results, and the QQ log records server connection failures.

Use **＋** on a workspace row to create and activate a session there; the new session uses the model and reasoning level chosen from the **New session default model** button at the top of the QQ tab. The first session of a new workspace also uses that setting. Existing sessions keep their own model. The model selector beside the session title saves your selection for the viewed session. It takes effect on that session’s next message. Switching back restores its saved model.

The QQ session header stays on one line; long model names scroll horizontally. Its model button opens the same menu as Agent with the model’s supported reasoning levels. Default uses the provider setting. Reasoning levels are saved per session; new sessions use the top default model and reasoning level. Switching to a model that lacks the previous level restores Default.

In a QQ group or private chat, send `/model` to list the current model and numbered choices. Send `/model 2` or a full listed name such as `/model Codex/GPT-6.2 Astra（CLI）`. Send `/model thinking` to see the current and available reasoning levels, then use a listed value such as `/model thinking high`. The selection is saved to the current session, appears in the QQ tab and applies to the next message. Send `/stop` (or `/停止`) to stop the current reply without mentioning the bot; no final reply is sent for the stopped turn.

Use the pencil on a session row to rename it. Non-current sessions also have a delete button. Confirm both names to delete the session and its history. An unfinished reply must finish before deletion. Other session numbers stay the same.

Send `/session` in QQ to list the chat’s numbered sessions and current selection. Use `/session new [name]` to create and activate a session, or `/session 2` or `/session use 2` to switch to session number 2. The selection survives restarts. When an existing chat contacts the upgraded bot, its original session ID becomes session 1.

QQ uses the Python `websockets` library for its gateway with QQ-specific heartbeat and reconnection.
It invokes `AgentService` in process to receive progress, tool events and replies directly.
Allow access to `bots.qq.com` and `api.sgroup.qq.com`. Group messages are processed only
when the bot is mentioned by default; mentioning another group member does not trigger a reply.
This can be changed on the QQ tab. The protocol client was
written with reference to Tencent's public `@tencent-connect/qqbot-nodejs` source, but the official
Node.js SDK is neither used at runtime nor distributed; see Credits and
`licenses\QQBOT-NODEJS-MIT.txt` for the MIT license.

The **Agent** tab lists detected Codex CLI and API models whose tool capability is not explicitly unsupported, plus
globally enabled MCP servers. Model and thinking level are combined into one composer button. The tool button
shows `工具 · 146` (the total number of selected tools, including built-in and MCP tools). Opening it
shows a **full-screen tool list**: built-in RAGFlow tools (`ragflow_list_datasets` lists knowledge
bases, `ragflow_search` searches chunks, and `ragflow_llm_search` uses the API/CLI model selected on
the RAG tab to rewrite the question before searching) at the top, then the MCP server switches and
per-server MCP tools below. RAGFlow tools appear when the WebUI process can read
`RAGFLOW_API_KEY` (or the environment variable configured on the RAG tab). Built-in tools start
selected and can be unchecked individually. Insufficient resource permissions temporarily disable
tools while preserving your selections. Startup restores a session or creates a draft, then syncs
permissions and tool counts. The MCP popover lets you:

- use a master switch to disable/restore all MCP at once;
- enable or disable each server **individually** (for example enable A and disable B);
- choose which server's tools to edit via the “tool source” selector;
- search tools by name or description, select all/clear the current filter, and check individual
  tools.

Each server stores its own enabled state and tool selection; the session JSON keeps
`mcp_servers`, `mcp_tools`, and the master switch `mcp_enabled`. Toggling a server or tool saves
immediately only for a session that has already sent a user message; an empty draft whose only
change is MCP/model settings is not persisted and does not appear in the session list. When the
master switch or a specific server is off, that server's `tools` are not
sent to the model. Shared connections and other sessions are unaffected. If two
enabled servers expose the same tool name, the backend keeps the first enabled server to avoid
ambiguous calls. New sessions inherit the preceding session's choices. Without prior settings, they
use all globally enabled servers and select all tools on first load. Old sessions with only `server` / `tools` are
migrated to one enabled server automatically. A new session is not saved as an empty shell; the first actual
user message creates and persists it, and it then survives a reload, workspace switch, or restart.
Refreshing while only MCP settings have changed discards that unsaved draft instead of creating an
empty session.
Model-facing MCP names are always `mcp__<serverName>__<rawName>` (normalized to the DeepSeek
function-name rule with a stable hash when too long); `tools/call` still uses the raw server name.
DeepSeek continues to use Chat Completions. To reduce prompt-cache invalidation when MCP tools
change, the session stores a tool-declaration snapshot: MCP reconnects, tool reordering, or a
temporarily unavailable server reuse the exact same `tools` array while the user's selection and
the tool definitions are unchanged. New tools are appended to the old declaration prefix when
possible; removal or a same-name schema change rebuilds the declarations, and that one cache loss
is unavoidable. The first turn has no historical catalog baseline, so it only stores the snapshot
and does not inject a tool change. While a turn is running, a detected catalog change appends the
added/removed/current-tools context immediately and updates that step's declarations instead of
deferring the update to the next turn.

The Agent sidebar's **Import** button imports a **DSH v4 session ZIP** exported by the current
DeepSeek Harness (validated against its latest format; older or other formats are rejected). The
importer preserves the original user messages/images, AI text, reasoning, tool calls/results, and
context injections:
message and image counts follow the original events one-for-one with no merging or deduplication,
and turns without a final answer are imported as stopped/incomplete. Images are copied to
`.cache/sessions/agent/<wid>/<sid>/media/` and referenced through `/session-media/...`, so they are requested only when
the corresponding history page is rendered. The original workspace is read from the session header
`cwd` and recorded. The WebUI Import button targets the workspace currently selected in the
sidebar and shows the original path in the result; an API call without `workspace_id` matches
`cwd` against registered workspaces and falls back to the default workspace.
The import builds both a display history (raw append events) and a model history (folded DSH
surface append/replace events), so the model context keeps the original effective length; images
are converted to DataURLs only when a request is sent.

### How models and tools run

Chat, Agent and QQ share a LangGraph turn graph. APIs, Ollama, Codex CLI and local character models
use LangChain's `BaseChatModel`. The character model stays loaded in a separate worker. Automatic
titles, context summaries and knowledge retrieval reuse the relevant model adapters.

Each turn prepares context and checks the selected model's budget. The compaction subgraph prunes
large tool results, protects the current input and steering, summarizes complete tool groups in batches
and verifies the budget again. If summaries are unavailable, it trims whole groups. The retrieval
subgraph uses a LangChain retriever and `Document` to keep sources and similarity scores. It routes
questions through rewriting, decomposition, retrieval, evaluation, adjustment and reranking according
to the settings. Both subgraphs return their results to the caller.

Workspace permissions and user selections determine which tools the model sees. `ToolNode` runs
one call at a time. Agent and QQ record intent before execution and checkpoint each result before
the next call. The timeline shows public reasoning summaries, progress, tool arguments, results and
replies in event order. In QQ, `/show reply all` forwards each completed Codex progress message
immediately. The workflows disable external LangSmith tracing.

The bridge uses a LangChain streaming chain for API and Ollama requests. It preserves client tool
definitions, extension fields and upstream response bytes. External clients execute their own tools.
Vector requests use the `Embeddings` interface and preserve the API's original encoding.

Each tool call sends the current Agent workspace's **absolute path** as
`params._meta["dsh/workspace"]`; the session and agent ids are sent as
`dsh/sessionId` and `dsh/agentId`. An MCP server can initialize and isolate the session workspace
from that path on its first request.

Execution is shown as a flat Agent timeline rather than nested bubbles: the turn header shows
status and elapsed time, and the current step status (for example "calling …" or "… done,
continuing…") sits immediately after "Running · N s". A collapsed turn keeps only user messages
(including steering), answers, and fatal errors that end the turn (for example a model request
timeout or max-token truncation). System prompt, tool definitions, tool changes, context injection,
reasoning, tool calls and compaction summaries are all hidden while the turn is
collapsed and remain collapsible when it is expanded. Every answer, reasoning row and tool call
carries a local-system `YYYY-MM-DD HH:mm:ss.SSS` timestamp. Clicking the
header expands the history, and each arguments/result block expands on its own. When the turn is
finished, stopped, or failed, the step status is cleared and no separate "done" text remains in
the composer. Only a session interrupted by a process/OS shutdown shows a **Continue** button;
a normally completed turn does not show it, and no text heuristic auto-resumes it. Context injection, reasoning, tool calls/results, and answer segments are persisted
in the session's UI timeline, so they remain available after a refresh or when reopening the
session; these fields are display-only, are not written into `model_history`, and never change the
context sent to the model. Reasoning / tool call / answer rows
follow in the model's actual output order. As soon as the tool name is known, the row shows
"preparing / calling" and then "done" or "failed". Expand a row to view the arguments and
result, including after reopening a saved session. Chinese labels leave model-facing names and
routing unchanged. See [MCP / Agent (optional)](#mcp--agent-optional) for the result formats.
Only selected tools run. An unselected or unknown tool returns "tool does not exist" without
calling MCP. With a thinking level selected, reasoning and tool calls are
interleaved above the answer in their actual order; a collapsed thinking row shows the last
non-empty line of its content after "Reasoning", and expanding it hides that preview and shows the full
reasoning. The first thinking option, `Default`, sends no thinking parameter; only `off` explicitly
disables thinking. DeepSeek thinks by default, so selecting
"off" explicitly sends `thinking: {"type": "disabled"}`; the remaining levels send
`thinking: enabled` plus the matching `reasoning_effort` instead of merely omitting the parameter.
**Context-injection** rows appear on the first request or when this turn actually appends context:
the full `system` prompt and `tools` definitions are shown on the first request, together with the
`AGENTS.md` / `CLAUDE.md` baseline, runtime-context snapshot, clock snapshot and tool-catalog
additions/removals. Later rows appear only when instructions, workspace facts, the clock or the tool
catalog change; unchanged requests do not repeat them. The system prompt and tool definitions use
content hashes and appear only on the first request or when their content changes. All injection
cards, including system prompt and tool definitions, start collapsed; expanding a card shows the
appended content, tagged “first injection / updated / new snapshot”. Manual and automatic
compaction both render a collapsible “Context compacted” card with the full summary (Markdown),
collapsed by default; when no summary is available it states that trimming completed instead.
Sending a steering message immediately renders a right-aligned steering bubble; the backend marks it
as injected when the step boundary claims it.
External `http(s)` links in model output open in a new tab; relative paths, `file://` URLs or
addresses the WebUI cannot serve only show a “cannot open link” notice instead of navigating the
current page to a 404. The page remembers the active tab and session; opening the Agent tab or
refreshing/reopening the browser restores the latest non-empty Agent conversation first instead of
starting a new empty chat. Refreshing or closing the
browser does not stop a running Agent turn: the backend keeps executing and persists the result, so
reopening the page shows it. Only the Stop button explicitly cancels a running turn.
Embedding and local character models do not appear in Agent. Character models can produce a separate reasoning segment learned from annotations. They have no reasoning level control. The bridge retains its existing handling of client-provided `tools` and does not execute MCP tools itself.

For large files, select only the relevant file tools (for example `dlqq_create_file` /
`dlqq_append_file` / `dlqq_overwrite_file`) and do not ask the model to emit the whole file in one
go. A very large tool list consumes context and makes the model more likely to invent a tool name
or produce a truncated `tool_call`.

### Workspaces, sessions, and the composer

Chat and Agent use a left navigation pane with conversation content on the right:

- **Chat** has only a session list and no workspace concept;
- **Agent** is a "workspace → session" tree: each workspace lists its own sessions, and one
  workspace can contain multiple saved sessions;
- session rows support rename, delete, and **move to another workspace**; new **Chat and Agent**
  sessions immediately use the first 10 characters of the user's first question as a temporary
  title while the conversation's current model generates a title asynchronously in the background.
  The title follows the language of the first question, is not forced to Chinese, and is capped at
  10 characters when generated; a failed generation keeps the temporary title, and a manual rename
  is not overwritten. Existing long titles are not truncated by automatic saves. **QQ session titles
  keep their original behavior** (default “Session N”, `/session new [name]`, and rename) and are
  not auto-generated. The delete confirmation shows the full workspace
  and session names wrapped over
  multiple lines and requires the complete names; after moving, the next MCP tool call automatically
  uses the new workspace path;
- the left sidebar can be collapsed and resized by dragging its right edge; width and collapsed
  state are stored in browser local storage; on narrow windows it collapses by default so the
  message area gets the width, and Markdown tables/code blocks scroll horizontally;
- a new Agent session uses its owning workspace; when none is specified it uses the default
  workspace at `<project root>/.runtime/<platform>/default_workspace` on new installations.

Each turn auto-saves to `.cache/sessions/…/<id>/`, and a session stores its `workspace_id`.
Agent workspaces live in `.cache/workspaces/agent.json`. Hovering a workspace row lets you rename it,
delete it, or create a session directly in it. When adding a workspace you can type an absolute
path or press **Browse…** to open the native directory picker.

Deleting a session opens an irreversible confirmation dialog. It requires the exact workspace
name and session name before the **Permanently delete** button becomes available; the backend
validates the same two names again.

Workspace rows can be renamed or deleted. The default workspace cannot be renamed or deleted;
deleting any other workspace requires typing its exact name and path in a custom dialog, and its
sessions are moved into the default workspace.

Chat and Agent sessions can run concurrently: switching sessions does not abort an in-flight
stream, background turns continue receiving tokens and save their own history, usage and model
state, and running rows show a blinking dot in the session list. A single session allows only one
generation at a time; Stop affects only the current session and leaves other runs untouched.

Opening a session scrolls to the latest message and loads only the most recent 5 **user turns**
(not 20 messages). Older pages load only after the user scrolls upward near the top; opening a
session or programmatic scrolling never auto-fills the rest of the history. If one page is still
shorter than the viewport, a **Load earlier messages** button stays at the top. Older pages can also
load while the session is running: only older rows are prepended, while the live turn and scroll
position stay intact. The right edge has
a DSH-style centered, compact turn rail with fixed spacing, internal scrolling, active-turn
highlighting, and click-to-jump (loading older pages first when needed). User messages record their
full local send time and persist it in the session JSON.

Every Agent MCP tool call uses the **session's owning workspace** absolute path as
`params._meta["dsh/workspace"]`, not the temporary page selection, so switching workspaces cannot
send the wrong cwd. An Agent session also stores the full model message log (including
`tool_calls`, tool results, and the previous assistant answer); the next request starts from that
log and appends the new user message, so prompt cache reuse is not broken by dropping tool
messages. The first request injects the workspace-instruction baseline (`AGENTS.md` /
`CLAUDE.md` from the workspace root, bounded in size) and a runtime-context snapshot (absolute
workspace path, process CWD, time zone). Later requests **compare before appending**, following
DSH: changed instruction files append a user message that supersedes the earlier instructions, changed runtime facts append a
new `<system-reminder>` snapshot that supersedes the earlier one, and unchanged content is not
injected again. After a tool reads or edits a file, nested `AGENTS.md` / `CLAUDE.md` files between
the workspace root and that file are rediscovered and only changes append an update. The clock is
checked per step and appends at most one snapshot every 10 minutes (including tool-continuation
steps). All dynamic context is appended to the end of the history; older snapshots remain in place
and the new snapshot declares that it supersedes them, without deleting or rewriting the existing
prompt prefix (this is essential for prompt-cache hits). Tool schemas are sorted by name for the
initial declaration and new tools are appended to the tail where possible, and
OpenAI-compatible tool rounds append only assistant/tool messages instead of an extra user message
that repeats all tool results; that compatibility hint is kept only for local Ollama/Qwen.
The system prompt describes only the identity of a model running on “Donglou Qiaoque AI Agent”
and generic tool-use constraints; it contains no tool catalog or tool definitions, so adding or
removing tools never changes the system prompt. Session rows support rename, delete, and moving to
another workspace. Restoring a session restores its history, model, MCP server, selected tools,
and thinking level; interrupted model/tool turns are not replayed automatically.

The **＋** menu at the left of the composer groups images, text files, and commands:

- **Images**: only shown as selectable when the model declares `input_modalities` containing
  `image`; up to four images of 6 MB each. You can also paste clipboard images (for example OS
  screenshots) directly into the Chat / Agent input. Paste and file selection share the same
  validation and preview flow. Images are sent as OpenAI-compatible `image_url` content blocks;
  local character-level models reject images. Image thumbnails in chat messages and pending image
  previews in the composer can both be clicked to open a larger preview; close it via the
  backdrop, the top-right button, or Esc. Old images are represented by placeholders or summaries
  during context compaction and are not charged again as base64 text.
- **Text files**: only `.txt` / `.md`, at most 1 MB each. Browsers do not expose the original
  absolute path of an ordinary file, so the server first writes the selected file to
  `.cache\sessions\…\<session id>\attachments\<uuid>.<ext>` and the composer appends that cache file's
  absolute path to the end of the user message as an `[attachment] ...` line. Attachment chips are
  cleared when the message is sent. Draft attachments move into the session on first save. They move
  and are deleted with the session. Later uploads leave older attachments in place.
- **Commands**: Agent can run “Compact context” (same as `/compact`); both Chat and Agent can
  export the current session as Markdown; the model/thinking menu can also be reopened here.

> An attachment path is only a string: an Agent with file tools may be able to read it, but a Chat
> API has no file tools and only sees the path. If `.cache` is outside the Agent workspace, MCP file
> tools may refuse access as well.

### Connect an OpenAI-compatible API (optional)

The **API** tab stores multiple OpenAI-compatible service definitions:

```text
name
Base URL (for example https://api.openai.com/v1)
API Key environment variable name
```

Click **Detect models** to read `/models` for the selected service. This may count toward request
limits and uses no generation tokens. In the API tab and model pickers, `GPT6.3 Astra` matches
`gpt-6.3-astra`. Searches ignore case, spaces, hyphens and underscores. QQ still respects the
session’s allowed models. Dedicated image generation, realtime and transcription models appear
only in the API catalog.

**Official OpenAI API** uses `https://api.openai.com/v1`. WebUI lists only IDs returned for the account.
For known IDs, [OpenAI model specifications](https://developers.openai.com/api/docs/models) supply
missing context and output limits, text and image input, function calling and reasoning levels.
Dated snapshots and Healthcare variants inherit the base profile.
[GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra) has a 1,050,000-token
API window, up to 922,000 input tokens and 128,000 output tokens. Its levels are `low`, `medium`,
`high`, `xhigh` and `max`. **Default** leaves the choice to the service. On models that allow
disabling reasoning, `off` sends `none`. CLI uses its own catalog.

**OpenAI tool search** activates automatically when Agent or QQ has more than 128 usable tools.
Built-ins stay available. The model searches enabled MCP tools with `tool_search` and can call
matches by name on its next step. WebUI uses [client-executed tool search](https://developers.openai.com/api/docs/guides/tools-tool-search)
on supported models and a regular function on other official OpenAI models. All selections are
preserved. Switching providers restores the original tool list.

Click a model row to edit context, maximum output, tools, input and reasoning levels. Overrides
are stored in `.cache/config/api/model_overrides.json`. Reset the row to restore detected defaults.
WebUI uses the Responses API with `max_output_tokens` and `reasoning.effort` for recognized
OpenAI GPT-5 and GPT-6 reasoning models. Official Chat Completions defaults to `max_completion_tokens`.
Other compatible providers default to `max_tokens` and accept `max_completion_tokens` or a custom key.
A custom level called “Deep thinking” mapped to `high` sends `"reasoning_effort": "high"` in Chat Completions.

Definitions live in `.cache\config\api\providers.json`; detection results live in
`.cache\detection\api.json`. **Only the environment variable name is stored, not the Key.** Set the
actual Key in the process environment before starting the WebUI, for example. Local services such
as Ollama may leave the env-var name empty, in which case no `Authorization` header is sent.
External API calls follow the system proxy (Windows Internet settings or `HTTP_PROXY` /
`HTTPS_PROXY`); loopback addresses still connect directly. If `api.openai.com` needs a proxy,
make sure the WebUI process inherits that proxy configuration.

```bat
set OPENAI_API_KEY=sk-...
start.exe
```

Configured services appear in Chat as `DeepSeek/deepseek-flash (API)`; models whose tool capability
is supported or unknown appear in Agent, while explicitly unsupported models do not. The Service
page lists every API model (chat / embedding) and detected CLI models, and the bridge proxies
`/v1/chat/completions` and `/v1/embeddings`; CLI models answer through local Codex, and embedding
requests are written to the Service page's Vectors log.
**Detect models** in the API tab only re-requests the selected API's `/models`; startup still
detects every saved API. The model list shows type, tool support, input types, reasoning levels,
and the context limit. Ollama chat requests use a 600-second timeout while other providers use
300 seconds. Context is read from `/models` fields such as `context_length`, `context_window`,
`max_model_len` and `top_provider.context_length`. If both metadata and a known profile are missing, the UI shows
`unknown (provider default)` while WebUI uses an internal estimate.

**Context compaction in Chat, Agent and QQ**

WebUI checks input size before each Codex CLI or API model request, including the request after a web tool returns its results. Click the context ring to inspect the latest request’s usable window, output budget, compaction threshold and input budget.

- The input budget subtracts output space and a safety margin from the usable window. API models reserve at most half of the window for output and respect manual output budgets below 1024 tokens.
- If the estimate exceeds 80% of the window or the input budget, WebUI first shortens tool results over 8192 characters. Plain text keeps the first 4096 and last 1024 characters. For native dlqq JSON, WebUI shortens individual fields or lists, retains valid JSON and status codes, and sets `data.truncated`. The viewer keeps the original result. If needed, it summarizes older messages in batches, targeting about 16% of the window after output reservation for recent history.
- Estimates include system instructions, tool definitions, images, the Codex prompt wrapper and items replayed during OpenAI Responses tool turns. Initial estimates use about one token per Chinese character and 1200 per image. Reported input usage calibrates later estimates for the same model. Cached tokens count toward total input once.
- Compaction keeps the current question, delivered steering and the tool results awaiting processing. If a summary is unavailable, trimming preserves complete tool call and result groups. If required content still exceeds the budget, WebUI asks you to shorten the input or select fewer tools. After a provider overflow, WebUI retries the model step once only if it has produced no visible output and compaction reduced the request. The retry never repeats executed tools.
- The timeline keeps the full conversation. Chat stores the compacted prefix separately and reuses it only when the model and the original history prefix match. Agent and QQ save the result in model history. Idle Agent sessions also support `/compact` for API and CLI models.

System, context and compaction instructions use Chinese. Chat, Agent and QQ share the summary prompt and follow the main language of the conversation. The summary uses Chinese section
headings by default (primary request and intent, key technical concepts, files and code, errors and
fixes, pending jobs, current work, next step, and critical context); for non-Chinese conversations
the headings may be translated while keeping the structure and order. File paths, commands, errors,
and identifiers remain verbatim. Expand the compaction card to read the Markdown summary. The card shows how many items were processed and the estimated size before and after compaction. Tool-result pruning and history trimming have distinct titles. Pruning alone keeps the existing context snapshots.
While Agent is running, Enter queues a message and Ctrl+Enter steers it into the current turn at
the nearest step boundary; once the composer has content, **Queue** and **Steer** buttons appear
next to the stop button (the primary button still stops generation). Queued messages are sent
automatically after the turn completes and are listed above the composer with edit/remove/steer
actions. **Edit** opens the entire message in a multiline editor that preserves line breaks,
indentation and spaces. Select, paste, drop, replace or remove images (up to four, 6 MB each).
Image-only messages are supported. Automatic dispatch pauses while editing. Save or press
Ctrl+Enter to apply changes. Cancel or press Esc to keep the original message.
Steering bubbles stay on the right before and after injection. You can steer again while the
same turn continues. Stopping returns unclaimed messages to the queue. A failed steering
request leaves the draft or queue item in place and shows an error.
Turns interrupted by Stop, a stream error, or context overflow persist completed user messages and
tool calls/results into `model_history`; missing tool results receive DSH-style
`TOOL_NOT_STARTED` / `TOOL_OUTCOME_UNKNOWN` results, so the next turn keeps the interrupted
segment. UI turns with tool/thinking steps but no final answer are also saved and reappear after
reopening the session. Refreshing or closing the browser tab does not stop a background Agent turn;
only Stop cancels it, and reopening the page restores the background-running state and refreshes the
final result.
Agent and QQ atomically save changes to the model history, step and tool cursor in
`.cache/runtime/agent/<session>.json`. Saving the session clears the checkpoint. Recovery preserves
context and distinguishes calls that never started from calls whose outcome is unknown. No tool
runs automatically during recovery. Session and
workspace JSON files are also written atomically through a temp file plus `os.replace`. After a
process/OS shutdown, reopening the session shows an “interrupted” notice and a **Continue** button;
context saved at step boundaries is retained, and accepted-but-unclaimed steering is restored from
a sidecar before new messages are processed. Switching the Agent model appends a DSH-style
`[模型已切换：...]` notice after the current user message and shows it as a model-switch context
card; changing only the thinking level does not. The old model's context occupancy, current-turn
cache, and current-turn token values are not reused: current-turn stats are cleared and the context
window is re-estimated for the new model. Session token totals are kept, but cache hit rate shows
“—” when it spans models. Manual compaction shows a “compacting” card first and updates the same
card with the summary/pruning result; manual compaction is available only while idle, while
automatic compaction still runs at step boundaries. Summary compaction re-injects the workspace,
current time, and every `AGENTS.md` / `CLAUDE.md` under the working directory; tool-result-only
pruning does not.
Agent's composer accepts `/compact`, and the same manual compaction is available from
**＋ → Compact context**. Note that Agent's "max_tokens output limit" error is the per-response
output cap, not the context window. There is no “New chat” button in the composer anymore; sessions
are created from the left sidebar or from the **＋** on the collapsed side rail. A fullscreen button
in the composer toolbar reuses the same textarea, exits with Esc, and closes
automatically when switching sessions/tabs, creating a session, or sending. Text drafts are stored
per session, so switching restores each session's text, caret, and scroll position; image/file
upload counters are per session too, so async completions never leak into another session. Below the composer
is a status bar: a ring and percentage for estimated context occupancy (character-based
approximation; images use a fixed visual-token estimate), the cache hit rates for the current turn
and the session side by side, and current-turn /
session input-output tokens. All three items stay visible and show "—" when unavailable, so a
config refresh or model switch cannot remove them; click any item for details and the output cap is
no longer always shown.
Chat and Agent answers are parsed as Markdown while streaming with about 100ms throttling; math is
shown as literal `$...$` during generation and fully rendered by KaTeX when the turn finishes.
After an API model finishes a turn, the UI shows both the current turn and the accumulated session
token usage: input (cached-hit / uncached), output, and cache hit rate. The rate is
`cache read / (uncached input + cache read + cache write)` and normalizes DeepSeek's
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`, OpenAI's
`prompt_tokens_details.cached_tokens`, and similar fields. Agent tool steps are aggregated by token
weight; missing cache fields show “—” rather than 0%. Session totals are persisted in the session
JSON and survive reopening the session. Opening an existing session restores the last saved context
ring, cache hit rate, and turn/session token display directly instead of estimating different values
from the current history; old sessions without a saved context snapshot fall back to the last real
`prompt_tokens`. Ollama's OpenAI-compatible responses do not expose cache-hit fields, so cache hit
shows “—” rather than a fabricated 0%; local character-level models have no token/cache metrics.

---

This project is released under the **MIT** license. See [LICENSE](LICENSE).

