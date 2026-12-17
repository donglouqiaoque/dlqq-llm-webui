/*
 * dlqq-llm - WebUI tray launcher
 *
 * This is the only user-facing entry point of the release package. It starts
 * the bundled Python interpreter with the WebUI entry script and keeps a tray
 * icon alive. There is no console window.
 *
 * Tray menu:
 *   Open WebUI    signal this executable's WebUI to reopen its own URL
 *   Open log      open .cache\logs\launcher\launcher-<file-id>.log
 *   Open folder   open the installation directory
 *   Exit          stop the WebUI and all of its children
 *
 * Layout it accepts:
 *   release root:   <root>\start.exe
 *                   <root>\code\webui.py
 *                   <root>\.runtime\python\python.exe
 *   development:    <project>\.runtime\start.exe
 *                   <project>\code\webui.py
 *                   <project>\.runtime\python\python.exe
 *
 * The Python child inherits the bound listener and the reopen event. The
 * launcher keeps both handles through a backend restart (exit code 75).
 *
 * RULE: keep this file ASCII-only. Non-ASCII menu text uses \u escapes.
 */

#define WIN32_LEAN_AND_MEAN
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0602
#endif

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "resource.h"

#define BUF_CHARS      32768
#define DEFAULT_PORT   49134
#define WM_TRAY_CALLBACK (WM_APP + 1)
#define IDM_OPEN  1001
#define IDM_LOG   1002
#define IDM_DIR   1003
#define IDM_EXIT  1004
#define TIMER_POLL 1
#define EXIT_LAYOUT 1
#define RESTART_EXIT_CODE 75

#define APP_DISPLAY_NAME L"\u9E2B\u697C\u6865\u9E4AAI\u5927\u6A21\u578BWebUI"

/* Older launchers use FindWindow on DlqqLlmTrayWindow. Do not match it. */
static const wchar_t CLASS_NAME[] = L"DlqqLlmFileTrayWindow";

static HINSTANCE g_inst;
static HWND      g_hwnd;
static HANDLE    g_reopen;
static SOCKET    g_listener = INVALID_SOCKET;
static unsigned  g_port;
static wchar_t   g_self[MAX_PATH * 2];
static wchar_t   g_file_id[sizeof(FILE_ID_INFO) * 2 + 1];
static HANDLE    g_child;
static DWORD     g_child_pid;
static HICON     g_icon;
static BOOL      g_exiting;
static UINT      g_taskbar_created;
static wchar_t   g_root[MAX_PATH * 2];
static wchar_t   g_python[MAX_PATH * 2];
static wchar_t   g_script[MAX_PATH * 2];
static wchar_t   g_log[MAX_PATH * 2];

