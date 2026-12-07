"""
Windows Tweaks GUI — kubsonxtm
Requirements: pip install PyQt6
"""

import sys
import os
import ctypes
import subprocess
import threading
import tempfile
import urllib.request
import urllib.error
import ssl
import winreg
from pathlib import Path

from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QTimer,
    QPropertyAnimation, QEasingCurve, QPoint
)
from PyQt6.QtGui import QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QScrollArea, QFrame,
    QTabWidget, QCheckBox, QStackedWidget, QSizePolicy,
    QGraphicsOpacityEffect,
)

# ── Paths ──────────────────────────────────────────────────────────
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)

GITHUB_RAW = "https://raw.githubusercontent.com/kubsonxtm/Windows-Tweaks/main"
TEMP_DIR = Path(tempfile.gettempdir()) / "WinTweaksGUI"
TEMP_DIR.mkdir(exist_ok=True)
PRG = "5 Programs to tweak or increase privacy"

# ── Themes ───────────────────────────────────────────────────────────────────
THEMES = {
    "Purple": {
        "bg": "#0f0f1a", "panel": "#14142b", "card": "#1a1a2e", "card2": "#252540",
        "hover": "#2e2e52", "accent": "#7c86ff", "accent2": "#6370ff",
        "text": "#e8ecff", "subtext": "#9099b8", "repo": "#3a3a5a",
        "logbg": "#0a0a15", "sep": "#22224a", "accent_text": "#ffffff",
    },
    "AMOLED": {
        "bg": "#000000", "panel": "#0d0d0d", "card": "#161616", "card2": "#1f1f1f",
        "hover": "#2a2a2a", "accent": "#e0e0e0", "accent2": "#bbbbbb",
        "text": "#f5f5f5", "subtext": "#888888", "repo": "#444444",
        "logbg": "#000000", "sep": "#222222", "accent_text": "#000000",
    },
    "Pink": {
        "bg": "#0e080d", "panel": "#180d16", "card": "#201120", "card2": "#2d1a2c",
        "hover": "#3d2040", "accent": "#e879b8", "accent2": "#c95fa0",
        "text": "#f8e0f4", "subtext": "#b080a8", "repo": "#4a2a46",
        "logbg": "#0a0509", "sep": "#2a1229", "accent_text": "#ffffff",
    },
    "Green": {
        "bg": "#070f0b", "panel": "#0c1a14", "card": "#101f18", "card2": "#172a20",
        "hover": "#1e3828", "accent": "#3ddc84", "accent2": "#2ec06d",
        "text": "#d4f5e2", "subtext": "#6aaa80", "repo": "#1e4030",
        "logbg": "#040a06", "sep": "#122018", "accent_text": "#000000",
    },
}

REG_KEY = r"Software\WinTweaksGUI"
REG_VALUE = "Theme"

def reg_load_theme():
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY)
        val, _ = winreg.QueryValueEx(k, REG_VALUE)
        winreg.CloseKey(k)
        return val if val in THEMES else "Purple"
    except Exception:
        return "Purple"

def reg_save_theme(name):
    try:
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY)
        winreg.SetValueEx(k, REG_VALUE, 0, winreg.REG_SZ, name)
        winreg.CloseKey(k)
    except Exception:
        pass

# ── Admin ────────────────────────────────────────────────────────────────────
def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

def relaunch_as_admin():
    """Start an elevated copy. Returns True if the UAC prompt was accepted."""
    params = None if getattr(sys, "frozen", False) else f'"{os.path.abspath(__file__)}"'
    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, None, 1
    )
    return ret > 32

def run_as_admin():
    if relaunch_as_admin():
        sys.exit()

# ── DETEKCJA POWERSHELL ──────────────────────────────────────────────────────
def is_ps_unlocked():
    """True if the effective PowerShell execution policy allows running scripts.
    Slow PowerShell cold-start is tolerated (long timeout + one retry)."""
    allowed = {"remotesigned", "unrestricted", "bypass"}
    for _ in range(2):
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-ExecutionPolicy).ToString()"],
                capture_output=True, text=True, timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            policy = (result.stdout or "").strip().lower()
            if policy:
                return policy in allowed
        except Exception:
            pass
    return False

