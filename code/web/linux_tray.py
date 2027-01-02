"""Linux 桌面接口。通过系统 GTK 和 Ayatana 使用面板的图标尺寸、字体和菜单。"""
import ctypes as c
import time


_P, _S, _I, _U = c.c_void_p, c.c_char_p, c.c_int, c.c_uint
_Activate = c.CFUNCTYPE(None, _P, _P)
_Connection = c.CFUNCTYPE(None, _P, _I, _P)
_Tick = c.CFUNCTYPE(_I, _P)


def _function(lib, name, result, *args):
    function = getattr(lib, name)
    function.argtypes = args
    function.restype = result
    return function


class Desktop:
    """只有启动器加载图形库，WebUI 和工作进程均不初始化 GTK。"""

    def __init__(self):
        glib = c.CDLL("libglib-2.0.so.0")
        objects = c.CDLL("libgobject-2.0.so.0")
        gio = c.CDLL("libgio-2.0.so.0")
        gtk = c.CDLL("libgtk-3.so.0")
        indicator = c.CDLL("libayatana-appindicator3.so.1")
        self._init = _function(gtk, "gtk_init_check", _I, _P, _P)
        self._set_name = _function(glib, "g_set_application_name", None, _S)
        self._connect = _function(objects, "g_signal_connect_data", c.c_ulong, _P, _S, _P, _P, _P, _I)
        self._unref = _function(objects, "g_object_unref", None, _P)
        self._timer = _function(glib, "g_timeout_add", _U, _U, _Tick, _P)
        self._remove = _function(glib, "g_source_remove", _I, _U)
        self._application = _function(gio, "g_application_new", _P, _S, _I)
        self._hold = _function(gio, "g_application_hold", None, _P)
        self._run = _function(gio, "g_application_run", _I, _P, _I, _P)
        self._quit = _function(gio, "g_application_quit", None, _P)
        self._open = _function(gio, "g_app_info_launch_default_for_uri", _I, _S, _P, _P)
        self._menu = _function(gtk, "gtk_menu_new", _P)
        self._item = _function(gtk, "gtk_menu_item_new_with_label", _P, _S)
        self._separator = _function(gtk, "gtk_separator_menu_item_new", _P)
        self._append = _function(gtk, "gtk_menu_shell_append", None, _P, _P)
        self._sensitive = _function(gtk, "gtk_widget_set_sensitive", None, _P, _I)
        self._show = _function(gtk, "gtk_widget_show_all", None, _P)
        self._destroy = _function(gtk, "gtk_widget_destroy", None, _P)
        self._dialog = _function(gtk, "gtk_message_dialog_new", _P, _P, _I, _I, _I, _S)
        self._default_icon = _function(gtk, "gtk_window_set_default_icon_from_file", _I, _S, _P)
        self._title = _function(gtk, "gtk_window_set_title", None, _P, _S)
        self._above = _function(gtk, "gtk_window_set_keep_above", None, _P, _I)
        self._present = _function(gtk, "gtk_window_present", None, _P)
        self._content = _function(gtk, "gtk_dialog_get_content_area", _P, _P)
        self._button = _function(gtk, "gtk_dialog_add_button", _P, _P, _S, _I)
        self._default = _function(gtk, "gtk_dialog_set_default_response", None, _P, _I)
        self._dialog_run = _function(gtk, "gtk_dialog_run", _I, _P)
        self._entry = _function(gtk, "gtk_entry_new", _P)
        self._enter = _function(gtk, "gtk_entry_set_activates_default", None, _P, _I)
        self._text = _function(gtk, "gtk_entry_get_text", _S, _P)
        self._add = _function(gtk, "gtk_container_add", None, _P, _P)
        self._new_icon = _function(indicator, "app_indicator_new_with_path", _P, _S, _S, _I, _S)
        self._icon_title = _function(indicator, "app_indicator_set_title", None, _P, _S)
        self._icon_menu = _function(indicator, "app_indicator_set_menu", None, _P, _P)
        self._secondary = _function(indicator, "app_indicator_set_secondary_activate_target", None, _P, _P)
        self._status = _function(indicator, "app_indicator_set_status", None, _P, _I)
        self._callbacks = []
        self.app = self.icon = self.dialog = self.timer = None
        self.connected = self.started = self.stopping = False
        self.failure = None

    def _signal(self, obj, name, callback, prototype=_Activate):
        def dispatch(*args):
            try:
                callback(*args[1:-1])
            except Exception as exc:
                self.stop(exc)

        handler = prototype(dispatch)
        self._callbacks.append(handler)
        if not self._connect(obj, name, handler, None, None, 0):
            raise RuntimeError(f"无法连接桌面信号 {name.decode()}")

    def message(self, text, *, port=False):
        # GTK 的自然尺寸随主题、文字比例和当前屏幕变化。仅冲突或出错时出现窗口。
        dialog = self._dialog(None, 1, 2 if port else 3, 0, b"%s", text.encode())
        self.dialog = dialog
        try:
            self._title(dialog, "鸫楼桥鹊 AI 大模型 WebUI".encode())
            self._above(dialog, True)
            if port:
                entry = self._entry()
                self._enter(entry, True)
                self._add(self._content(dialog), entry)
                self._button(dialog, "取消".encode(), -6)
            self._button(dialog, ("启动" if port else "关闭").encode(), -5)
            self._default(dialog, -5)
            self._show(dialog)
            if self._dialog_run(dialog) == -5 and port:
                return self._text(entry).decode().strip()
            return ""
        finally:
            self._destroy(dialog)
            self.dialog = None

    def open_file(self, path):
        if not self._open(path.as_uri().encode(), None, None):
            self.message(f"请检查默认应用，无法打开文件或目录。\n{path}")

    def stop(self, error=None):
        if self.stopping:
            return
        self.stopping = True
        self.failure = error
        self._quit(self.app)

    def _show_tray(self, session):
        menu = self._menu()
        title = f"DLQQ WebUI · 127.0.0.1:{session.port}"
        info = self._item(title.encode())
        self._sensitive(info, False)
        self._append(menu, info)

        def add(label, action):
            item = self._item(label.encode())
            self._signal(item, b"activate", action)
            self._append(menu, item)
            return item

        reopen = add("打开 WebUI", session.reopen)
        add("打开日志", lambda: self.open_file(session.log_path))
        add("打开目录", lambda: self.open_file(session.root))
        self._append(menu, self._separator())
        add("退出", self.stop)
        self._show(menu)
        # 向宿主提供原始图标和搜索路径，避免把显示器的缩放系数再乘一次。
        self.icon = self._new_icon(f"dlw_{session.identity}".encode(), self.icon_path.stem.encode(), 0,
                                   str(self.icon_path.parent).encode())
        self._signal(self.icon, b"connection-changed", self._connection, _Connection)
        self._icon_title(self.icon, title.encode())
        self._icon_menu(self.icon, menu)
        self._secondary(self.icon, reopen)
        self._status(self.icon, 1)

    def _connection(self, connected):
        self.connected = bool(connected)

    def run(self, session):
        if not self._init(None, None):
            raise RuntimeError("无法连接图形桌面，请在桌面会话中启动。")
        self._set_name(b"DLQQ WebUI")
        self.icon_path = (session.runtime / "logo.png").resolve()
        self._default_icon(str(self.icon_path).encode(), None)
        name = f"com.donglouqiaoque.dlw.instance{session.identity}"
        self.app = self._application(name.encode(), 0)

        def tick(_):
            try:
                if session.child is not None or self.connected:
                    if not session.poll():
                        self.stop()
                elif time.monotonic() >= self.deadline:
                    self.stop(RuntimeError("无法连接系统托盘。请启用 AppIndicator 托盘支持后重试。"))
            except Exception as exc:
                self.stop(exc)
            return True

        def activate():
            if self.dialog:
                self._present(self.dialog)
            elif self.started:
                session.reopen()
            else:
                self.started = True
                self._hold(self.app)
                if not session.prepare(self.message):
                    self.stop()
                    return
                self._show_tray(session)
                self.deadline = time.monotonic() + 10
                handler = _Tick(tick)
                self._callbacks.append(handler)
                self.timer = self._timer(150, handler, None)

        self._signal(self.app, b"activate", activate)
        try:
            status = self._run(self.app, 0, None)
        finally:
            if self.timer:
                self._remove(self.timer)
            if self.icon:
                self._status(self.icon, 0)
                self._unref(self.icon)
            self._unref(self.app)
        if self.failure:
            raise self.failure
        return status