static int is_file(const wchar_t *path)
{
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES &&
           (attr & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

static void path_join(wchar_t *out, size_t out_chars,
                      const wchar_t *dir, const wchar_t *rel)
{
    _snwprintf(out, out_chars - 1, L"%ls\\%ls", dir, rel);
    out[out_chars - 1] = L'\0';
}

static void show_error(const wchar_t *text)
{
    MessageBoxW(NULL, text, L"dlqq-llm - cannot start",
                MB_OK | MB_ICONERROR);
}

/* Use file identity, not the path, project root, release number or contents.
 * Different copies have different IDs. A shortcut or hard link to one copy
 * still reaches its original process. */
static int identify_exe(void)
{
    FILE_ID_INFO info = {0};
    static const wchar_t digits[] = L"0123456789abcdef";
    const BYTE *bytes = (const BYTE *)&info;
    DWORD n = GetModuleFileNameW(NULL, g_self, ARRAYSIZE(g_self));
    if (!n || n >= ARRAYSIZE(g_self)) return 0;
    HANDLE file = CreateFileW(g_self, FILE_READ_ATTRIBUTES,
                              FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                              NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return 0;
    if (!GetFileInformationByHandleEx(file, FileIdInfo, &info, sizeof(info))) {
        BY_HANDLE_FILE_INFORMATION basic;
        if (!GetFileInformationByHandle(file, &basic)) {
            CloseHandle(file);
            return 0;
        }
        ULARGE_INTEGER index;
        index.LowPart = basic.nFileIndexLow;
        index.HighPart = basic.nFileIndexHigh;
        ZeroMemory(&info, sizeof(info));
        info.VolumeSerialNumber = basic.dwVolumeSerialNumber;
        memcpy(info.FileId.Identifier, &index, sizeof(index));
    }
    CloseHandle(file);
    if (!memcmp(info.FileId.Identifier, (BYTE[16]){0}, 16)) return 0;
    for (size_t i = 0; i < sizeof(info); ++i) {
        g_file_id[2*i] = digits[bytes[i] >> 4];
        g_file_id[2*i + 1] = digits[bytes[i] & 15];
    }
    return 1;
}

static void open_webui(void)
{
    if (!SetEvent(g_reopen)) show_error(L"Cannot notify the running WebUI.");
}

static void append_arg(wchar_t *cmd, size_t cmd_chars, const wchar_t *arg)
{
    size_t used = wcslen(cmd);
    if (used + 4 >= cmd_chars) {
        return;
    }
    cmd[used++] = L' ';
    cmd[used++] = L'"';
    cmd[used] = L'\0';
    for (const wchar_t *p = arg; *p != L'\0'; ++p) {
        if (used + 2 >= cmd_chars) {
            break;
        }
        if (*p == L'"') {
            cmd[used++] = L'\\';
        }
        cmd[used++] = *p;
    }
    if (used + 2 < cmd_chars) {
        cmd[used++] = L'"';
    }
    cmd[used] = L'\0';
}

static int resolve_layout(void)
{
    wchar_t script[MAX_PATH * 2];
    wchar_t log_name[128];
    wchar_t *slash;
    wcscpy(g_root, g_self);
    slash = wcsrchr(g_root, L'\\');
    if (slash == NULL) {
        show_error(L"Cannot resolve the launcher directory.");
        return 0;
    }
    *slash = L'\0';

    /* Source development build: <project>\.runtime\start.exe. */
    path_join(script, MAX_PATH * 2, g_root, L"code\\webui.py");
    if (!is_file(script)) {
        wchar_t parent[MAX_PATH * 2];
        wchar_t parent_script[MAX_PATH * 2];
        wcsncpy(parent, g_root, MAX_PATH * 2 - 1);
        parent[MAX_PATH * 2 - 1] = L'\0';
        slash = wcsrchr(parent, L'\\');
        if (slash != NULL) {
            *slash = L'\0';
            path_join(parent_script, MAX_PATH * 2, parent,
                      L"code\\webui.py");
            if (is_file(parent_script)) {
                wcsncpy(g_root, parent, MAX_PATH * 2 - 1);
                g_root[MAX_PATH * 2 - 1] = L'\0';
            }
        }
    }

    path_join(g_script, MAX_PATH * 2, g_root, L"code\\webui.py");
    path_join(g_python, MAX_PATH * 2, g_root,
              L".runtime\\python\\python.exe");
    swprintf(log_name, ARRAYSIZE(log_name),
             L".cache\\logs\\launcher\\launcher-%ls.log", g_file_id);
    if (wcslen(g_root) + 1 + wcslen(log_name) >= ARRAYSIZE(g_log)) {
        show_error(L"The launcher log path is too long.");
        return 0;
    }
    path_join(g_log, ARRAYSIZE(g_log), g_root, log_name);

    if (!is_file(g_script)) {
        show_error(L"WebUI entry script not found: code\\webui.py");
        return 0;
    }
    if (!is_file(g_python)) {
        show_error(L"Bundled Python runtime not found: "
                   L".runtime\\python\\python.exe");
        return 0;
    }
    return 1;
}

static unsigned parse_port(const wchar_t *s)
{
    unsigned n = 0;
    for (; *s; ++s) {
        if (*s < L'0' || *s > L'9') return 0;
        n = n * 10 + (unsigned)(*s - L'0');
        if (n > 65535) return 0;
    }
    return n;
}

/* Bind once. Neither another launcher nor a third party can take the port
 * between the check and the Python child's first request. */
static int reserve_port(unsigned port)
{
    struct sockaddr_in addr = {0};
    BOOL exclusive = TRUE;
    SOCKET sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == INVALID_SOCKET) return WSAGetLastError();
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons((u_short)port);
    if (setsockopt(sock, SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
                   (const char *)&exclusive, sizeof(exclusive)) == SOCKET_ERROR ||
        bind(sock, (const struct sockaddr *)&addr, sizeof(addr)) == SOCKET_ERROR ||
        listen(sock, SOMAXCONN) == SOCKET_ERROR) {
        int error = WSAGetLastError();
        closesocket(sock);
        return error;
    }
    g_listener = sock;
    g_port = port;
    return 0;
}

static void show_port_conflict(HWND dialog, unsigned port)
{
    wchar_t message[128];
    swprintf(message, ARRAYSIZE(message),
             L"\u7aef\u53e3 %u \u5df2\u88ab\u5360\u7528\u6216\u4e0d\u53ef\u7528\uff0c\u8bf7\u8f93\u5165\u5176\u4ed6\u7aef\u53e3\u53f7\u3002", port);
    SetDlgItemTextW(dialog, IDC_PORT_ERROR, message);
}

static INT_PTR CALLBACK port_dialog(HWND dialog, UINT msg, WPARAM wp, LPARAM lp)
{
    HWND input = GetDlgItem(dialog, IDC_PORT_INPUT);
    if (msg == WM_INITDIALOG) {
        SetWindowTextW(dialog, L"WebUI \u7aef\u53e3\u88ab\u5360\u7528");
        SetDlgItemTextW(dialog, IDC_EXE_PATH, g_self);
        SetDlgItemTextW(dialog, IDC_PORT_LABEL, L"\u65b0\u7aef\u53e3\u53f7");
        SetDlgItemTextW(dialog, IDOK, L"\u542f\u52a8");
        SetDlgItemTextW(dialog, IDCANCEL, L"\u53d6\u6d88");
        show_port_conflict(dialog, (unsigned)lp);
        SetWindowPos(dialog, HWND_TOPMOST, 0, 0, 0, 0,
                     SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
        SetForegroundWindow(dialog);
        SetFocus(input);
        return FALSE;
    }
    if (msg == WM_CLOSE || (msg == WM_COMMAND && LOWORD(wp) == IDCANCEL)) {
        EndDialog(dialog, 0);
        return TRUE;
    }
    if (msg == WM_COMMAND && LOWORD(wp) == IDOK) {
        wchar_t value[16] = {0};
        GetWindowTextW(input, value, ARRAYSIZE(value));
        if (!value[0]) {
            EndDialog(dialog, 0);
            return TRUE;
        }
        unsigned port = parse_port(value);
        if (!port || GetWindowTextLengthW(input) >= (int)ARRAYSIZE(value)) {
            SetDlgItemTextW(dialog, IDC_PORT_ERROR, L"\u8bf7\u8f93\u5165 1 \u5230 65535 \u4e4b\u95f4\u7684\u6574\u6570\u7aef\u53e3\u53f7\u3002");
        } else {
            int error = reserve_port(port);
            if (!error) {
                EndDialog(dialog, 1);
                return TRUE;
            }
            if (error != WSAEADDRINUSE && error != WSAEACCES) {
                EndDialog(dialog, -1);
                return TRUE;
            }
            show_port_conflict(dialog, port);
        }
        SendMessageW(input, EM_SETSEL, 0, -1);
        SetFocus(input);
        return TRUE;
    }
    return FALSE;
}

/* Return 1 with an exclusive listener, 0 on cancellation, -1 on error. */
static int choose_port(void)
{
    int argc;
    unsigned port = DEFAULT_PORT;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return -1;
    for (int i = 1; i < argc; ++i) {
        const wchar_t *value;
        if (wcscmp(argv[i], L"--port") == 0) {
            value = ++i < argc ? argv[i] : L"";
        } else if (wcsncmp(argv[i], L"--port=", 7) == 0) {
            value = argv[i] + 7;
        } else {
            continue;
        }
        port = wcscmp(value, L"0") == 0 ? DEFAULT_PORT : parse_port(value);
    }
    LocalFree(argv);
    if (!port) return -1;
    int error = reserve_port(port);
    if (!error) return 1;
    if (error != WSAEADDRINUSE && error != WSAEACCES) return -1;
    return (int)DialogBoxParamW(g_inst, MAKEINTRESOURCEW(IDD_PORT), NULL,
                                port_dialog, (LPARAM)port);
}

static void open_log(void)
{
    HINSTANCE result;

    if (!is_file(g_log)) {
        show_error(L"The launcher log does not exist yet.");
        return;
    }
    result = ShellExecuteW(NULL, L"open", g_log, NULL, NULL, SW_SHOWNORMAL);
    if ((INT_PTR)result <= 32) {
        show_error(L"Cannot open the launcher log.");
    }
}

static void open_folder(void)
{
    HINSTANCE result;

    result = ShellExecuteW(NULL, L"open", g_root, NULL, NULL, SW_SHOWNORMAL);
    if ((INT_PTR)result <= 32) {
        show_error(L"Cannot open the installation folder.");
    }
}

static BOOL export_handle(const wchar_t *name, HANDLE handle)
{
    wchar_t value[32];
    swprintf(value, ARRAYSIZE(value), L"%p", handle);
    return SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT) &&
           SetEnvironmentVariableW(name, value);
}

static int start_child(void)
{
    SECURITY_ATTRIBUTES sa;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    HANDLE nul;
    HANDLE log;
    static wchar_t cmd[BUF_CHARS];
    wchar_t *slash;
    int argc = 0;
    LPWSTR *argv;
    BOOL created;

    ZeroMemory(&sa, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    slash = wcsrchr(g_log, L'\\');
    if (slash != NULL) {
        *slash = L'\0';
        int result = SHCreateDirectoryExW(NULL, g_log, NULL);
        if (result != ERROR_SUCCESS && result != ERROR_ALREADY_EXISTS &&
                result != ERROR_FILE_EXISTS) {
            *slash = L'\\';
            show_error(L"Cannot create the .cache directory.");
            return 0;
        }
        *slash = L'\\';
    }

    nul = CreateFileW(L"NUL", GENERIC_READ,
                      FILE_SHARE_READ | FILE_SHARE_WRITE,
                      &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    log = CreateFileW(g_log, GENERIC_WRITE,
                      FILE_SHARE_READ | FILE_SHARE_WRITE,
                      &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (nul == INVALID_HANDLE_VALUE || log == INVALID_HANDLE_VALUE) {
        if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
        if (log != INVALID_HANDLE_VALUE) CloseHandle(log);
        show_error(L"Cannot create the launcher log.");
        return 0;
    }

    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"PYTHONPATH", L"");
    SetEnvironmentVariableW(L"DLQQ_LAUNCHER", L"tray");
    SetEnvironmentVariableW(L"DLQQ_LAUNCHER_RESTART", L"1");

    _snwprintf(cmd, BUF_CHARS - 1, L"\"%ls\" -s -P \"%ls\"",
               g_python, g_script);
    cmd[BUF_CHARS - 1] = L'\0';
    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv != NULL) {
        for (int i = 1; i < argc; ++i) {
            append_arg(cmd, BUF_CHARS, argv[i]);
        }
        LocalFree(argv);
    }

    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul;
    si.hStdOutput = log;
    si.hStdError = log;

    SetCurrentDirectoryW(g_root);
    created = export_handle(L"DLQQ_LAUNCHER_SOCKET", (HANDLE)g_listener) &&
              export_handle(L"DLQQ_LAUNCHER_REOPEN", g_reopen) &&
              SetEnvironmentVariableW(L"DLQQ_LAUNCHER_ID", g_file_id) &&
              CreateProcessW(NULL, cmd, NULL, NULL, TRUE,
                             CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                             NULL, g_root, &si, &pi);
    DWORD create_error = GetLastError();
    SetHandleInformation((HANDLE)g_listener, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(g_reopen, HANDLE_FLAG_INHERIT, 0);
    SetEnvironmentVariableW(L"DLQQ_LAUNCHER_SOCKET", NULL);
    SetEnvironmentVariableW(L"DLQQ_LAUNCHER_REOPEN", NULL);
    SetEnvironmentVariableW(L"DLQQ_LAUNCHER_ID", NULL);
    CloseHandle(nul);
    CloseHandle(log);
    if (!created) {
        wchar_t detail[512];
        _snwprintf(detail, 511,
                   L"Failed to start the bundled Python runtime "
                   L"(error %lu).\n\nLog:\n%ls",
                   create_error, g_log);
        detail[511] = L'\0';
        show_error(detail);
        return 0;
    }
    g_child = pi.hProcess;
    g_child_pid = pi.dwProcessId;
    CloseHandle(pi.hThread);
    return 1;
}

static void stop_child(void)
{
    if (g_child == NULL) {
        return;
    }
    if (WaitForSingleObject(g_child, 0) == WAIT_TIMEOUT) {
        GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, g_child_pid);
        if (WaitForSingleObject(g_child, 3000) == WAIT_TIMEOUT) {
            TerminateProcess(g_child, 1);
            WaitForSingleObject(g_child, 2000);
        }
    }
    CloseHandle(g_child);
    g_child = NULL;
}

static int tray_add(void)
{
    NOTIFYICONDATAW nid;

    ZeroMemory(&nid, sizeof(nid));
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = 1;
    nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    nid.uCallbackMessage = WM_TRAY_CALLBACK;
    nid.hIcon = g_icon;
    _snwprintf(nid.szTip, ARRAYSIZE(nid.szTip) - 1, L"%ls :%u\n%ls",
               APP_DISPLAY_NAME, g_port, g_self);
    nid.szTip[ARRAYSIZE(nid.szTip) - 1] = L'\0';
    return Shell_NotifyIconW(NIM_ADD, &nid) ? 1 : 0;
}

static void tray_remove(void)
{
    NOTIFYICONDATAW nid;

    ZeroMemory(&nid, sizeof(nid));
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = 1;
    Shell_NotifyIconW(NIM_DELETE, &nid);
}

static void show_menu(void)
{
    HMENU menu;
    POINT point;

    menu = CreatePopupMenu();
    if (menu == NULL) {
        return;
    }
    AppendMenuW(menu, MF_STRING, IDM_OPEN,
                L"\u6253\u5f00 WebUI");
    AppendMenuW(menu, MF_STRING, IDM_LOG,
                L"\u6253\u5f00\u65e5\u5fd7");
    AppendMenuW(menu, MF_STRING, IDM_DIR,
                L"\u6253\u5f00\u76ee\u5f55");
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING, IDM_EXIT,
                L"\u9000\u51fa");

    GetCursorPos(&point);
    SetForegroundWindow(g_hwnd);
    TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN |
                   TPM_LEFTALIGN, point.x, point.y, 0, g_hwnd, NULL);
    PostMessageW(g_hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);
}

static void request_exit(void)
{
    if (g_exiting) {
        return;
    }
    g_exiting = TRUE;
    KillTimer(g_hwnd, TIMER_POLL);
    tray_remove();
    stop_child();
    if (g_hwnd != NULL) {
        DestroyWindow(g_hwnd);
    }
}

static void poll_status(void)
{
    DWORD code = 0;

    if (g_exiting || g_child == NULL) {
        return;
    }
    if (!GetExitCodeProcess(g_child, &code) || code == STILL_ACTIVE) {
        return;
    }
    if (code == RESTART_EXIT_CODE) {
        CloseHandle(g_child);
        g_child = NULL;
        if (start_child()) {
            return;
        }
    }
    g_exiting = TRUE;
    KillTimer(g_hwnd, TIMER_POLL);
    tray_remove();
    {
        wchar_t message[2048];
        _snwprintf(message, 2047,
                   L"The WebUI process exited (code %lu).\n\n"
                   L"See the launcher log for details:\n%ls",
                   code, g_log);
        message[2047] = L'\0';
        MessageBoxW(NULL, message, APP_DISPLAY_NAME,
                    MB_OK | MB_ICONERROR);
    }
    PostQuitMessage(0);
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg,
                                WPARAM wparam, LPARAM lparam)
{
    switch (msg) {
    case WM_COMMAND:
        switch (LOWORD(wparam)) {
        case IDM_OPEN:
            open_webui();
            return 0;
        case IDM_LOG:
            open_log();
            return 0;
        case IDM_DIR:
            open_folder();
            return 0;
        case IDM_EXIT:
            request_exit();
            return 0;
        default:
            return 0;
        }
    case WM_TIMER:
        if (wparam == TIMER_POLL) {
            poll_status();
        }
        return 0;
    case WM_TRAY_CALLBACK:
        switch ((UINT)lparam) {
        case WM_LBUTTONUP:
        case WM_LBUTTONDBLCLK:
            open_webui();
            return 0;
        case WM_RBUTTONUP:
        case WM_CONTEXTMENU:
            show_menu();
            return 0;
        default:
            return 0;
        }
    case WM_CLOSE:
        request_exit();
        return 0;
    case WM_QUERYENDSESSION:
        return TRUE;
    case WM_ENDSESSION:
        if (wparam) {
            request_exit();
        }
        return 0;
    case WM_DESTROY:
        tray_remove();
        PostQuitMessage(0);
        return 0;
    default:
        if (msg == g_taskbar_created) {
            tray_add();
        }
        return DefWindowProcW(hwnd, msg, wparam, lparam);
    }
}

static int run_tray(HINSTANCE hinst)
{
    WNDCLASSEXW wc;
    MSG msg;
    int selected = choose_port();
    if (selected == 0) return 0;
    if (selected != 1 || g_listener == INVALID_SOCKET) {
        show_error(L"Cannot reserve a local WebUI port.");
        return EXIT_LAYOUT;
    }

    g_taskbar_created = RegisterWindowMessageW(L"TaskbarCreated");

    ZeroMemory(&wc, sizeof(wc));
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hinst;
    wc.lpszClassName = CLASS_NAME;
    wc.hIcon = LoadIconW(hinst, MAKEINTRESOURCEW(1));
    if (wc.hIcon == NULL) {
        wc.hIcon = LoadIconW(NULL, MAKEINTRESOURCEW(32512));
    }
    if (!RegisterClassExW(&wc)) {
        show_error(L"Cannot register the tray window class.");
        return EXIT_LAYOUT;
    }

    g_hwnd = CreateWindowExW(0, CLASS_NAME, APP_DISPLAY_NAME,
                             WS_OVERLAPPEDWINDOW, 0, 0, 0, 0,
                             NULL, NULL, hinst, NULL);
    if (g_hwnd == NULL) {
        show_error(L"Cannot create the tray window.");
        return EXIT_LAYOUT;
    }

    /*
     * The tray icon must come from the 256x256 frame, not from the
     * pre-rendered 16x16 frame. The ICO's small frames are soft; the shell
     * (and the MCP server's Java tray icon) scales the high-resolution image
     * down at display time, which stays much sharper.
     */
    g_icon = (HICON)LoadImageW(hinst, MAKEINTRESOURCEW(1), IMAGE_ICON,
                               256, 256, LR_DEFAULTCOLOR);
    if (g_icon == NULL) {
        g_icon = (HICON)LoadImageW(hinst, MAKEINTRESOURCEW(1), IMAGE_ICON,
                                   GetSystemMetrics(SM_CXSMICON),
                                   GetSystemMetrics(SM_CYSMICON),
                                   LR_DEFAULTCOLOR);
    }
    if (g_icon == NULL) {
        g_icon = LoadIconW(NULL, MAKEINTRESOURCEW(32512));
    }

    if (!start_child()) {
        DestroyWindow(g_hwnd);
        return EXIT_LAYOUT;
    }
    if (!tray_add()) {
        show_error(L"Cannot add the tray icon.");
        request_exit();
        return EXIT_LAYOUT;
    }
    SetTimer(g_hwnd, TIMER_POLL, 500, NULL);

    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    stop_child();
    tray_remove();
    return 0;
}

int WINAPI WinMain(HINSTANCE hinst, HINSTANCE hprev,
                   LPSTR cmdline, int show)
{
    WSADATA winsock;
    wchar_t event_name[128];
    int result = EXIT_LAYOUT;
    (void)hprev;
    (void)cmdline;
    (void)show;
    g_inst = hinst;
    if (!identify_exe()) {
        show_error(L"Cannot identify the launcher executable.");
        return EXIT_LAYOUT;
    }

    /* Creation is atomic. The same named event acts as the instance lock
     * and queues a reopen even before the first child has finished startup. */
    swprintf(event_name, ARRAYSIZE(event_name), L"Local\\dlqq-webui-%ls", g_file_id);
    SetLastError(ERROR_SUCCESS);
    g_reopen = CreateEventW(NULL, FALSE, FALSE, event_name);
    if (!g_reopen) {
        show_error(L"Cannot create the launcher instance event.");
        return EXIT_LAYOUT;
    }
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        open_webui();
        result = 0;
    } else if (resolve_layout()) {
        if (WSAStartup(MAKEWORD(2, 2), &winsock) != 0) {
            show_error(L"Cannot initialize Windows sockets.");
        } else {
            result = run_tray(hinst);
            if (g_listener != INVALID_SOCKET) closesocket(g_listener);
            WSACleanup();
        }
    }
    CloseHandle(g_reopen);
    return result;
}