# ── GitHub download ──────────────────────────────────────────────────────────
def gh_download(repo_path, log_fn):
    url = GITHUB_RAW + "/" + urllib.request.quote(repo_path, safe="/")
    local = TEMP_DIR / Path(repo_path).name
    log_fn(f"   Downloading: {Path(repo_path).name} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "WinTweaksGUI/1.0"})
    for attempt, verify in enumerate((True, False)):
        try:
            ctx = ssl.create_default_context()
            if not verify:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                log_fn("   SSL cert error — retrying without verification...")
            with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
                local.write_bytes(resp.read())
            log_fn(f"   OK: {local.name}")
            return local
        except urllib.error.URLError as e:
            reason = str(e.reason) if hasattr(e, "reason") else str(e)
            if verify and any(k in reason.upper() for k in ("SSL", "CERTIFICATE", "CERT")):
                continue
            log_fn(f"   ERROR: {e}")
            return None
        except Exception as e:
            log_fn(f"   ERROR: {e}")
            return None
    log_fn("   ERROR: Download failed (SSL issue on this system).")
    return None

# ── Blocking runners ─────────────────────────────────────────────────────────
def _run_window_block(label, cmd, log_fn, cwd=None):
    log_fn(f"\n>> {label}")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else str(TEMP_DIR),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        proc.wait()
        if proc.returncode == 0:
            log_fn(f"OK  {label} — done.")
        else:
            log_fn(f"XX  {label} — exit code {proc.returncode}")
    except Exception as e:
        log_fn(f"XX  {e}")

def _do_ps1(label, repo_path, log_fn):
    local = gh_download(repo_path, log_fn)
    if local:
        _run_window_block(label,
                          ["powershell.exe", "-ExecutionPolicy", "Bypass", "-File", str(local)],
                          log_fn, cwd=local.parent)

def _do_bat(label, repo_path, log_fn):
    local = gh_download(repo_path, log_fn)
    if local:
        _run_window_block(label, ["cmd.exe", "/c", str(local)], log_fn, cwd=local.parent)

def _do_reg(label, repo_path, log_fn):
    local = gh_download(repo_path, log_fn)
    if local:
        log_fn(f"\n>> Importing registry: {local.name}")
        ret = subprocess.Popen(["reg.exe", "import", str(local)]).wait()
        log_fn("OK  Registry imported." if ret == 0 else f"XX  reg import failed (code {ret})")

def _do_ps1_extra(label, ps1_repo, extra_repo, log_fn):
    local_ps1 = gh_download(ps1_repo, log_fn)
    local_extra = gh_download(extra_repo, log_fn)
    if local_ps1 and local_extra:
        _run_window_block(label,
                          ["powershell.exe", "-ExecutionPolicy", "Bypass", "-File", str(local_ps1)],
                          log_fn, cwd=local_ps1.parent)

# ── Worker thread ────────────────────────────────────────────────────────────
class Worker(QThread):
    done = pyqtSignal()

    def __init__(self, tasks):
        super().__init__()
        self.tasks = tasks

    def run(self):
        for i, task in enumerate(self.tasks, 1):
            task(i)
        self.done.emit()

# ── Widgety ──────────────────────────────────────────────────────────────────
class ActionRow(QFrame):
    def __init__(self, label, desc, btn_text, callback):
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(10)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.lbl_title = QLabel(label)
        self.lbl_title.setObjectName("cardTitle")
        self.lbl_desc = QLabel(desc)
        self.lbl_desc.setObjectName("cardDesc")
        self.lbl_desc.setWordWrap(True)
        text_layout.addWidget(self.lbl_title)
        text_layout.addWidget(self.lbl_desc)

        self.btn = QPushButton(btn_text)
        self.btn.setObjectName("runBtn")
        self.btn.setFixedSize(88, 32)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(callback)

        layout.addLayout(text_layout, 1)
        layout.addWidget(self.btn, 0, Qt.AlignmentFlag.AlignVCenter)

class CheckRow(QFrame):
    def __init__(self, key, label, desc, on_toggle):
        super().__init__()
        self.key = key
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)

        self.cb = QCheckBox()
        self.cb.setObjectName("cardCheck")
        self.cb.stateChanged.connect(lambda s: on_toggle(key, s == Qt.CheckState.Checked.value))

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.lbl_title = QLabel(label)
        self.lbl_title.setObjectName("cardTitle")
        self.lbl_desc = QLabel(desc)
        self.lbl_desc.setObjectName("cardDesc")
        self.lbl_desc.setWordWrap(True)
        text_layout.addWidget(self.lbl_title)
        text_layout.addWidget(self.lbl_desc)

        layout.addWidget(self.cb, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(text_layout, 1)

# ── Main ──────────────────────────────────────────────────────────────
class App(QMainWindow):
    log_signal = pyqtSignal(str)
    ps_checked = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.theme_name = reg_load_theme()
        self.T = dict(THEMES[self.theme_name])

        self.setWindowTitle("Windows Tweaks GUI  —  kubsonxtm")

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "kubsonxtm.WindowsTweaksGUI.1"
            )
        except Exception:
            pass

        ico_path = resource_path("rocket.ico")
        if os.path.exists(ico_path):
            icon = QIcon()
            icon.addFile(ico_path)
            for size in (16, 24, 32, 48, 64, 128, 256):
                pm = QPixmap(ico_path)
                if not pm.isNull():
                    icon.addPixmap(pm.scaled(
                        size, size,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ))
            self.setWindowIcon(icon)
            QApplication.setWindowIcon(icon)

        self.resize(800, 540)
        self.setMinimumSize(800, 540)

        self._log_buffer = []
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(80)
        self._log_timer.timeout.connect(self._flush_log)
        self._log_timer.start()
        self.log_signal.connect(self._queue_log)

        self._built_tabs = set()
        self._start_run_btn = None
        self._build_ui()
        self._apply_stylesheet()

        self.ps_unlocked = False
        if not is_admin():
            # No admin -> only the "Admin" tab is available, no PS check.
            self.log("⚠  Administrator rights missing.\n   Click 'Relaunch' on the Admin tab.")
            self.show()
            return

        # ── Powershell (async check, never blocks the UI) ────────────
        self.ps_checked.connect(self._on_ps_checked)
        self.log("…  Checking PowerShell execution policy…")
        if self._start_run_btn:
            self._start_run_btn.setEnabled(False)
            self._start_run_btn.setText("Checking…")
        threading.Thread(
            target=lambda: self.ps_checked.emit(is_ps_unlocked()), daemon=True
        ).start()

        self.show()

    # ── Log ──────────────────────────────────────────────────────────
    def _queue_log(self, msg):
        self._log_buffer.append(msg)

    def _flush_log(self):
        if not self._log_buffer:
            return
        chunk = "\n".join(self._log_buffer) + "\n"
        self._log_buffer.clear()
        self.log_box.append(chunk.rstrip("\n"))
        sb = self.log_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def log(self, msg):
        self.log_signal.emit(msg)

    def _clear_log(self):
        self.log_box.clear()

    # ── Build UI ─────────────────────────────────────────────────────
    def _build_ui(self):
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = QFrame()
        self.header.setObjectName("header")
        self.header.setFixedHeight(50)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(18, 0, 14, 0)
        hl.setSpacing(10)

        self.lbl_app = QLabel("Windows Tweaks GUI")
        self.lbl_app.setObjectName("headerTitle")
        self.lbl_repo = QLabel(
            '<a href="https://github.com/kubsonxtm/Windows-Tweaks-GUI" '
            'style="color: #9099b8; text-decoration: none;">'
            'kubsonxtm/Windows-Tweaks-GUI</a>'
        )
        self.lbl_repo.setObjectName("headerRepo")
        self.lbl_repo.setOpenExternalLinks(True)
        self.lbl_repo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_repo.setTextFormat(Qt.TextFormat.RichText)

        hl.addWidget(self.lbl_app)
        hl.addWidget(self.lbl_repo)
        hl.addStretch(1)

        if not is_admin():
            self.btn_admin = QPushButton("⚠ Not Admin")
            self.btn_admin.setObjectName("adminBtn")
            self.btn_admin.setFixedHeight(28)
            self.btn_admin.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_admin.clicked.connect(self._relaunch_admin)
            hl.addWidget(self.btn_admin)

        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setObjectName("settingsBtn")
        self.btn_settings.setFixedSize(38, 38)
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(self._show_settings)
        hl.addWidget(self.btn_settings)

        root.addWidget(self.header)

        sep = QFrame()
        sep.setObjectName("sep")
        sep.setFixedHeight(1)
        root.addWidget(sep)

        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(14, 12, 14, 12)
        bl.setSpacing(8)

        self.content_stack = QStackedWidget()
        self.content_stack.setObjectName("contentStack")
        bl.addWidget(self.content_stack, 3)

        self.log_panel = QFrame()
        self.log_panel.setObjectName("panel")
        ll = QVBoxLayout(self.log_panel)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(6)

        self.lbl_log = QLabel("Log")
        self.lbl_log.setObjectName("logTitle")
        ll.addWidget(self.lbl_log)

        self.log_box = QTextEdit()
        self.log_box.setObjectName("logBox")
        self.log_box.setReadOnly(True)
        self.log_box.setFont(QFont("Consolas", 10))
        ll.addWidget(self.log_box, 1)

        self.btn_clear = QPushButton("Clear log")
        self.btn_clear.setObjectName("clearBtn")
        self.btn_clear.setFixedHeight(28)
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self._clear_log)
        ll.addWidget(self.btn_clear)

        bl.addWidget(self.log_panel, 2)
        root.addWidget(body, 1)

        self.tabview = QTabWidget()
        self.tabview.setObjectName("tabview")
        self.tabview.currentChanged.connect(self._on_tab_change)

        if is_admin():
            self.tabview.addTab(self._make_start_tab(), "Start")
        else:
            self.tabview.addTab(self._make_admin_tab(), "Admin")
        self.content_stack.addWidget(self.tabview)

        self.settings_panel = self._make_settings_panel()
        self.content_stack.addWidget(self.settings_panel)

    # ── Scroll helper ────────────────────────────────────────────────
    def _scrollable(self):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setObjectName("scrollArea")
        inner = QWidget()
        inner.setObjectName("scrollInner")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        sa.setWidget(inner)
        return sa, layout

    def _section(self, layout, text):
        row = QHBoxLayout()
        lbl = QLabel(text.upper())
        lbl.setObjectName("sectionLbl")
        row.addWidget(lbl)
        line = QFrame()
        line.setObjectName("sectionLine")
        line.setFrameShape(QFrame.Shape.HLine)
        row.addWidget(line, 1)
        layout.addLayout(row)

    # ── Animacje ────────────────────────────────────────────────────
    def _animate_stack(self, index, direction=1):
        if self.content_stack.currentIndex() == index:
            return

        old = self.content_stack.currentWidget()
        if old is not None:
            eff_out = QGraphicsOpacityEffect(old)
            old.setGraphicsEffect(eff_out)
            anim_out = QPropertyAnimation(eff_out, b"opacity", self)
            anim_out.setDuration(180)
            anim_out.setStartValue(1.0)
            anim_out.setEndValue(0.0)
            anim_out.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim_out.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

        self.content_stack.setCurrentIndex(index)
        new = self.content_stack.currentWidget()
        if new is None:
            return

        eff_in = QGraphicsOpacityEffect(new)
        new.setGraphicsEffect(eff_in)

        anim_in = QPropertyAnimation(eff_in, b"opacity", self)
        anim_in.setDuration(220)
        anim_in.setStartValue(0.0)
        anim_in.setEndValue(1.0)
        anim_in.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim_in.finished.connect(lambda: new.setGraphicsEffect(None))
        anim_in.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

        start_pos = new.pos() - QPoint(18 * direction, 0)
        end_pos = new.pos()
        new.move(start_pos)

        anim_pos = QPropertyAnimation(new, b"pos", self)
        anim_pos.setDuration(220)
        anim_pos.setStartValue(start_pos)
        anim_pos.setEndValue(end_pos)
        anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim_pos.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def _fade_in_widget(self, widget):
        if widget is None:
            return

        if getattr(widget, "_is_animating", False):
            return

        widget._is_animating = True

        try:
            if not hasattr(widget, "_orig_pos"):
                widget._orig_pos = widget.pos()

            start_pos = widget._orig_pos - QPoint(20, 0)
            end_pos = widget._orig_pos

            eff = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(eff)
            
            anim_eff = QPropertyAnimation(eff, b"opacity", widget)
            anim_eff.setDuration(200)
            anim_eff.setStartValue(0.0)
            anim_eff.setEndValue(1.0)
            anim_eff.setEasingCurve(QEasingCurve.Type.OutCubic)
            
            widget.move(start_pos)

            anim_pos = QPropertyAnimation(widget, b"pos", widget)
            anim_pos.setDuration(200)
            anim_pos.setStartValue(start_pos)
            anim_pos.setEndValue(end_pos)
            anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _cleanup():
                widget.setGraphicsEffect(None)
                widget._is_animating = False

            anim_pos.finished.connect(_cleanup)

            anim_eff.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            anim_pos.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            
        except Exception:
            widget._is_animating = False
            
    def _fade_only(self, widget):
        """Tylko płynne rozjaśnienie (bez przesuwania)."""
        if widget is None:
            return

        if getattr(widget, "_is_fading", False):
            return

        widget._is_fading = True

        try:
            eff = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(eff)
            
            anim_eff = QPropertyAnimation(eff, b"opacity", widget)
            anim_eff.setDuration(200)
            anim_eff.setStartValue(0.2)
            anim_eff.setEndValue(1.0)
            anim_eff.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _cleanup():
                widget.setGraphicsEffect(None)
                widget._is_fading = False

            anim_eff.finished.connect(_cleanup)
            anim_eff.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            
        except Exception:
            widget._is_fading = False

    def _show_settings(self):
        self._animate_stack(1, direction=1)

    def _hide_settings(self):
        self._animate_stack(0, direction=-1)

    # ── Start tab ────────────────────────────────────────────────────
    def _make_start_tab(self):
        sa, layout = self._scrollable()
        info = QLabel(
            "PowerShell scripts are currently DISABLED on this system.\n"
            "Click Run below to enable them — other tabs will appear automatically."
        )
        info.setObjectName("infoLbl")
        info.setWordWrap(True)
        layout.addWidget(info)

        self._start_run_btn = None
        row = ActionRow(
            "Enable PowerShell Scripts",
            "Unlocks PS execution policy\n1 Enable powershell scripts.cmd",
            "Run",
            self._run_enable_ps,
        )
        self._start_run_btn = row.btn
        layout.addWidget(row)
        layout.addStretch(1)
        return sa

    # ── Admin tab (shown instead of Start when not elevated) ─────────
    def _make_admin_tab(self):
        sa, layout = self._scrollable()
        info = QLabel(
            "Administrator rights are MISSING.\n"
            "Click Relaunch below to restart the app as Administrator."
        )
        info.setObjectName("infoLbl")
        info.setWordWrap(True)
        layout.addWidget(info)

        row = ActionRow(
            "Administrator Required",
            "Missing administrator rights — relaunches the app elevated (UAC prompt)",
            "Relaunch",
            self._relaunch_admin,
        )
        layout.addWidget(row)
        layout.addStretch(1)
        return sa

    def _relaunch_admin(self):
        if relaunch_as_admin():
            QApplication.quit()
        else:
            self.log("⚠  Elevation cancelled — still no administrator rights.")

    def _run_enable_ps(self):
        if self._start_run_btn:
            self._start_run_btn.setEnabled(False)
            self._start_run_btn.setText("Running…")

        def _task():
            _do_bat("Enable PS", "1 Enable powershell scripts.cmd", self.log)
            ok = is_ps_unlocked()
            if not ok:
                self.log("⚠  PowerShell still disabled — try running as admin.")
            self.ps_checked.emit(ok)

        threading.Thread(target=_task, daemon=True).start()

    def _on_ps_checked(self, ok):
        # runs in the GUI thread (signal)
        if ok:
            if not self.ps_unlocked:
                self.log("✔  PowerShell scripts enabled — loading all tabs…")
                self._unlock_all_tabs()
        else:
            self.log("⚠  PowerShell scripts not yet enabled.\n   Run 'Enable PowerShell Scripts' first.")
            self._reset_start_btn()

    def _reset_start_btn(self):
        if self._start_run_btn:
            self._start_run_btn.setEnabled(True)
            self._start_run_btn.setText("Run")

    def _unlock_all_tabs(self):
        self.ps_unlocked = True
        for i in range(self.tabview.count()):
            if self.tabview.tabText(i) == "Start":
                self.tabview.removeTab(i)
                break
        self._build_drivers()
        self._build_debloat()
        self._build_tweaks()
        self._build_automated()
        if self.tabview.count() > 0:
            self.tabview.setCurrentIndex(0)

    def _on_tab_change(self, idx):
        if idx < 0:
            return
        name = self.tabview.tabText(idx)
        if name not in self._built_tabs:
            if name == "Drivers":
                self._build_drivers()
            elif name == "Debloat":
                self._build_debloat()
            elif name == "Tweaks":
                self._build_tweaks()
            elif name == "Automated":
                self._build_automated()
        self._fade_in_widget(self.tabview.widget(idx))

    # ── Drivers ──────────────────────────────────────────────────────
    def _build_drivers(self):
        if "Drivers" in self._built_tabs:
            return
        self._built_tabs.add("Drivers")
        sa, layout = self._scrollable()
        self._section(layout, "System Libraries")
        layout.addWidget(ActionRow("C++ Redistributables",
            "Microsoft Visual C++ Redistributable\n2 Drivers/C++.ps1",
            "Run",
            lambda: self._run_ps1("C++ Redist", "2 Drivers/C++.ps1")))
        layout.addWidget(ActionRow("DirectX",
            "DirectX Runtime install / update\n2 Drivers/DirectX.ps1\n⚠ Requires manual interaction",
            "Run",
            lambda: self._run_ps1("DirectX", "2 Drivers/DirectX.ps1")))
        layout.addStretch(1)
        self.tabview.addTab(sa, "Drivers")

    # ── Debloat ──────────────────────────────────────────────────────
    def _build_debloat(self):
        if "Debloat" in self._built_tabs:
            return
        self._built_tabs.add("Debloat")
        sa, layout = self._scrollable()
        self._section(layout, "Debloat Windows Apps")
        layout.addWidget(ActionRow("Debloat — All",
            "Removes ALL default Windows bloatware", "Run",
            lambda: self._run_ps1("Debloat All",
                "3 Automation/Debloat Windows Apps/Debloat (all)/Debloat all Windows Apps.ps1")))
        layout.addWidget(ActionRow("Debloat — Keep Daily",
            "Removes bloat but keeps useful everyday apps", "Run",
            lambda: self._run_ps1("Debloat Keep",
                "3 Automation/Debloat Windows Apps/Debloat (keep some apps)/Debloat Windows Apps but keep daily use.ps1")))
        layout.addStretch(1)
        self.tabview.addTab(sa, "Debloat")

    # ── Tweaks ───────────────────────────────────────────────────────
    def _build_tweaks(self):
        if "Tweaks" in self._built_tabs:
            return
        self._built_tabs.add("Tweaks")
        sa, layout = self._scrollable()

        self._section(layout, "Chris Titus Tool")
        layout.addWidget(ActionRow("Chris Titus Tool",
            "Runs cttautoconfig.ps1 from GitHub\n⚠ Requires manual interaction", "Run",
            lambda: self._run_ps1("CTT", f"{PRG}/1 CTT/cttautoconfig.ps1")))

        self._section(layout, "Power Plan")
        layout.addWidget(ActionRow("Apply Power Plan", "Imports optimised power plan", "Run",
            lambda: self._run_ps1("Power Plan", f"{PRG}/2 Powerplan/Power plan.ps1")))

        self._section(layout, "Registry")
        layout.addWidget(ActionRow("Import Registry Tweaks", "Applies registry tweaks", "Run",
            lambda: self._run_reg("Registry", f"{PRG}/3 Registry/Registry.reg")))

        self._section(layout, "O&O ShutUp10++")
        layout.addWidget(ActionRow("O&O ShutUp10++", "Runs O&O ShutUp.ps1 + imports settings.cfg", "Run",
            lambda: self._run_ps1_extra("O&O ShutUp",
                f"{PRG}/4 O&O Shutup/O&O ShutUp.ps1",
                f"{PRG}/4 O&O Shutup/O&O ShutUp settings.cfg")))

        self._section(layout, "Winaero Tweaker")
        layout.addWidget(ActionRow("Winaero Tweaker", "Runs Winaero.ps1 + imports settings.ini", "Run",
            lambda: self._run_ps1("Winaero Tweaker", f"{PRG}/5 Winaero Tweaker/Winaero.ps1")))

        self._section(layout, "Ultimate Windows Tweaker")
        layout.addWidget(ActionRow("Ultimate Windows Tweaker", "Runs UWT.ps1 + imports uwt_33557.ini", "Run",
            lambda: self._run_ps1("Ultimate Windows Tweaker", f"{PRG}/6 Ultimate Windows Tweaker/UWT.ps1")))

        layout.addStretch(1)
        self.tabview.addTab(sa, "Tweaks")

    # ── Automated ────────────────────────────────────────────────────
    def _build_automated(self):
        if "Automated" in self._built_tabs:
            return
        self._built_tabs.add("Automated")

        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(4)

        sa, layout = self._scrollable()
        wl.addWidget(sa, 1)

        top = QHBoxLayout()
        top_lbl = QLabel("Check items to include — tasks run one by one in order.")
        top_lbl.setObjectName("infoLbl")
        top.addWidget(top_lbl)
        top.addStretch(1)
        self._check_all_btn = QPushButton("Check All")
        self._check_all_btn.setObjectName("smallBtn")
        self._check_all_btn.setFixedSize(90, 26)
        self._check_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._check_all_btn.clicked.connect(self._toggle_check_all)
        top.addWidget(self._check_all_btn)
        layout.addLayout(top)

        self._av = {}
        self._av_widgets = {}

        def sec(txt):
            self._section(layout, txt)

        def chk(key, label, desc, on_toggle=None):
            row = CheckRow(key, label, desc,
                           lambda k, v: self._on_chk(k, v, on_toggle))
            self._av[key] = False
            self._av_widgets[key] = row
            layout.addWidget(row)

        sec("Drivers")
        chk("cpp", "C++ Redistributables", "2 Drivers/C++.ps1")
        chk("directx", "DirectX", "2 Drivers/DirectX.ps1  ⚠ requires manual interaction")

        sec("Debloat")
        def _on_deb_all(k, v):
            if v:
                self._av["deb_keep"] = False
                self._av_widgets["deb_keep"].cb.setChecked(False)
        def _on_deb_keep(k, v):
            if v:
                self._av["deb_all"] = False
                self._av_widgets["deb_all"].cb.setChecked(False)

        chk("deb_all", "Debloat — All", "Debloat all Windows Apps.ps1", _on_deb_all)
        chk("deb_keep", "Debloat — Keep Daily", "Debloat Windows Apps but keep daily use.ps1", _on_deb_keep)

        sec("Tweaks")
        chk("ctt", "Chris Titus Tool", "cttautoconfig.ps1  ⚠ requires manual interaction")
        chk("powerplan", "Power Plan", "Power plan.ps1")
        chk("registry", "Registry Tweaks", "Registry.reg")
        chk("oo", "O&O ShutUp10++", "O&O ShutUp.ps1 + settings.cfg")
        chk("winaero", "Winaero Tweaker", "Winaero.ps1 + imports Winaero Tweaker settings.ini")
        chk("uwt", "Ultimate Windows Tweaker", "UWT.ps1 + imports uwt_33557.ini")

        layout.addStretch(1)

        self._run_btn = QPushButton("▶  Run Selected")
        self._run_btn.setObjectName("runSelectedBtn")
        self._run_btn.setFixedHeight(38)
        self._run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_btn.clicked.connect(self._run_automated)
        wl.addWidget(self._run_btn)

        self.tabview.addTab(wrap, "Automated")

    def _on_chk(self, key, value, on_toggle):
        self._av[key] = value
        if on_toggle:
            on_toggle(key, value)
        
        if getattr(self, "_bulk_update", False):
            return

        widget = self._av_widgets.get(key)
        if widget is not None:
            self._fade_only(widget)

    def _toggle_check_all(self):
        self._bulk_update = True
        
        state = not all(v for k, v in self._av.items() if k != "deb_all")
        for key in self._av:
            if key == "deb_all":
                self._av[key] = False
                self._av_widgets[key].cb.setChecked(False)
            else:
                self._av[key] = state
                self._av_widgets[key].cb.setChecked(state)
        self._check_all_btn.setText("Uncheck All" if state else "Check All")
        
        self._bulk_update = False

        for widget in self._av_widgets.values():
            self._fade_only(widget)

    def _run_automated(self):
        a = self._av
        tasks = []
        if a.get("cpp"):       tasks.append(lambda i: _do_ps1("C++ Redist", "2 Drivers/C++.ps1", self.log))
        if a.get("directx"):   tasks.append(lambda i: _do_ps1("DirectX", "2 Drivers/DirectX.ps1", self.log))
        if a.get("deb_all"):   tasks.append(lambda i: _do_ps1("Debloat All",
            "3 Automation/Debloat Windows Apps/Debloat (all)/Debloat all Windows Apps.ps1", self.log))
        if a.get("deb_keep"):  tasks.append(lambda i: _do_ps1("Debloat Keep",
            "3 Automation/Debloat Windows Apps/Debloat (keep some apps)/Debloat Windows Apps but keep daily use.ps1", self.log))
        if a.get("ctt"):       tasks.append(lambda i: _do_ps1("CTT", f"{PRG}/1 CTT/cttautoconfig.ps1", self.log))
        if a.get("powerplan"): tasks.append(lambda i: _do_ps1("Power Plan", f"{PRG}/2 Powerplan/Power plan.ps1", self.log))
        if a.get("registry"):  tasks.append(lambda i: _do_reg("Registry", f"{PRG}/3 Registry/Registry.reg", self.log))
        if a.get("oo"):        tasks.append(lambda i: _do_ps1_extra("O&O ShutUp",
            f"{PRG}/4 O&O Shutup/O&O ShutUp.ps1",
            f"{PRG}/4 O&O Shutup/O&O ShutUp settings.cfg", self.log))
        if a.get("winaero"):   tasks.append(lambda i: _do_ps1("Winaero Tweaker",
            f"{PRG}/5 Winaero Tweaker/Winaero.ps1", self.log))
        if a.get("uwt"):       tasks.append(lambda i: _do_ps1("Ultimate Windows Tweaker",
            f"{PRG}/6 Ultimate Windows Tweaker/UWT.ps1", self.log))

        if not tasks:
            self.log("No tasks selected.")
            return

        self._run_btn.setEnabled(False)
        self._run_btn.setText("Running…")
        self.log(f"\n===  Automated: {len(tasks)} task(s) queued  ===")

        self._worker = Worker(tasks)
        self._worker.done.connect(self._run_automated_done)
        self._worker.start()

    def _run_automated_done(self):
        self.log("\n===  All done  ===")
        self._run_btn.setEnabled(True)
        self._run_btn.setText("▶  Run Selected")

    # ── Async wrappers ──────────────────────────────────────────────
    def _run_ps1(self, label, repo_path):
        threading.Thread(target=_do_ps1, args=(label, repo_path, self.log), daemon=True).start()

    def _run_bat(self, label, repo_path):
        threading.Thread(target=_do_bat, args=(label, repo_path, self.log), daemon=True).start()

    def _run_reg(self, label, repo_path):
        threading.Thread(target=_do_reg, args=(label, repo_path, self.log), daemon=True).start()

    def _run_ps1_extra(self, label, ps1_repo, extra_repo):
        threading.Thread(target=_do_ps1_extra,
                         args=(label, ps1_repo, extra_repo, self.log), daemon=True).start()

    # ── Settings panel ───────────────────────────────────────────────
    def _make_settings_panel(self):
        T = self.T
        panel = QWidget()
        panel.setObjectName("settingsPanel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(18, 18, 18, 18)
        pl.setSpacing(10)

        back = QPushButton("Back")
        back.setObjectName("smallBtn")
        back.setFixedSize(80, 30)
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(self._hide_settings)
        pl.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)

        title = QLabel("Theme")
        title.setObjectName("settingsTitle")
        pl.addWidget(title)

        sub = QLabel("Changes apply instantly. Saved to registry.")
        sub.setObjectName("infoLbl")
        pl.addWidget(sub)

        pl.addSpacing(10)

        self._theme_cards = {}
        SWATCHES = {
            "Purple": "#7c86ff",
            "AMOLED": "#e0e0e0",
            "Pink":   "#e879b8",
            "Green":  "#3ddc84",
        }

        for name, swatch in SWATCHES.items():
            card = QFrame()
            card.setObjectName("themeCard")
            card.setProperty("active", name == self.theme_name)
            card.setFixedHeight(52)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            cl = QHBoxLayout(card)
            cl.setContentsMargins(16, 0, 16, 0)
            cl.setSpacing(12)

            dot = QFrame()
            dot.setFixedSize(18, 18)
            dot.setStyleSheet(f"background-color: {swatch}; border-radius: 9px;")
            cl.addWidget(dot)

            lbl = QLabel(name)
            lbl.setObjectName("themeName")
            lbl.setStyleSheet(
                f"color: {T['accent'] if name == self.theme_name else T['text']};"
                f"background: transparent; font-weight: {'bold' if name == self.theme_name else 'normal'};"
            )
            cl.addWidget(lbl)

            cl.addStretch(1)

            active = QLabel("●  Active")
            active.setObjectName("activeLbl")
            active.setVisible(name == self.theme_name)
            cl.addWidget(active)

            card.mousePressEvent = (lambda e, n=name: self._apply_theme_live(n))
            self._theme_cards[name] = (card, lbl, active)
            pl.addWidget(card)

        pl.addSpacing(20)
        path_lbl = QLabel(f"Saved at: HKCU\\{REG_KEY}")
        path_lbl.setObjectName("repoLbl")
        pl.addWidget(path_lbl)
        pl.addStretch(1)
        return panel

    def _apply_theme_live(self, name):
        self.theme_name = name
        self.T = dict(THEMES[name])
        reg_save_theme(name)
        self._apply_stylesheet()
        self.log(f"✔  Theme '{name}' applied.")

        for tname, (card, lbl, active) in self._theme_cards.items():
            card.setProperty("active", tname == name)
            card.style().unpolish(card)
            card.style().polish(card)
            active.setVisible(tname == name)
            lbl.setStyleSheet(
                f"color: {self.T['accent'] if tname == name else self.T['text']};"
                f"background: transparent; font-weight: {'bold' if tname == name else 'normal'};"
            )

    # ── Stylesheet ───────────────────────────────────────────────────
    def _apply_stylesheet(self):
        T = self.T
        self.setStyleSheet(f"""
            QWidget#central {{
                background-color: {T['bg']};
            }}
            QFrame#header {{
                background-color: {T['panel']};
            }}
            QLabel#headerTitle {{
                color: {T['text']};
                font-size: 18px;
                font-weight: bold;
                background: transparent;
            }}
            QLabel#headerRepo {{
                color: {T['subtext']};
                font-size: 11px;
                background: transparent;
            }}
            QPushButton#adminBtn {{
                color: #e63946;
                background: transparent;
                border: none;
                font-size: 11px;
                padding: 4px 8px;
            }}
            QPushButton#adminBtn:hover {{
                background-color: {T['hover']};
                border-radius: 6px;
            }}
            QPushButton#settingsBtn {{
                color: {T['text']};
                background-color: {T['card2']};
                border: none;
                border-radius: 9px;
                font-size: 18px;
            }}
            QPushButton#settingsBtn:hover {{
                background-color: {T['hover']};
            }}
            QFrame#sep {{
                background-color: {T['sep']};
                border: none;
            }}
            QFrame#panel {{
                background-color: {T['panel']};
                border-radius: 12px;
            }}
            QLabel#logTitle {{
                color: {T['accent']};
                font-weight: bold;
                font-size: 13px;
                background: transparent;
            }}
            QTextEdit#logBox {{
                background-color: {T['logbg']};
                color: {T['text']};
                border: none;
                border-radius: 8px;
                padding: 6px;
            }}
            QPushButton#clearBtn {{
                background-color: {T['card2']};
                color: {T['subtext']};
                border: none;
                border-radius: 6px;
                font-size: 11px;
            }}
            QPushButton#clearBtn:hover {{
                background-color: {T['hover']};
            }}
            QTabWidget#tabview::pane {{
                background-color: {T['panel']};
                border: none;
                border-radius: 12px;
                top: 0px;
            }}
            QTabWidget#tabview QTabBar {{
                background: transparent;
                margin-bottom: 6px;
            }}
            QTabWidget#tabview QTabBar::tab {{
                background-color: {T['card2']};
                color: {T['subtext']};
                padding: 6px 18px;
                border: none;
                border-radius: 10px;
                margin-right: 6px;
                margin-bottom: 4px;
                margin-top: 2px;
                font-size: 12px;
            }}
            QTabWidget#tabview QTabBar::tab:selected {{
                background-color: {T['accent']};
                color: {T['accent_text']};
                font-weight: bold;
            }}
            QTabWidget#tabview QTabBar::tab:hover:!selected {{
                background-color: {T['hover']};
            }}
            QScrollArea#scrollArea {{
                background: transparent;
                border: none;
            }}
            QWidget#scrollInner {{
                background: transparent;
            }}
            QFrame#card {{
                background-color: {T['card']};
                border-radius: 10px;
            }}
            QLabel#cardTitle {{
                color: {T['text']};
                font-weight: bold;
                font-size: 13px;
                background: transparent;
            }}
            QLabel#cardDesc {{
                color: {T['subtext']};
                font-size: 10px;
                background: transparent;
            }}
            QPushButton#runBtn {{
                background-color: {T['accent']};
                color: {T['accent_text']};
                border: none;
                border-radius: 8px;
                font-weight: bold;
                font-size: 12px;
            }}
            QPushButton#runBtn:hover {{
                background-color: {T['accent2']};
            }}
            QPushButton#runBtn:disabled {{
                background-color: {T['hover']};
                color: {T['subtext']};
            }}
            QLabel#sectionLbl {{
                color: {T['subtext']};
                font-size: 10px;
                font-weight: bold;
                background: transparent;
            }}
            QFrame#sectionLine {{
                background-color: {T['sep']};
                border: none;
                max-height: 1px;
            }}
            QLabel#infoLbl {{
                color: {T['subtext']};
                font-size: 11px;
                background: transparent;
            }}
            QLabel#repoLbl {{
                color: {T['repo']};
                font-size: 9px;
                background: transparent;
            }}
            QCheckBox#cardCheck {{
                spacing: 0;
            }}
            QCheckBox#cardCheck::indicator {{
                width: 17px;
                height: 17px;
                border-radius: 4px;
                border: 1px solid {T['hover']};
                background-color: {T['card2']};
            }}
            QCheckBox#cardCheck::indicator:checked {{
                background-color: {T['accent']};
                border: 1px solid {T['accent']};
            }}
            QPushButton#smallBtn {{
                background-color: {T['card2']};
                color: {T['text']};
                border: none;
                border-radius: 6px;
                font-size: 11px;
            }}
            QPushButton#smallBtn:hover {{
                background-color: {T['hover']};
            }}
            QPushButton#runSelectedBtn {{
                background-color: {T['accent']};
                color: {T['accent_text']};
                border: none;
                border-radius: 9px;
                font-weight: bold;
                font-size: 13px;
            }}
            QPushButton#runSelectedBtn:hover {{
                background-color: {T['accent2']};
            }}
            QPushButton#runSelectedBtn:disabled {{
                background-color: {T['hover']};
                color: {T['subtext']};
            }}
            QWidget#settingsPanel {{
                background-color: {T['panel']};
                border-radius: 12px;
            }}
            QLabel#settingsTitle {{
                color: {T['text']};
                font-size: 20px;
                font-weight: bold;
                background: transparent;
            }}
            QFrame#themeCard {{
                background-color: {T['card2']};
                border-radius: 10px;
            }}
            QFrame#themeCard[active="true"] {{
                background-color: {T['card']};
                border: 1px solid {T['accent']};
            }}
            QLabel#themeName {{
                color: {T['text']};
                font-size: 14px;
                background: transparent;
            }}
            QLabel#activeLbl {{
                color: {T['accent']};
                font-size: 10px;
                background: transparent;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 10px;
                margin: 0;
            }}
            QScrollBar::handle:vertical {{
                background: {T['card2']};
                border-radius: 5px;
                min-height: 20px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {T['accent']};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
        """)

# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = App()
    sys.exit(app.exec())
