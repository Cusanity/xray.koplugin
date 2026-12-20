#!/usr/bin/env python3
"""
PyQt6 GUI front-end for the X-Ray Generator.

A desktop interface around ``generator.py`` that lets you configure providers
and API keys, browse a Calibre library, run batch X-Ray analysis with live
progress and logs, and sync the results to a KOReader device.

The command-line workflow (``python generator.py <file>``) is unchanged; this
GUI simply reuses the same backend functions.

Usage:
    python generator_gui.py

Requires:
    pip install -r requirements.txt
"""

from __future__ import annotations

import importlib
import json
import os
import socket
import subprocess
import sys
import traceback
from datetime import datetime, timedelta, timezone
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request
from typing import Any

# -----------------------------------------------------------------------------
# Make the sibling backend modules importable regardless of the current cwd.
# -----------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    # Running as a PyInstaller bundle — user data (config, output) lives next
    # to the .exe; bundled read-only assets are in sys._MEIPASS.
    _SCRIPT_DIR = os.path.dirname(sys.executable)
    _BUNDLE_DIR = sys._MEIPASS  # type: ignore[attr-defined]
else:
    _SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    _BUNDLE_DIR = _SCRIPT_DIR

if _BUNDLE_DIR not in sys.path:
    sys.path.insert(0, _BUNDLE_DIR)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

for _dependency_attempt in range(2):
    try:
        # Load .env early so ai_client picks up keys at import time.
        from dotenv import load_dotenv

        load_dotenv(os.path.join(_SCRIPT_DIR, ".env"), override=True)

        from PyQt6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
        from PyQt6.QtGui import (
            QAction,
            QColor,
            QDesktopServices,
            QFont,
            QFontMetrics,
            QIcon,
            QPainter,
            QPainterPath,
            QPen,
            QPixmap,
            QTextCursor,
        )
        from PyQt6.QtWidgets import (
            QAbstractItemView,
            QAbstractScrollArea,
            QAbstractSpinBox,
            QApplication,
            QButtonGroup,
            QCheckBox,
            QComboBox,
            QDialog,
            QDialogButtonBox,
            QDoubleSpinBox,
            QFileDialog,
            QFormLayout,
            QFrame,
            QGroupBox,
            QHBoxLayout,
            QHeaderView,
            QInputDialog,
            QLabel,
            QLineEdit,
            QMainWindow,
            QMenu,
            QMessageBox,
            QPlainTextEdit,
            QProgressBar,
            QPushButton,
            QScrollArea,
            QSizePolicy,
            QSplitter,
            QSpinBox,
            QSplashScreen,
            QStackedWidget,
            QTabWidget,
            QTableWidget,
            QTableWidgetItem,
            QTextEdit,
            QTreeWidget,
            QTreeWidgetItem,
            QVBoxLayout,
            QWidget,
            QWizard,
            QWizardPage,
        )

        import ai_client
        from atomic_file import write_bytes
        import calibre_browser
        import copilot_auth
        import md3_theme
        import retry_config
        import webdav_sync
        from retry_config import RetryChain, RetryChainOptions, RetryEntry
        from gui_i18n import AVAILABLE_LANGUAGES, tr
    except ModuleNotFoundError:
        if _dependency_attempt or __name__ != "__main__" or getattr(sys, "frozen", False):
            raise
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", os.path.join(_SCRIPT_DIR, "requirements.txt")],
            check=True,
        )
        importlib.invalidate_caches()
    else:
        break

# =============================================================================
# Constants
# =============================================================================

PROVIDERS: list[tuple[str, str]] = [
    ("openai", "OpenAI-compatible"),
    ("copilot", "GitHub Copilot"),
    ("claude", "Anthropic Claude"),
    ("groq", "Groq"),
    ("gemini", "Google Gemini"),
    ("deepseek", "DeepSeek"),
    ("antigravity", "Antigravity"),
]

# (env_var, ai_client attribute or None, label, is_secret)
# OpenAI-compatible endpoint fields (base URL + key + optional extras). Unlike
# the cloud providers below, the endpoint is user-supplied, so it exposes the
# organization / project / custom-header options an OpenAI-compatible gateway
# or proxy may require.
OPENAI_FIELDS: list[tuple[str, str | None, str, bool]] = [
    ("XRAY_API_BASE", "API_BASE_URL", "Base URL", False),
    ("XRAY_API_KEY", "API_KEY", "API Key", True),
    ("XRAY_MODELS_ENDPOINT", "MODELS_ENDPOINT", "Models Endpoint", False),
]

# Antigravity-Manager exposes an OpenAI-compatible reverse proxy locally.
ANTIGRAVITY_FIELDS: list[tuple[str, str | None, str, bool]] = [
    ("ANTIGRAVITY_API_BASE", "ANTIGRAVITY_API_BASE", "Base URL", False),
    ("ANTIGRAVITY_API_KEY", "ANTIGRAVITY_API_KEY", "API Key", True),
    (
        "ANTIGRAVITY_MODELS_ENDPOINT",
        "ANTIGRAVITY_MODELS_ENDPOINT",
        "Models Endpoint",
        False,
    ),
]

# Cloud providers only need an API key (their base URLs are fixed).
CLOUD_KEY_FIELDS: list[tuple[str, str | None, str, bool]] = [
    ("CLAUDE_API_KEY", "CLAUDE_API_KEY", "Claude API Key", True),
    ("GROQ_API_KEY", "GROQ_API_KEY", "Groq API Key", True),
    ("GEMINI_API_KEY", "GEMINI_API_KEY", "Gemini API Key", True),
    ("DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY", "DeepSeek API Key", True),
]

# Union kept for the .env load/save and apply loops that iterate every field.
KEY_FIELDS: list[tuple[str, str | None, str, bool]] = (
    OPENAI_FIELDS + ANTIGRAVITY_FIELDS + CLOUD_KEY_FIELDS
)

# Local OpenAI-compatible endpoints can leave their key empty.
_PROVIDER_KEY_MAPPING: dict[str, str] = {
    "openai": "XRAY_API_KEY",
    "claude": "CLAUDE_API_KEY",
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "antigravity": "ANTIGRAVITY_API_KEY",
}

_PROVIDER_ICON_COLORS: dict[str, str] = {
    "openai": "#1f7a8c",
    "copilot": "#6e40c9",
    "claude": "#8e5c42",
    "groq": "#a24f9b",
    "gemini": "#2e7d32",
    "deepseek": "#1565c0",
    "antigravity": "#7b61ff",
}

_PROVIDER_ICON_TEXT: dict[str, str] = {
    "openai": "O",
    "copilot": "Co",
    "claude": "C",
    "groq": "G",
    "gemini": "Ge",
    "deepseek": "D",
    "antigravity": "A",
}

_PROVIDER_ICON_CACHE: dict[str, QIcon] = {}
# Prefer downloaded online assets (.ico/.png) before local placeholder SVGs.
_PROVIDER_ICON_EXTS = (".ico", ".png", ".svg")
_PROVIDER_ICON_SIZE = 18

DEFAULT_DEVICE_PORT = 8763
_BEIJING_TZ = timezone(timedelta(hours=8))


# =============================================================================
# Helpers
# =============================================================================


def get_xray_base_dir() -> str:
    """Return the root directory where X-Ray data folders are stored.

    Can be overridden by setting XRAY_OUTPUT_DIR in the environment or .env.
    Falls back to <user_dir>/xray.
    """
    override = os.environ.get("XRAY_OUTPUT_DIR", "").strip()
    if override:
        return override
    base = (
        os.path.dirname(sys.executable)
        if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__))
    )
    return os.path.join(base, "xray")


def _get_generator() -> Any:
    import generator
    return generator


def output_json_path(epub_path: str) -> str:
    """Return the path where a book's xray_data.json lives."""
    from epub_reader import get_sdr_name
    sdr = get_sdr_name(epub_path)
    return os.path.join(get_xray_base_dir(), sdr, "xray_analysis", "xray_data.json")


def read_progress(json_path: str) -> int | None:
    """Return analysis_progress from a checkpoint file, or None if absent."""
    if not os.path.exists(json_path):
        return None
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            return int(json.load(f).get("analysis_progress", 0))
    except (json.JSONDecodeError, OSError, ValueError):
        return None


def status_text(progress: int | None) -> str:
    if progress is None:
        return "—"
    if progress >= 100:
        return tr("Complete")
    if progress <= 0:
        return tr("Pending")
    return tr("Partial {progress}%").format(progress=progress)


def fetch_models_for(api: str) -> list[str]:
    """Return the available model list for a provider."""
    if api == "copilot":
        return ai_client.fetch_copilot_models()
    if api == "claude":
        return ai_client.fetch_claude_models()
    if api == "groq":
        return ai_client.fetch_groq_models()
    if api == "gemini":
        return ai_client.fetch_gemini_models()
    if api == "deepseek":
        return ai_client.fetch_deepseek_models()
    if api == "antigravity":
        return ai_client.fetch_antigravity_models()
    return list(ai_client.AVAILABLE_MODELS)


def reset_model_caches() -> None:
    """Clear ai_client's per-provider model caches so a refresh refetches."""
    for name in (
        "_openai_models_cache",
        "_copilot_models_cache",
        "_claude_models_cache",
        "_groq_models_cache",
        "_gemini_models_cache",
        "_deepseek_models_cache",
        "_antigravity_models_cache",
    ):
        if hasattr(ai_client, name):
            setattr(ai_client, name, None)


def _http_json(url: str, headers: dict[str, str], timeout: float = 15.0) -> dict:
    """GET JSON and return a dict with helpful errors on HTTP failures."""
    req = urllib_request.Request(url=url, method="GET", headers=headers)
    try:
        with urllib_request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace").strip()
        except Exception:  # noqa: BLE001
            body = ""
        if body:
            raise RuntimeError(f"HTTP {e.code}: {body}") from e
        raise RuntimeError(f"HTTP {e.code}: {e.reason}") from e
    except urllib_error.URLError as e:
        raise RuntimeError(str(e.reason)) from e


def _safe_float(value: Any) -> float | None:
    """Best-effort float conversion for API amounts."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _check_deepseek_balance(api_key: str) -> str:
    """Fetch and format DeepSeek balance output."""
    if not api_key:
        raise ValueError(tr("Set the API key for this provider."))
    endpoint = "https://api.deepseek.com/user/balance"
    data = _http_json(
        endpoint,
        {
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    lines = [
        tr("Provider: {value}").format(value="DeepSeek"),
        tr("Endpoint: {url}").format(url=endpoint),
    ]
    if isinstance(data.get("is_available"), bool):
        yes_no = tr("Yes") if data["is_available"] else tr("No")
        lines.append(tr("Available for API calls: {value}").format(value=yes_no))

    infos = data.get("balance_infos")
    if not isinstance(infos, list) or not infos:
        lines.append(tr("No balance entries returned."))
        return "\n".join(lines)

    labels = (
        ("total_balance", tr("Total balance")),
        ("available_balance", tr("Available balance")),
        ("total_granted", tr("Total granted")),
        ("total_used", tr("Total used")),
    )
    for i, info in enumerate(infos, start=1):
        if not isinstance(info, dict):
            continue
        currency = str(info.get("currency") or info.get("currency_name") or "USD")
        lines.append(f"[{i}] {currency}")
        for key, label in labels:
            if key in info:
                lines.append(f"  {label}: {info[key]}")
    return "\n".join(lines)


def _check_openai_cost(api_key: str, api_base_url: str) -> str:
    """Fetch OpenAI organization costs (7d window) when on official API."""
    if not api_key:
        raise ValueError(tr("Set the API key for this provider."))
    if "api.openai.com" not in (api_base_url or ""):
        return tr(
            "OpenAI-compatible endpoint detected. Balance APIs vary by vendor; "
            "automatic balance check is only implemented for official OpenAI and DeepSeek."
        )

    start_time = int((datetime.now(timezone.utc) - timedelta(days=7)).timestamp())
    query = urllib_parse.urlencode(
        {
            "start_time": start_time,
            "bucket_width": "1d",
            "limit": 7,
        }
    )
    endpoint = f"https://api.openai.com/v1/organization/costs?{query}"
    data = _http_json(
        endpoint,
        {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    total = 0.0
    for bucket in data.get("data", []):
        if not isinstance(bucket, dict):
            continue
        for result in bucket.get("results", []):
            if not isinstance(result, dict):
                continue
            amount = result.get("amount")
            if isinstance(amount, dict):
                value = _safe_float(amount.get("value"))
                if value is not None:
                    total += value

    lines = [
        tr("Provider: {value}").format(value="OpenAI"),
        tr("Endpoint: {url}").format(url=endpoint),
        tr("OpenAI cost endpoint usually requires an Admin API key."),
    ]
    if total > 0:
        lines.append(tr("Last 7 days cost (USD): {value}").format(value=f"{total:.4f}"))
    else:
        lines.append(tr("No cost records returned for the selected window."))
    return "\n".join(lines)


def _check_claude_cost(admin_api_key: str) -> str:
    """Fetch Anthropic organization cost report (7d window)."""
    if not admin_api_key:
        raise ValueError(tr("Set the API key for this provider."))
    start = (datetime.now(timezone.utc) - timedelta(days=7)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    query = urllib_parse.urlencode(
        {
            "starting_at": start.isoformat().replace("+00:00", "Z"),
            "ending_at": end.isoformat().replace("+00:00", "Z"),
            "bucket_width": "1d",
        }
    )
    endpoint = f"https://api.anthropic.com/v1/organizations/cost_report?{query}"
    data = _http_json(
        endpoint,
        {
            "x-api-key": admin_api_key,
            "anthropic-version": "2023-06-01",
        },
    )
    total = 0.0
    for bucket in data.get("data", []):
        if not isinstance(bucket, dict):
            continue
        for result in bucket.get("results", []):
            if not isinstance(result, dict):
                continue
            amount = result.get("amount")
            if isinstance(amount, dict):
                value = _safe_float(amount.get("value"))
            else:
                value = _safe_float(amount)
            if value is not None:
                total += value

    lines = [
        tr("Provider: {value}").format(value="Anthropic Claude"),
        tr("Endpoint: {url}").format(url=endpoint),
        tr("Anthropic usage/cost APIs require an Admin API key (sk-ant-admin...)."),
    ]
    if total > 0:
        lines.append(tr("Last 7 days cost (USD): {value}").format(value=f"{total:.4f}"))
    else:
        lines.append(tr("No cost records returned for the selected window."))
    return "\n".join(lines)


def fetch_provider_balance_report(
    provider: str, keys: dict[str, str], api_base_url: str
) -> str:
    """Return a provider-specific balance/cost report text."""
    if provider == "deepseek":
        return _check_deepseek_balance(keys.get("DEEPSEEK_API_KEY", ""))
    if provider == "openai":
        return _check_openai_cost(keys.get("XRAY_API_KEY", ""), api_base_url)
    if provider == "claude":
        return _check_claude_cost(keys.get("CLAUDE_API_KEY", ""))
    if provider == "groq":
        return tr(
            "Groq does not document a public balance endpoint in its API reference."
        )
    if provider == "gemini":
        return tr(
            "Gemini billing balance is managed in AI Studio/Cloud Billing; "
            "no public Gemini API balance endpoint is documented."
        )
    return tr("Unsupported provider.")


def provider_balance_tooltip(provider: str) -> str:
    """Explain availability of a DeepSeek-style balance API by provider."""
    if provider == "deepseek":
        return tr("DeepSeek has a direct user balance endpoint.")
    if provider == "openai":
        return tr(
            "OpenAI provides usage/cost admin APIs, but no direct user balance endpoint like DeepSeek."
        )
    if provider == "claude":
        return tr(
            "Anthropic provides usage/cost admin APIs, but no direct user balance endpoint like DeepSeek."
        )
    if provider == "groq":
        return tr(
            "Groq does not document a public balance endpoint in its API reference."
        )
    if provider == "gemini":
        return tr(
            "Gemini billing is managed in AI Studio/Cloud Billing and has no public Gemini balance endpoint."
        )
    return tr("Unsupported provider.")


def deepseek_peak_pricing_active(now: datetime | None = None) -> bool:
    """Return True when current Beijing time is in DeepSeek peak window."""
    now = now or datetime.now(timezone.utc)
    bj = now.astimezone(_BEIJING_TZ)
    minute_of_day = bj.hour * 60 + bj.minute
    in_morning_peak = 9 * 60 <= minute_of_day < 12 * 60
    in_afternoon_peak = 14 * 60 <= minute_of_day < 18 * 60
    return in_morning_peak or in_afternoon_peak


def deepseek_pricing_badge_text() -> str:
    """Badge text for current DeepSeek pricing period."""
    if deepseek_peak_pricing_active():
        return tr("Peak x2")
    return tr("Off-peak x1")


def deepseek_pricing_tooltip() -> str:
    """Tooltip text describing DeepSeek peak-valley pricing and current status."""
    now_bj = datetime.now(timezone.utc).astimezone(_BEIJING_TZ)
    status = tr("Current: Peak x2") if deepseek_peak_pricing_active(now_bj) else tr("Current: Off-peak x1")
    return tr(
        "DeepSeek peak pricing windows (Beijing): 09:00-12:00 and 14:00-18:00. "
        "All billable items are 2x during peak windows."
    ) + "\n" + tr("Beijing time now: {time}").format(time=now_bj.strftime("%H:%M")) + "\n" + status


def _provider_icon_asset_path(provider_key: str) -> str | None:
    """Return the first matching provider icon asset path, if any."""
    rel_base = os.path.join("icons", "providers", provider_key)
    for root in (_SCRIPT_DIR, _BUNDLE_DIR):
        for ext in _PROVIDER_ICON_EXTS:
            path = os.path.join(root, rel_base + ext)
            if os.path.isfile(path):
                return path
    return None


def provider_icon(provider_key: str) -> QIcon:
    """Return a provider icon from assets, or a generated fallback."""
    cached = _PROVIDER_ICON_CACHE.get(provider_key)
    if cached is not None:
        return cached

    icon_path = _provider_icon_asset_path(provider_key)
    if icon_path:
        icon = QIcon(icon_path)
        if not icon.isNull():
            _PROVIDER_ICON_CACHE[provider_key] = icon
            return icon

    size = 18
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    color = QColor(_PROVIDER_ICON_COLORS.get(provider_key, "#607d8b"))
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(0, 0, size - 1, size - 1)

    painter.setPen(Qt.GlobalColor.white)
    font = painter.font()
    font.setBold(True)
    font.setPointSize(8)
    painter.setFont(font)
    painter.drawText(
        pix.rect(),
        Qt.AlignmentFlag.AlignCenter,
        _PROVIDER_ICON_TEXT.get(provider_key, "?"),
    )
    painter.end()

    icon = QIcon(pix)
    _PROVIDER_ICON_CACHE[provider_key] = icon
    return icon


def populate_provider_combo(combo: QComboBox) -> None:
    """Fill a provider combo with localized labels and provider icons."""
    combo.clear()
    combo.setIconSize(QSize(_PROVIDER_ICON_SIZE, _PROVIDER_ICON_SIZE))
    combo.setMinimumHeight(34)
    for key, label in PROVIDERS:
        combo.addItem(provider_icon(key), tr(label), key)
    view = combo.view()
    if view is not None:
        view.setIconSize(QSize(_PROVIDER_ICON_SIZE, _PROVIDER_ICON_SIZE))
        view.setUniformItemSizes(True)


def provider_label(provider_key: str) -> str:
    """Return the localized display label for a provider key."""
    for key, label in PROVIDERS:
        if key == provider_key:
            return tr(label)
    return provider_key


def provider_table_item(provider_key: str) -> QTableWidgetItem:
    """Return a table item with provider icon + localized label."""
    item = QTableWidgetItem(provider_label(provider_key))
    item.setIcon(provider_icon(provider_key))
    return item


def provider_row_height() -> int:
    """Return a cross-platform row height that keeps provider icon/text aligned."""
    return 48


def wrap_cell_widget(
    w: QWidget,
    max_w: int | None = None,
    align: Qt.AlignmentFlag | None = None,
    margins: tuple[int, int, int, int] = (4, 5, 4, 5),
) -> QWidget:
    """Wrap an interactive widget in a cell container to enforce padding and avoid border collisions."""
    container = QWidget()
    container.inner_widget = w
    layout = QHBoxLayout(container)
    layout.setContentsMargins(*margins)
    if align is not None:
        layout.setAlignment(align)
    if max_w is not None:
        w.setMaximumWidth(max_w)
    layout.addWidget(w)
    return container


def unwrap_cell_widget(w: QWidget | None) -> QWidget | None:
    """Retrieve the inner interactive widget from a cell container."""
    if w is None:
        return None
    return getattr(w, "inner_widget", w)



def test_device(device: str) -> tuple[bool, str]:
    """Check whether a KOReader receiver port is reachable."""
    host, _, port_str = device.partition(":")
    port = int(port_str) if port_str else DEFAULT_DEVICE_PORT
    try:
        with socket.create_connection((host, port), timeout=3):
            return True, tr("Port {host}:{port} is open.").format(host=host, port=port)
    except ConnectionRefusedError:
        return False, tr("Connection refused. Enable 'Receive from PC' on KOReader.")
    except OSError as e:
        return False, str(e)


# WebDAV status code -> (English label used as i18n key, hex color or None).
_WEBDAV_STATUS_META: dict[str, tuple[str, str | None]] = {
    webdav_sync.STATUS_SYNCED: ("Synced", "#2e7d32"),
    webdav_sync.STATUS_REMOTE_ONLY: ("On server", "#1565c0"),
    webdav_sync.STATUS_NOT_UPLOADED: ("Not uploaded", "#b58900"),
    webdav_sync.STATUS_DIFFERS: ("Differs", "#b58900"),
    webdav_sync.STATUS_ERROR: ("Error", "#c62828"),
    webdav_sync.STATUS_NONE: ("\u2014", None),
    webdav_sync.STATUS_UNCONFIGURED: ("", None),
    "checking": ("Checking\u2026", "#888888"),
}


def webdav_status_item(code: str) -> QTableWidgetItem:
    """Build a centered, colored table cell for a WebDAV status code."""
    label, color = _WEBDAV_STATUS_META.get(code, ("?", None))
    text = label if label in ("", "\u2014") else tr(label)
    item = QTableWidgetItem(text)
    if color:
        item.setForeground(QColor(color))
    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    return item


# =============================================================================
# Mouse-wheel guard
# =============================================================================


class _WheelGuard(QObject):
    """Stop the mouse wheel from changing spin box / combo box values.

    Hovering a ``QSpinBox``/``QDoubleSpinBox``/``QComboBox`` and scrolling would
    otherwise silently edit its value. This app-wide event filter swallows those
    wheel events and redirects them to the nearest scrolling ancestor, so the
    page still scrolls but the hovered field is left untouched.
    """

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Wheel and isinstance(
            obj, (QAbstractSpinBox, QComboBox)
        ):
            area = obj.parent()
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parent()
            if area is not None:
                QApplication.sendEvent(area.viewport(), event)
            return True
        return False


# =============================================================================
# Stdout redirection (captures backend print() output into the GUI log)
# =============================================================================


class _StdoutRedirector:
    """A minimal file-like object that forwards writes to a callback."""

    def __init__(self, emit) -> None:
        self._emit = emit

    def write(self, text: str) -> int:
        if text:
            self._emit(text)
        return len(text)

    def flush(self) -> None:  # noqa: D401 - file-like API
        pass


# =============================================================================
# Workers (run in QThreads)
# =============================================================================


class ProcessWorker(QObject):
    """Runs the batch analysis in a background thread."""

    progress = pyqtSignal(dict)
    log = pyqtSignal(str)
    book_started = pyqtSignal(str, int, int)   # path, index, total
    book_finished = pyqtSignal(str, bool, str)  # path, success, message
    pushed = pyqtSignal(str, bool)              # path, success
    webdav_pushed = pyqtSignal(str, bool)       # path, success
    finished = pyqtSignal()

    def __init__(self, paths: list[str], api: str, model: str,
                 device: str, auto_push: bool,
                 webdav_cfg: "webdav_sync.WebDavConfig | None" = None,
                 webdav_auto: bool = False,
                 use_gemini_batch: bool = False) -> None:
        super().__init__()
        self._paths = paths
        self._api = api
        self._model = model
        self._device = device
        self._auto_push = auto_push
        self._webdav_cfg = webdav_cfg
        self._webdav_auto = webdav_auto
        self._use_gemini_batch = use_gemini_batch
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        # Gemini polling handles remote cancellation off the GUI thread.
        _get_generator().request_stop()

    def run(self) -> None:
        import generator
        from epub_reader import get_sdr_name

        generator.set_gui_hooks(progress_hook=self.progress.emit, fatal_raises=True)
        old_stdout = sys.stdout
        sys.stdout = _StdoutRedirector(self.log.emit)
        try:
            ai_client.configure(selected_api=self._api, selected_model=self._model)
            ai_client.set_gemini_batch_enabled(self._use_gemini_batch)
            generator.set_use_gemini_batch(self._use_gemini_batch)
            try:
                client = ai_client.create_client(self._api)
                if client is None:
                    raise ValueError(tr("ERROR: Could not create AI client. Check the API key/base URL."))
            except Exception as exc:
                for path in self._paths:
                    self.book_finished.emit(path, False, str(exc))
                return

            total = len(self._paths)
            for i, path in enumerate(self._paths):
                if self._stop:
                    self.log.emit("\n" + tr("=== Stopped by user ===") + "\n")
                    break
                self.book_started.emit(path, i + 1, total)
                try:
                    generator.process_book(path, client, self._model)
                    self.book_finished.emit(path, True, "")
                    jp = output_json_path(path)
                    if self._auto_push and self._device:
                        if os.path.exists(jp):
                            self.pushed.emit(path, generator.push_to_koreader(jp, self._device))
                    if (self._webdav_auto and self._webdav_cfg
                            and self._webdav_cfg.is_configured() and os.path.exists(jp)):
                        try:
                            webdav_sync.upload_book(
                                self._webdav_cfg, get_sdr_name(path), jp
                            )
                            self.webdav_pushed.emit(path, True)
                        except Exception as e:  # noqa: BLE001
                            self.log.emit(
                                tr("[{book}] WebDAV upload failed: {error}").format(
                                    book=os.path.basename(path), error=str(e)
                                ) + "\n"
                            )
                            self.webdav_pushed.emit(path, False)
                except generator.UserStoppedError as exc:
                    if not self._stop:
                        # An expired or externally cancelled provider job failed.
                        self.book_finished.emit(path, False, str(exc))
                        continue
                    self.log.emit("\n" + tr("=== Stopped by user ===") + "\n")
                    break
                except Exception as e:  # noqa: BLE001 - report and continue
                    self.log.emit(traceback.format_exc() + "\n")
                    self.book_finished.emit(path, False, str(e))
        finally:
            sys.stdout = old_stdout
            generator.set_gui_hooks(None, False)
            self.finished.emit()


class ModelFetchWorker(QObject):
    """Fetches the model list for a provider off the UI thread."""

    done = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, api: str) -> None:
        super().__init__()
        self._api = api

    def run(self) -> None:
        try:
            self.done.emit(fetch_models_for(self._api))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class CopilotLoginWorker(QObject):
    """Runs GitHub Copilot device login off the UI thread."""

    code = pyqtSignal(str, str, str)  # verification_uri, user_code, message
    done = pyqtSignal()
    failed = pyqtSignal(str)

    def run(self) -> None:
        try:
            copilot_auth.login_device_flow(
                message_callback=lambda uri, user_code, message: self.code.emit(
                    uri, user_code, message
                )
            )
            copilot_auth.get_copilot_token(auto_login=False)
            self.done.emit()
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class _ChainModelRefreshWorker(QObject):
    """Fetches model lists for multiple providers sequentially in one thread."""

    provider_done = pyqtSignal(str, list)  # provider key, model list
    finished = pyqtSignal()

    def __init__(self, providers: list[str]) -> None:
        super().__init__()
        self._providers = providers

    def run(self) -> None:
        for provider in self._providers:
            try:
                models = fetch_models_for(provider)
            except Exception:  # noqa: BLE001
                models = []
            self.provider_done.emit(provider, models)
        self.finished.emit()


class ProviderBalanceWorker(QObject):
    """Fetches provider balance/cost information off the UI thread."""

    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, provider: str, keys: dict[str, str], api_base_url: str) -> None:
        super().__init__()
        self._provider = provider
        self._keys = keys
        self._api_base_url = api_base_url

    def run(self) -> None:
        try:
            self.done.emit(
                fetch_provider_balance_report(
                    self._provider,
                    self._keys,
                    self._api_base_url,
                )
            )
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class ScanWorker(QObject):
    """Scans a Calibre library and annotates each book with X-Ray status."""

    done = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, library: str) -> None:
        super().__init__()
        self._library = library

    def run(self) -> None:
        try:
            books = calibre_browser.scan_calibre_library(self._library)
            for b in books:
                b["progress"] = read_progress(output_json_path(b["epub_path"]))
            self.done.emit(books)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class WebDavStatusWorker(QObject):
    """Checks each book's local-vs-remote WebDAV state off the UI thread."""

    status = pyqtSignal(str, str)   # path, status code
    finished = pyqtSignal()

    def __init__(self, cfg: webdav_sync.WebDavConfig, paths: list[str]) -> None:
        super().__init__()
        self._cfg = cfg
        self._paths = paths

    def run(self) -> None:
        from epub_reader import get_sdr_name
        for path in self._paths:
            try:
                code = webdav_sync.book_status(
                    self._cfg, get_sdr_name(path), output_json_path(path)
                )
            except Exception:  # noqa: BLE001
                code = webdav_sync.STATUS_ERROR
            self.status.emit(path, code)
        self.finished.emit()


class WebDavOpWorker(QObject):
    """Uploads or downloads selected books to/from WebDAV."""

    status = pyqtSignal(str, str)   # path, post-op status code
    log = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self, cfg: webdav_sync.WebDavConfig, paths: list[str], op: str
    ) -> None:
        super().__init__()
        self._cfg = cfg
        self._paths = paths
        self._op = op  # "upload" | "download"

    def run(self) -> None:
        from epub_reader import get_sdr_name
        for path in self._paths:
            sdr = get_sdr_name(path)
            jp = output_json_path(path)
            book = os.path.basename(path)
            try:
                if self._op == "upload":
                    webdav_sync.upload_book(self._cfg, sdr, jp)
                    self.log.emit(
                        tr("[{book}] uploaded to WebDAV.").format(book=book) + "\n"
                    )
                elif self._op == "download":
                    webdav_sync.download_book(self._cfg, sdr, jp)
                    self.log.emit(
                        tr("[{book}] downloaded from WebDAV.").format(book=book) + "\n"
                    )
                else:  # delete
                    webdav_sync.delete_book(self._cfg, sdr)
                    self.log.emit(
                        tr("[{book}] deleted from WebDAV.").format(book=book) + "\n"
                    )
            except Exception as e:  # noqa: BLE001
                key = (
                    "[{book}] WebDAV upload failed: {error}" if self._op == "upload"
                    else "[{book}] WebDAV download failed: {error}" if self._op == "download"
                    else "[{book}] WebDAV delete failed: {error}"
                )
                self.log.emit(tr(key).format(book=book, error=str(e)) + "\n")
            try:
                code = webdav_sync.book_status(self._cfg, sdr, jp)
            except Exception:  # noqa: BLE001
                code = webdav_sync.STATUS_ERROR
            self.status.emit(path, code)
        self.finished.emit()


# =============================================================================
# WebDAV folder browser dialog
# =============================================================================

_WEBDAV_FOLDER_PLACEHOLDER = "__loading__"


class WebDavFolderDialog(QDialog):
    """Interactive folder-tree browser for a WebDAV server.

    Opens at *cfg.root*, lazily loads sub-collections as the user expands
    nodes, and returns the selected folder URL via :meth:`selected_url`.
    """

    def __init__(self, cfg: "webdav_sync.WebDavConfig", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Browse WebDAV Folders"))
        self.resize(580, 440)
        self._cfg = cfg
        self._selected_url = cfg.root

        layout = QVBoxLayout(self)

        info = QLabel(
            tr("Select a folder to use as the WebDAV base URL for X-Ray sync.")
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        sel_row = QHBoxLayout()
        sel_row.addWidget(QLabel(tr("Selected:")))
        self._sel_edit = QLineEdit(cfg.root)
        self._sel_edit.setReadOnly(True)
        sel_row.addWidget(self._sel_edit, 1)
        layout.addLayout(sel_row)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.itemExpanded.connect(self._on_expand)
        self._tree.itemClicked.connect(self._on_click)
        layout.addWidget(self._tree, 1)

        self._status_lbl = QLabel("")
        self._status_lbl.setProperty("class", "hint")
        layout.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton(tr("Select This Folder"))
        ok_btn.setProperty("role", "filled")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setProperty("role", "text")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self._populate_root()

    def selected_url(self) -> str:
        """Return the URL the user last clicked, or the root if nothing was clicked."""
        return self._selected_url

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _populate_root(self) -> None:
        self._tree.clear()
        root_name = self._cfg.root.rstrip("/").rsplit("/", 1)[-1] or "/"
        root_item = QTreeWidgetItem([root_name])
        root_item.setData(0, Qt.ItemDataRole.UserRole, self._cfg.root)
        self._tree.addTopLevelItem(root_item)
        self._load_children(root_item)   # blocking, but typically fast
        root_item.setExpanded(True)
        self._tree.setCurrentItem(root_item)

    def _add_placeholder(self, parent_item: QTreeWidgetItem) -> None:
        """Add a non-interactive child that triggers loading on first expand."""
        ph = QTreeWidgetItem(parent_item, ["\u2026"])
        ph.setData(0, Qt.ItemDataRole.UserRole, _WEBDAV_FOLDER_PLACEHOLDER)
        ph.setFlags(Qt.ItemFlag(0))  # not selectable / interactive

    def _on_expand(self, item: QTreeWidgetItem) -> None:
        """Replace a single placeholder child with the real sub-collections."""
        if (
            item.childCount() == 1
            and item.child(0).data(0, Qt.ItemDataRole.UserRole)
                == _WEBDAV_FOLDER_PLACEHOLDER
        ):
            item.takeChildren()
            self._load_children(item)

    def _on_click(self, item: QTreeWidgetItem) -> None:
        url = item.data(0, Qt.ItemDataRole.UserRole)
        if url and url != _WEBDAV_FOLDER_PLACEHOLDER:
            self._selected_url = url
            self._sel_edit.setText(url)

    def _load_children(self, item: QTreeWidgetItem) -> None:
        """PROPFIND depth=1 on *item*'s URL and populate child items."""
        url = item.data(0, Qt.ItemDataRole.UserRole)
        if not url or url == _WEBDAV_FOLDER_PLACEHOLDER:
            return
        self._status_lbl.setText(tr("Loading\u2026"))
        QApplication.processEvents()
        try:
            children = webdav_sync.list_children(self._cfg, url)
            for child_url, name in children:
                child_item = QTreeWidgetItem(item, [name])
                child_item.setData(0, Qt.ItemDataRole.UserRole, child_url)
                self._add_placeholder(child_item)  # deferred expand
            self._status_lbl.setText("")
        except webdav_sync.WebDavError as exc:
            self._status_lbl.setText(tr("Error: {msg}").format(msg=str(exc)))


# =============================================================================
# Add-Model Dialog
# =============================================================================

class _AddModelDialog(QDialog):
    """Popup for picking a provider + model to add to the retry chain."""

    def __init__(self, parent: "MainWindow") -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Add Model"))
        self.setMinimumWidth(480)
        self._model_thread: QThread | None = None
        self._model_worker: "ModelFetchWorker | None" = None

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.provider_combo = QComboBox()
        populate_provider_combo(self.provider_combo)
        cur_idx = self.provider_combo.findData(parent.provider_combo.currentData())
        if cur_idx >= 0:
            self.provider_combo.setCurrentIndex(cur_idx)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow(tr("Provider:"), self.provider_combo)

        self.base_url_label = QLabel(tr("Base URL:"))
        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("http://localhost:8080/v1")
        existing_base_url = parent._key_edits.get("XRAY_API_BASE")
        if existing_base_url:
            self.base_url_edit.setText(existing_base_url.text().strip())
        form.addRow(self.base_url_label, self.base_url_edit)

        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(320)
        cur_model = parent.model_combo.currentText()
        for i in range(parent.model_combo.count()):
            self.model_combo.addItem(parent.model_combo.itemText(i))
        if cur_model:
            self.model_combo.setCurrentText(cur_model)
        self.refresh_btn = QPushButton(tr("Refresh"))
        self.refresh_btn.setProperty("role", "tonal")
        self.refresh_btn.clicked.connect(self._refresh_models)
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_btn)
        model_row_w = QWidget()
        model_row_w.setLayout(model_row)
        form.addRow(tr("Model:"), model_row_w)

        self.api_key_label = QLabel(tr("API Key:"))
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText(tr("Enter API key…"))
        form.addRow(self.api_key_label, self.api_key_edit)

        layout.addLayout(form)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setProperty("role", "filled")
        cancel_btn = btns.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setProperty("role", "text")
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self._on_provider_changed()

    def _on_provider_changed(self) -> None:
        parent: "MainWindow" = self.parent()  # type: ignore[assignment]
        api = self.provider_combo.currentData()
        env_var = _PROVIDER_KEY_MAPPING.get(api, "")
        needs_key = bool(env_var)
        is_compatible = api in ("openai", "antigravity")
        base_env_var = (
            "ANTIGRAVITY_API_BASE" if api == "antigravity" else "XRAY_API_BASE"
        )
        self.base_url_label.setVisible(is_compatible)
        self.base_url_edit.setVisible(is_compatible)
        if is_compatible:
            self.base_url_edit.setPlaceholderText(
                "http://127.0.0.1:8045/v1"
                if api == "antigravity"
                else "http://localhost:8080/v1"
            )
            existing = parent._key_edits.get(base_env_var)
            self.base_url_edit.setText(existing.text().strip() if existing else "")
        self.api_key_label.setVisible(needs_key)
        self.api_key_edit.setVisible(needs_key)
        if needs_key:
            existing = parent._key_edits.get(env_var)
            self.api_key_edit.setText(existing.text().strip() if existing else "")
        # Reload model list from cache; if empty, kick off a background fetch.
        cached = getattr(ai_client, f"_{api}_models_cache", None)
        if cached:
            current = self.model_combo.currentText()
            self.model_combo.clear()
            self.model_combo.addItems(cached)
            if current in cached:
                self.model_combo.setCurrentText(current)
            else:
                self.model_combo.setCurrentIndex(0)
        else:
            self.model_combo.clear()
            self._refresh_models()

    def _push_key_to_parent(self) -> None:
        """Copy the entered API key into the parent's key_edits field."""
        parent: "MainWindow" = self.parent()  # type: ignore[assignment]
        api = self.provider_combo.currentData()
        if api in ("openai", "antigravity"):
            base_env_var = (
                "ANTIGRAVITY_API_BASE" if api == "antigravity" else "XRAY_API_BASE"
            )
            if base_env_var in parent._key_edits:
                parent._key_edits[base_env_var].setText(self.base_url_edit.text().strip())
        env_var = _PROVIDER_KEY_MAPPING.get(api, "")
        if env_var and env_var in parent._key_edits:
            key_text = self.api_key_edit.text().strip()
            if key_text:
                parent._key_edits[env_var].setText(key_text)

    def _accept(self) -> None:
        self._push_key_to_parent()
        self.accept()

    def _refresh_models(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        parent: "MainWindow" = self.parent()  # type: ignore[assignment]
        self._push_key_to_parent()
        parent._apply_config()
        reset_model_caches()
        api = self.provider_combo.currentData()
        self.refresh_btn.setEnabled(False)
        self._model_thread = QThread()
        self._model_worker = ModelFetchWorker(api)
        self._model_worker.moveToThread(self._model_thread)
        self._model_thread.started.connect(self._model_worker.run)
        self._model_worker.done.connect(self._on_models_done)
        self._model_worker.failed.connect(self._on_models_failed)
        self._model_worker.done.connect(self._model_thread.quit)
        self._model_worker.failed.connect(self._model_thread.quit)
        self._model_thread.finished.connect(self._cleanup_model_thread)
        self._model_thread.start()

    def _on_models_done(self, models: list) -> None:
        current = self.model_combo.currentText()
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if current and current in models:
            self.model_combo.setCurrentText(current)
        elif models:
            self.model_combo.setCurrentIndex(0)

    def _on_models_failed(self, msg: str) -> None:
        QMessageBox.warning(self, tr("Model fetch failed"), msg)

    def _cleanup_model_thread(self) -> None:
        self.refresh_btn.setEnabled(True)
        if self._model_thread is not None:
            self._model_thread.wait()
        self._model_thread = None
        self._model_worker = None

    def selected_provider(self) -> str:
        return self.provider_combo.currentData() or "openai"

    def selected_model(self) -> str:
        return self.model_combo.currentText().strip()


class SetupWizard(QWizard):
    """Guided first-time setup for core app configuration."""

    def __init__(self, parent: "MainWindow") -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Setup Wizard"))
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setOption(QWizard.WizardOption.HaveHelpButton, False)
        self.resize(760, 520)

        self._parent = parent
        self._webdav_authenticated = False

        self.addPage(self._build_provider_page())
        self.addPage(self._build_library_page())
        self.addPage(self._build_sync_page())
        self.addPage(self._build_finish_page())

        self.setButtonText(QWizard.WizardButton.NextButton, tr("Next"))
        self.setButtonText(QWizard.WizardButton.BackButton, tr("Back"))
        self.setButtonText(QWizard.WizardButton.FinishButton, tr("Finish"))
        self.setButtonText(QWizard.WizardButton.CancelButton, tr("Cancel"))

        for btn_id, role in [
            (QWizard.WizardButton.NextButton, "filled"),
            (QWizard.WizardButton.FinishButton, "filled"),
            (QWizard.WizardButton.BackButton, "outlined"),
            (QWizard.WizardButton.CancelButton, "text"),
        ]:
            b = self.button(btn_id)
            if b is not None:
                b.setProperty("role", role)
                b.style().unpolish(b)
                b.style().polish(b)

    def _build_provider_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle(tr("Provider & Model"))
        page.setSubTitle(tr("Choose your primary provider, model, and API key."))

        form = QFormLayout(page)
        self.w_provider_combo = QComboBox()
        populate_provider_combo(self.w_provider_combo)
        cur_idx = self.w_provider_combo.findData(self._parent.provider_combo.currentData())
        if cur_idx >= 0:
            self.w_provider_combo.setCurrentIndex(cur_idx)
        self.w_provider_combo.currentIndexChanged.connect(self._on_wizard_provider_changed)
        form.addRow(tr("Provider:"), self.w_provider_combo)

        self.w_base_url_label = QLabel(tr("Base URL:"))
        self.w_base_url_edit = QLineEdit()
        self.w_base_url_edit.setPlaceholderText("http://localhost:8080/v1")
        existing_base_url = self._parent._key_edits.get("XRAY_API_BASE")
        if existing_base_url:
            self.w_base_url_edit.setText(existing_base_url.text().strip())
        form.addRow(self.w_base_url_label, self.w_base_url_edit)

        model_row = QHBoxLayout()
        self.w_model_combo = QComboBox()
        self.w_model_combo.setEditable(True)
        self.w_model_combo.setMinimumWidth(360)
        self.w_model_refresh_btn = QPushButton(tr("Refresh"))
        self.w_model_refresh_btn.clicked.connect(self._wizard_refresh_models)
        model_row.addWidget(self.w_model_combo, 1)
        model_row.addWidget(self.w_model_refresh_btn)
        model_row_w = QWidget()
        model_row_w.setLayout(model_row)
        form.addRow(tr("Model:"), model_row_w)

        self.w_api_key_label = QLabel(tr("API Key:"))
        self.w_api_key_edit = QLineEdit()
        self.w_api_key_edit.setAccessibleName(tr("API Key:"))
        self.w_api_key_label.setBuddy(self.w_api_key_edit)
        self.w_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.w_api_key_edit.setPlaceholderText(tr("Enter API key…"))
        key_row = QHBoxLayout()
        key_row.addWidget(self.w_api_key_edit, 1)
        self.w_show_key = QCheckBox(tr("Show"))
        self.w_show_key.stateChanged.connect(
            lambda state: self.w_api_key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if state else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.w_show_key)
        key_row_w = QWidget()
        key_row_w.setLayout(key_row)
        form.addRow(self.w_api_key_label, key_row_w)

        self.w_provider_hint = QLabel("")
        self.w_provider_hint.setProperty("class", "hint")
        self.w_provider_hint.setWordWrap(True)
        form.addRow("", self.w_provider_hint)

        self.w_gemini_batch_chk = QCheckBox(
            tr("Use Gemini Batch API (50% cost discount)")
        )
        form.addRow("", self.w_gemini_batch_chk)

        self._on_wizard_provider_changed()
        return page

    def _build_library_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle(tr("Library & Advanced"))
        page.setSubTitle(tr("Set your Calibre library and output settings."))

        form = QFormLayout(page)
        lib_row = QHBoxLayout()
        self.w_calibre_edit = QLineEdit(self._parent.calibre_edit.text().strip())
        lib_scan = QPushButton(tr("Scan"))
        lib_scan.clicked.connect(self._wizard_auto_detect_calibre)
        lib_browse = QPushButton(tr("Browse…"))
        lib_browse.clicked.connect(self._wizard_browse_calibre)
        lib_row.addWidget(self.w_calibre_edit, 1)
        lib_row.addWidget(lib_scan)
        lib_row.addWidget(lib_browse)
        lib_row_w = QWidget()
        lib_row_w.setLayout(lib_row)
        form.addRow(tr("Calibre Library:"), lib_row_w)

        out_row = QHBoxLayout()
        self.w_output_edit = QLineEdit(self._parent.xray_output_edit.text().strip())
        self.w_output_edit.setPlaceholderText(tr("Default: <app folder>/xray"))
        out_browse = QPushButton(tr("Browse…"))
        out_browse.clicked.connect(self._wizard_browse_output)
        out_row.addWidget(self.w_output_edit, 1)
        out_row.addWidget(out_browse)
        out_row_w = QWidget()
        out_row_w.setLayout(out_row)
        form.addRow(tr("X-Ray Output Folder:"), out_row_w)

        self.w_temp_spin = QDoubleSpinBox()
        self.w_temp_spin.setRange(0.0, 2.0)
        self.w_temp_spin.setSingleStep(0.1)
        self.w_temp_spin.setValue(self._parent.temp_spin.value())
        form.addRow(tr("Temperature:"), self.w_temp_spin)

        self.w_lang_combo = QComboBox()
        for code, name in AVAILABLE_LANGUAGES:
            self.w_lang_combo.addItem(name, code)
        lang_idx = self.w_lang_combo.findData(self._parent.lang_combo.currentData())
        if lang_idx >= 0:
            self.w_lang_combo.setCurrentIndex(lang_idx)
        form.addRow(tr("Language:"), self.w_lang_combo)
        return page

    def _build_sync_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle(tr("Sync"))
        page.setSubTitle(tr("Optional: configure KOReader device and WebDAV sync."))

        layout = QVBoxLayout(page)

        device_box = QGroupBox(tr("KOReader Device"))
        device_form = QFormLayout(device_box)
        self.w_device_edit = QLineEdit(self._parent.device_edit.text().strip())
        self.w_device_edit.setPlaceholderText("192.168.1.42  or  192.168.1.42:8763")
        device_form.addRow(tr("Device IP[:port]:"), self.w_device_edit)
        self.w_autopush_chk = QCheckBox(tr("Push results automatically after each book"))
        self.w_autopush_chk.setChecked(self._parent.autopush_chk.isChecked())
        device_form.addRow("", self.w_autopush_chk)
        layout.addWidget(device_box)

        webdav_box = QGroupBox(tr("WebDAV Cloud Sync"))
        webdav_form = QFormLayout(webdav_box)
        self.w_webdav_url_edit = QLineEdit(self._parent.webdav_url_edit.text().strip())
        webdav_form.addRow(tr("Server URL:"), self.w_webdav_url_edit)
        self.w_webdav_user_edit = QLineEdit(self._parent.webdav_user_edit.text().strip())
        webdav_form.addRow(tr("Username:"), self.w_webdav_user_edit)
        self.w_webdav_pass_edit = QLineEdit(self._parent.webdav_pass_edit.text())
        self.w_webdav_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        pass_row = QHBoxLayout()
        pass_row.addWidget(self.w_webdav_pass_edit, 1)
        pass_show = QCheckBox(tr("Show"))
        pass_show.stateChanged.connect(
            lambda state: self.w_webdav_pass_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if state else QLineEdit.EchoMode.Password
            )
        )
        pass_row.addWidget(pass_show)
        pass_row_w = QWidget()
        pass_row_w.setLayout(pass_row)
        webdav_form.addRow(tr("Password:"), pass_row_w)

        self.w_webdav_status_label = QLabel("")
        self.w_webdav_status_label.setWordWrap(True)
        webdav_form.addRow(tr("Status:"), self.w_webdav_status_label)

        test_row = QHBoxLayout()
        self.w_webdav_test_btn = QPushButton(tr("Test Connection"))
        self.w_webdav_test_btn.clicked.connect(self._wizard_test_webdav)
        test_row.addWidget(self.w_webdav_test_btn)
        self.w_webdav_browse_btn = QPushButton(tr("Choose Path"))
        self.w_webdav_browse_btn.clicked.connect(self._wizard_browse_webdav_folder)
        test_row.addWidget(self.w_webdav_browse_btn)
        test_row.addStretch(1)
        test_row_w = QWidget()
        test_row_w.setLayout(test_row)
        webdav_form.addRow("", test_row_w)

        self.w_webdav_auto_chk = QCheckBox(tr("Upload to WebDAV automatically after each book"))
        self.w_webdav_auto_chk.setChecked(self._parent.webdav_autopush_chk.isChecked())
        webdav_form.addRow("", self.w_webdav_auto_chk)
        layout.addWidget(webdav_box)

        self.w_webdav_url_edit.textChanged.connect(self._wizard_on_webdav_credentials_edited)
        self.w_webdav_user_edit.textChanged.connect(self._wizard_on_webdav_credentials_edited)
        self.w_webdav_pass_edit.textChanged.connect(self._wizard_on_webdav_credentials_edited)
        self._wizard_on_webdav_credentials_edited()

        layout.addStretch(1)
        return page

    def _build_finish_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle(tr("Review & Apply"))
        page.setSubTitle(tr("Review your choices, then click Finish to apply."))

        layout = QVBoxLayout(page)
        self.w_summary = QLabel("")
        self.w_summary.setWordWrap(True)
        self.w_summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.w_summary)
        layout.addStretch(1)
        return page

    def initializePage(self, page_id: int) -> None:  # noqa: N802 - Qt override
        super().initializePage(page_id)
        if page_id != 3:
            return

        provider = self.w_provider_combo.currentText()
        model = self.w_model_combo.currentText().strip() or tr("(not set)")
        library = self.w_calibre_edit.text().strip() or tr("(not set)")
        output = self.w_output_edit.text().strip() or tr("(default)")
        device = self.w_device_edit.text().strip() or tr("(not set)")
        webdav = self.w_webdav_url_edit.text().strip() or tr("(not set)")

        lines = [
            tr("Provider: {value}").format(value=provider),
            tr("Model: {value}").format(value=model),
            tr("Calibre Library: {value}").format(value=library),
            tr("X-Ray Output Folder: {value}").format(value=output),
            tr("Device IP[:port]: {value}").format(value=device),
            tr("Server URL: {value}").format(value=webdav),
        ]
        self.w_summary.setText("\n".join(lines))

    def _on_wizard_provider_changed(self) -> None:
        provider = self.w_provider_combo.currentData() or "openai"
        # Opening the wizard or changing providers must work offline.
        models = getattr(ai_client, f"_{provider}_models_cache", None) or []
        current = self.w_model_combo.currentText().strip()
        self.w_model_combo.blockSignals(True)
        self.w_model_combo.clear()
        self.w_model_combo.addItems(models)
        self.w_model_combo.setCurrentText(current or self._parent.model_combo.currentText())
        self.w_model_combo.blockSignals(False)

        env_var = _PROVIDER_KEY_MAPPING.get(provider, "")
        needs_key = bool(env_var)
        is_compatible = provider in ("openai", "antigravity")
        base_env_var = (
            "ANTIGRAVITY_API_BASE" if provider == "antigravity" else "XRAY_API_BASE"
        )
        self.w_base_url_label.setVisible(is_compatible)
        self.w_base_url_edit.setVisible(is_compatible)
        if is_compatible:
            self.w_base_url_edit.setPlaceholderText(
                "http://127.0.0.1:8045/v1"
                if provider == "antigravity"
                else "http://localhost:8080/v1"
            )
            existing = self._parent._key_edits.get(base_env_var)
            self.w_base_url_edit.setText(existing.text().strip() if existing else "")
        self.w_api_key_label.setVisible(needs_key)
        self.w_api_key_edit.setVisible(needs_key)
        self.w_show_key.setVisible(needs_key)
        if needs_key and env_var in self._parent._key_edits:
            self.w_api_key_edit.setText(self._parent._key_edits[env_var].text().strip())
            self.w_provider_hint.setText(
                tr("OpenAI-compatible endpoints may work without an API key.")
                if provider == "openai" else tr("Set the API key for this provider.")
            )
        else:
            self.w_api_key_edit.clear()
            self.w_provider_hint.setText(tr("Login with GitHub Copilot, then refresh models."))
        is_gemini = provider == "gemini"
        self.w_gemini_batch_chk.setVisible(is_gemini)
        if is_gemini and hasattr(self._parent, "gemini_batch_chk"):
            self.w_gemini_batch_chk.setChecked(self._parent.gemini_batch_chk.isChecked())

    def _wizard_refresh_models(self) -> None:
        provider = self.w_provider_combo.currentData() or "openai"
        if provider in ("openai", "antigravity"):
            base_env_var = (
                "ANTIGRAVITY_API_BASE" if provider == "antigravity" else "XRAY_API_BASE"
            )
            if base_env_var in self._parent._key_edits:
                self._parent._key_edits[base_env_var].setText(
                    self.w_base_url_edit.text().strip()
                )
        env_var = _PROVIDER_KEY_MAPPING.get(provider, "")
        if env_var and env_var in self._parent._key_edits:
            self._parent._key_edits[env_var].setText(self.w_api_key_edit.text().strip())
        self._parent._apply_config()
        reset_model_caches()
        fetch_models_for(provider)
        self._on_wizard_provider_changed()

    def _wizard_auto_detect_calibre(self) -> None:
        found = calibre_browser.find_calibre_libraries()
        if not found:
            QMessageBox.information(
                self,
                tr("No Calibre Library Found"),
                tr("Could not find a Calibre library in common locations.\nUse Browse… to select it manually."),
            )
            return
        if len(found) == 1:
            self.w_calibre_edit.setText(found[0])
            return
        item, ok = QInputDialog.getItem(
            self,
            tr("Select Calibre Library"),
            tr("Multiple Calibre libraries found. Select one:"),
            found,
            0,
            False,
        )
        if ok and item:
            self.w_calibre_edit.setText(item)

    def _wizard_browse_calibre(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, tr("Select Calibre Library"), self.w_calibre_edit.text() or _SCRIPT_DIR
        )
        if d:
            self.w_calibre_edit.setText(d)

    def _wizard_browse_output(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self,
            tr("Select X-Ray Output Folder"),
            self.w_output_edit.text() or get_xray_base_dir(),
        )
        if d:
            self.w_output_edit.setText(d)

    def _wizard_webdav_config(self) -> webdav_sync.WebDavConfig:
        """Build a WebDavConfig from the wizard Sync-page fields."""
        return webdav_sync.WebDavConfig(
            base_url=self.w_webdav_url_edit.text().strip(),
            username=self.w_webdav_user_edit.text().strip(),
            password=self.w_webdav_pass_edit.text(),
        )

    def _wizard_on_webdav_credentials_edited(self) -> None:
        """Reset wizard WebDAV login state whenever URL/user/password changes."""
        self._webdav_authenticated = False
        self.w_webdav_status_label.setText(tr("Not configured."))

    def _wizard_test_webdav(self) -> None:
        """Test WebDAV credentials and unlock folder browsing on success."""
        cfg = self._wizard_webdav_config()
        if not cfg.is_configured():
            self.w_webdav_status_label.setText(tr("Enter a WebDAV server URL first."))
            return
        self.w_webdav_status_label.setText(tr("Testing…"))
        QApplication.processEvents()
        ok, msg = webdav_sync.test_connection(cfg)
        self._webdav_authenticated = ok
        self.w_webdav_status_label.setText(("✓ " if ok else "✗ ") + msg)

    def _wizard_browse_webdav_folder(self) -> None:
        """Open the WebDAV folder browser for the wizard URL/credential fields."""
        cfg = self._wizard_webdav_config()
        if not cfg.is_configured():
            QMessageBox.information(
                self,
                tr("Browse WebDAV Folders"),
                tr("Enter a WebDAV server URL and credentials before browsing."),
            )
            return
        dlg = WebDavFolderDialog(cfg, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.w_webdav_url_edit.setText(dlg.selected_url())

    def apply_to_parent(self) -> bool:
        provider = self.w_provider_combo.currentData() or "openai"
        model = self.w_model_combo.currentText().strip()
        provider_idx = self._parent.provider_combo.findData(provider)
        if provider_idx >= 0:
            self._parent.provider_combo.setCurrentIndex(provider_idx)
        self._parent.model_combo.setCurrentText(model)

        rows = self._parent._chain_rows()
        if rows:
            rows[0].provider = provider
            rows[0].model = model
            self._parent._populate_chain_table(
                RetryChain(entries=rows, options=self._parent._chain_options_from_ui())
            )
        else:
            self._parent._chain_add_row(provider=provider, model=model, lazy=True)

        env_var = _PROVIDER_KEY_MAPPING.get(provider, "")
        if provider in ("openai", "antigravity"):
            base_env_var = (
                "ANTIGRAVITY_API_BASE" if provider == "antigravity" else "XRAY_API_BASE"
            )
            if base_env_var in self._parent._key_edits:
                self._parent._key_edits[base_env_var].setText(
                    self.w_base_url_edit.text().strip()
                )
        if env_var and env_var in self._parent._key_edits:
            self._parent._key_edits[env_var].setText(self.w_api_key_edit.text().strip())
        if provider == "gemini" and hasattr(self._parent, "gemini_batch_chk"):
            self._parent.gemini_batch_chk.setChecked(self.w_gemini_batch_chk.isChecked())

        self._parent.calibre_edit.setText(self.w_calibre_edit.text().strip())
        self._parent.xray_output_edit.setText(self.w_output_edit.text().strip())
        self._parent.temp_spin.setValue(self.w_temp_spin.value())

        lang = self.w_lang_combo.currentData()
        lang_idx = self._parent.lang_combo.findData(lang)
        if lang_idx >= 0:
            self._parent.lang_combo.blockSignals(True)
            self._parent.lang_combo.setCurrentIndex(lang_idx)
            self._parent.lang_combo.blockSignals(False)
            self._parent._prefs["gui_lang"] = lang

        self._parent.device_edit.setText(self.w_device_edit.text().strip())
        self._parent.autopush_chk.setChecked(self.w_autopush_chk.isChecked())
        self._parent.webdav_url_edit.setText(self.w_webdav_url_edit.text().strip())
        self._parent.webdav_user_edit.setText(self.w_webdav_user_edit.text().strip())
        self._parent.webdav_pass_edit.setText(self.w_webdav_pass_edit.text())
        self._parent.webdav_autopush_chk.setChecked(self.w_webdav_auto_chk.isChecked())

        self._parent._prefs["setup_wizard_launched"] = True
        self._parent._prefs["setup_wizard_seen"] = True
        saved = self._parent._apply_config()
        self._parent._refresh_setup_wizard_menu_action()
        return saved


# =============================================================================
# Cost Summary (LiteLLM price catalog)
# =============================================================================

LITELLM_PRICES_URL = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main"
    "/model_prices_and_context_window.json"
)

# Maps our provider IDs → the prefixes LiteLLM uses in its catalog.
_LITELLM_PROVIDER_PREFIXES: dict[str, list[str]] = {
    "openai":   ["", "openai/"],
    "copilot":  ["github_copilot/", "copilot/", ""],
    "claude":   ["", "anthropic/", "claude/"],
    "groq":     ["groq/", ""],
    "gemini":   ["gemini/", "vertex_ai/gemini/", ""],
    "deepseek": ["deepseek/", ""],
}


def _lookup_litellm_price(
    catalog: dict, provider: str, model: str
) -> tuple[float, float] | None:
    """Return (input_cost_per_token, output_cost_per_token) or None."""
    # Google API returns model IDs with a "models/" prefix; LiteLLM omits it.
    if provider == "gemini" and model.startswith("models/"):
        model = model[len("models/"):]
    prefixes = _LITELLM_PROVIDER_PREFIXES.get(provider, ["", f"{provider}/"])
    for prefix in prefixes:
        entry = catalog.get(f"{prefix}{model}")
        if entry and isinstance(entry, dict):
            inp = float(entry.get("input_cost_per_token") or 0)
            out = float(entry.get("output_cost_per_token") or 0)
            return inp, out
    return None


class _PriceFetcher(QObject):
    """Fetches the LiteLLM model-price catalog in a background thread."""

    done = pyqtSignal(dict, str)  # price catalog dict (or {} on failure), last-modified date

    def run(self) -> None:
        try:
            import urllib.request

            with urllib.request.urlopen(LITELLM_PRICES_URL, timeout=10) as resp:
                last_modified = resp.headers.get("Last-Modified", "")
                data = json.loads(resp.read().decode("utf-8"))
            self.done.emit(data, last_modified)
        except Exception:  # noqa: BLE001
            self.done.emit({}, "")


class CostSummaryDialog(QDialog):
    """Shows per-model token usage and estimated cost after a batch run.

    Prices are fetched asynchronously from the LiteLLM community catalog
    (https://github.com/BerriAI/litellm) so the dialog appears immediately
    with token counts and fills in the cost column once the data arrives.
    """

    def __init__(
        self,
        usage: dict[str, dict[str, int]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Batch Complete – Token Usage & Cost"))
        self.setMinimumWidth(820)
        self.resize(860, 420)
        self._usage = usage  # {provider/model: {prompt: int, completion: int}}
        self._fetch_thread: QThread | None = None
        self._fetcher: _PriceFetcher | None = None

        layout = QVBoxLayout(self)

        hdr = QLabel(tr("Processing complete. Token usage summary:"))
        layout.addWidget(hdr)

        # Sort rows: provider first, then model name.
        self._rows: list[tuple[str, str, dict[str, int]]] = []
        for key, counts in sorted(usage.items()):
            prov, _, mdl = key.partition("/")
            if not mdl:
                mdl, prov = prov, "openai"
            self._rows.append((prov, mdl, counts))

        self._table = QTableWidget(len(self._rows), 6)
        self._table.setIconSize(QSize(_PROVIDER_ICON_SIZE, _PROVIDER_ICON_SIZE))
        self._table.setHorizontalHeaderLabels([
            tr("Provider"),
            tr("Model"),
            tr("Prompt Tokens"),
            tr("Completion Tokens"),
            tr("Total Chars"),
            tr("Est. Cost (USD)"),
        ])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(provider_row_height())
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        hh = self._table.horizontalHeader()
        hh.setMinimumSectionSize(110)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        tab_font = QFont("Consolas", 9)
        for r, (prov, mdl, counts) in enumerate(self._rows):
            self._table.setItem(r, 0, provider_table_item(prov))
            self._table.setItem(r, 1, QTableWidgetItem(mdl))
            for c_idx, val in [
                (2, f"{counts['prompt']:,}"),
                (3, f"{counts['completion']:,}"),
                (4, f"{counts.get('chars', 0):,}" if counts.get("chars", 0) else "—"),
                (5, "…"),
            ]:
                it = QTableWidgetItem(val)
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it.setFont(tab_font)
                self._table.setItem(r, c_idx, it)

        layout.addWidget(self._table)

        self._status_label = QLabel(tr("Fetching prices from LiteLLM catalog…"))
        self._status_label.setProperty("class", "caption")
        self._status_label.setOpenExternalLinks(True)
        self._status_label.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self._status_label)

        self._total_label = QLabel("")
        self._total_label.setProperty("class", "bold")
        layout.addWidget(self._total_label)

        self._pricing_note_label = QLabel("")
        self._pricing_note_label.setProperty("class", "caption")
        self._pricing_note_label.setWordWrap(True)
        layout.addWidget(self._pricing_note_label)

        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        ok_btn = btn_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setProperty("role", "filled")
        btn_box.accepted.connect(self.accept)
        layout.addWidget(btn_box)

        self._start_fetch()

    # ------------------------------------------------------------------ fetch

    def _start_fetch(self) -> None:
        self._fetch_thread = QThread()
        self._fetcher = _PriceFetcher()
        self._fetcher.moveToThread(self._fetch_thread)
        self._fetch_thread.started.connect(self._fetcher.run)
        self._fetcher.done.connect(self._on_prices_loaded)
        self._fetcher.done.connect(self._fetch_thread.quit)
        self._fetch_thread.finished.connect(self._cleanup_fetch_thread)
        self._fetch_thread.start()

    def _cleanup_fetch_thread(self) -> None:
        if self._fetch_thread is not None:
            self._fetch_thread.wait()
        self._fetch_thread = None
        self._fetcher = None

    def closeEvent(self, event: Any) -> None:  # type: ignore[override]
        if self._fetch_thread and self._fetch_thread.isRunning():
            self._fetch_thread.quit()
            self._fetch_thread.wait()
        super().closeEvent(event)

    # ---------------------------------------------------------------- pricing

    def _on_prices_loaded(self, catalog: dict, last_modified: str) -> None:
        now_bj = datetime.now(timezone.utc).astimezone(_BEIJING_TZ)
        deepseek_peak = deepseek_peak_pricing_active(now_bj)
        has_deepseek = any(prov == "deepseek" for prov, _mdl, _counts in self._rows)

        if not catalog:
            self._status_label.setText(
                tr("Could not fetch prices (offline?). Token counts are still accurate.")
            )
            for r in range(self._table.rowCount()):
                self._table.item(r, 5).setText(tr("N/A"))
            if has_deepseek:
                mode = tr("Peak x2") if deepseek_peak else tr("Off-peak x1")
                self._pricing_note_label.setText(
                    tr("DeepSeek pricing mode applied: {mode} (Beijing {time}).").format(
                        mode=mode,
                        time=now_bj.strftime("%H:%M"),
                    )
                )
            else:
                self._pricing_note_label.setText("")
            return

        total_cost = 0.0
        any_known = False
        for r, (prov, mdl, counts) in enumerate(self._rows):
            price = _lookup_litellm_price(catalog, prov, mdl)
            if price:
                inp_rate, out_rate = price
                multiplier = 2.0 if (prov == "deepseek" and deepseek_peak) else 1.0
                cost = (counts["prompt"] * inp_rate + counts["completion"] * out_rate) * multiplier
                total_cost += cost
                any_known = True
                self._table.item(r, 5).setText(f"${cost:.6f}")  # noqa: i18n
                if prov == "deepseek":
                    mode = tr("Peak x2") if deepseek_peak else tr("Off-peak x1")
                    self._table.item(r, 5).setToolTip(
                        tr("DeepSeek pricing mode applied: {mode} (Beijing {time}).").format(
                            mode=mode,
                            time=now_bj.strftime("%H:%M"),
                        )
                    )
            else:
                self._table.item(r, 5).setText(tr("unknown"))

        date_str = ""
        if last_modified:
            try:
                from email.utils import parsedate_to_datetime
                dt = parsedate_to_datetime(last_modified)
                date_str = tr(", updated {date}").format(date=dt.strftime('%Y-%m-%d'))
            except Exception:  # noqa: BLE001
                pass
        catalog_url = "https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json"
        self._status_label.setText(
            tr('Prices sourced from <a href="{url}">LiteLLM community catalog</a>{date}').format(
                url=catalog_url, date=date_str
            )
        )
        if any_known:
            self._total_label.setText(
                tr("Total estimated cost: ${cost}").format(
                    cost=f"{total_cost:.4f}"
                )
            )
        if has_deepseek:
            mode = tr("Peak x2") if deepseek_peak else tr("Off-peak x1")
            self._pricing_note_label.setText(
                tr("DeepSeek pricing mode applied: {mode} (Beijing {time}).").format(
                    mode=mode,
                    time=now_bj.strftime("%H:%M"),
                )
            )
        else:
            self._pricing_note_label.setText("")


# =============================================================================
# Chain info label (lazy tooltip on the Generate button)
# =============================================================================


class _ChainInfoLabel(QLabel):
    """Small 'ⓘ' label that refreshes its tooltip from a callback on hover."""

    def __init__(self, tooltip_fn, parent=None) -> None:
        super().__init__("ⓘ", parent)
        self._tooltip_fn = tooltip_fn
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("role", "info")

    def event(self, e: QEvent) -> bool:  # type: ignore[override]
        if e.type() == QEvent.Type.ToolTip:
            self.setToolTip(self._tooltip_fn())
        return super().event(e)


class _AdaptiveStackedWidget(QStackedWidget):
    """Stacked widget whose size hint dynamically matches its current widget."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(self._on_page_changed)

    def _on_page_changed(self, idx: int) -> None:
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        cw = self.currentWidget()
        if cw is not None:
            return cw.sizeHint()
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cw = self.currentWidget()
        if cw is not None:
            return cw.minimumSizeHint()
        return super().minimumSizeHint()


# =============================================================================
# Main Window
# =============================================================================


class MainWindow(QMainWindow):
    def __init__(self, headless: bool = False) -> None:
        super().__init__()
        # Headless runs (``--generate``) load the same saved settings into the
        # same widgets, but print instead of showing dialogs and skip startup chores.
        self._headless = headless
        self._close_after_stop = False
        self._failed_books = 0
        self._prefs: dict[str, Any] = calibre_browser._load_preferences()

        # Activate the UI language before any widgets/strings are created.
        import gui_i18n
        gui_i18n.set_language(self._prefs.get("gui_lang"))

        self._is_dark: bool = bool(self._prefs.get("is_dark", False))
        app = QApplication.instance()
        if app is not None:
            md3_theme.apply_theme(app, self._is_dark)

        self.setWindowTitle(tr("X-Ray Generator"))
        self.resize(1100, 760)
        # Allow shrinking on short screens; tabs scroll their own content.
        self.setMinimumSize(760, 420)

        # Thread/worker references (kept alive to avoid GC).
        self._proc_thread: QThread | None = None
        self._proc_worker: ProcessWorker | None = None
        self._model_thread: QThread | None = None
        self._model_worker: ModelFetchWorker | None = None
        self._copilot_login_thread: QThread | None = None
        self._copilot_login_worker: CopilotLoginWorker | None = None
        self._balance_thread: QThread | None = None
        self._balance_worker: ProviderBalanceWorker | None = None
        self._active_balance_btn: QPushButton | None = None
        self._scan_thread: QThread | None = None
        self._scan_worker: ScanWorker | None = None
        self._webdav_thread: QThread | None = None
        self._webdav_worker: QObject | None = None
        self._price_thread: QThread | None = None
        self._price_fetcher: _PriceFetcher | None = None
        self._price_catalog: dict = {}
        self._chain_model_thread: QThread | None = None
        self._chain_model_worker: _ChainModelRefreshWorker | None = None
        self._deepseek_peak_timer: QTimer | None = None
        self._copilot_auth_timer: QTimer | None = None
        self._webdav_authenticated = False
        self._wizard_menu_action: QAction | None = None
        self._xray_shortcut_action: QAction | None = None

        self._key_edits: dict[str, QLineEdit] = {}
        self._extra_books: list[str] = []  # non-Calibre EPUBs added manually

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(self._build_config_tab(), tr("Configuration"))
        self.tabs.addTab(self._build_books_tab(), tr("Books"))
        self.tabs.addTab(self._build_progress_tab(), tr("Progress"))
        self.tabs.addTab(self._build_sync_tab(), tr("Sync"))
        self.tabs.addTab(self._build_results_tab(), tr("Results"))

        self._build_menu()
        self.statusBar().showMessage(tr("Ready"))

        self._load_prefs_into_ui()
        self.webdav_auto_refresh_chk.toggled.connect(self._on_webdav_auto_refresh_toggled)
        self._on_provider_changed()
        self._refresh_copilot_auth_ui()

        # Keep DeepSeek peak/off-peak badge in sync with current Beijing time.
        self._deepseek_peak_timer = QTimer(self)
        self._deepseek_peak_timer.setInterval(60_000)
        self._deepseek_peak_timer.timeout.connect(self._refresh_deepseek_pricing_ui)
        self._deepseek_peak_timer.start()

        self._copilot_auth_timer = QTimer(self)
        self._copilot_auth_timer.setInterval(60_000)
        self._copilot_auth_timer.timeout.connect(self._refresh_copilot_auth_ui)
        self._copilot_auth_timer.start()

        # Defer slow init (model fetches, filesystem scan, wizard) until after
        # the window is visible so startup feels instant.
        if not headless:
            QTimer.singleShot(0, self._deferred_init)

    # ------------------------------------------------------------------ menu
    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu(tr("&File"))
        act_env_load = QAction(tr("Load settings from .env"), self)
        act_env_load.triggered.connect(self._load_env)
        act_env_save = QAction(tr("Save settings to .env"), self)
        act_env_save.triggered.connect(self._apply_config)
        act_quit = QAction(tr("Quit"), self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_env_load)
        file_menu.addAction(act_env_save)
        file_menu.addSeparator()
        file_menu.addAction(act_quit)

        view_menu = self.menuBar().addMenu(tr("&View"))
        theme_menu = view_menu.addMenu(tr("Theme"))
        self._act_theme_light = QAction(tr("Light Mode"), self)
        self._act_theme_light.setCheckable(True)
        self._act_theme_light.setChecked(not self._is_dark)
        self._act_theme_light.triggered.connect(lambda: self._set_theme(False))
        self._act_theme_dark = QAction(tr("Dark Mode"), self)
        self._act_theme_dark.setCheckable(True)
        self._act_theme_dark.setChecked(self._is_dark)
        self._act_theme_dark.triggered.connect(lambda: self._set_theme(True))
        theme_menu.addAction(self._act_theme_light)
        theme_menu.addAction(self._act_theme_dark)

        self._wizard_menu_action = self.menuBar().addAction("")
        self._wizard_menu_action.triggered.connect(self._open_setup_wizard)
        self._refresh_setup_wizard_menu_action()

        self._xray_shortcut_action = self.menuBar().addAction(
            tr("Create Desktop Shortcut")
        )
        self._xray_shortcut_action.triggered.connect(self._create_desktop_shortcut)

    def _set_theme(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self._prefs["is_dark"] = is_dark
        self._apply_config()
        if hasattr(self, "_act_theme_light"):
            self._act_theme_light.setChecked(not is_dark)
        if hasattr(self, "_act_theme_dark"):
            self._act_theme_dark.setChecked(is_dark)
        app = QApplication.instance()
        if app is not None:
            md3_theme.apply_theme(app, is_dark)
        self._populate_table()

    # ------------------------------------------------------------ config tab
    def _add_key_row(
        self, form: QFormLayout, env_var: str, label: str, is_secret: bool
    ) -> None:
        """Add one key/endpoint line-edit row to a form, tracking it for save."""
        edit = QLineEdit()
        val = os.environ.get(env_var, "")
        if not val and hasattr(self, "_prefs"):
            val = self._prefs.get("api_keys", {}).get(env_var, "")
        edit.setText(val)
        edit.setAccessibleName(tr(label))
        self._key_edits[env_var] = edit
        if is_secret:
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(edit, 1)
            show = QCheckBox(tr("Show"))
            show.setAccessibleName(tr("Show {field}").format(field=tr(label)))
            show.stateChanged.connect(
                lambda state, e=edit: e.setEchoMode(
                    QLineEdit.EchoMode.Normal if state else QLineEdit.EchoMode.Password
                )
            )
            row.addWidget(show)
            rw = QWidget()
            rw.setLayout(row)
            form.addRow(f"{tr(label)}:", rw)
        else:
            form.addRow(f"{tr(label)}:", edit)

    def _on_config_category_changed(self, idx: int) -> None:
        self._config_stack.setCurrentIndex(idx)
        self._config_stack.updateGeometry()
        if hasattr(self, "_config_scroll"):
            self._config_scroll.verticalScrollBar().setValue(0)

    def _set_config_category(self, idx: int) -> None:
        btn = self._config_cat_group.button(idx)
        if btn is not None:
            btn.setChecked(True)
            self._on_config_category_changed(idx)

    def _open_sync_settings(self) -> None:
        self.tabs.setCurrentIndex(0)
        self._set_config_category(3)

    def _build_page_models_chain(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(2)
        layout.addWidget(self._build_chain_box())
        layout.addStretch(1)
        return page

    def _build_page_credentials(self) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(8, 4, 8, 4)
        page_layout.setSpacing(4)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(8)

        left_v = QVBoxLayout()
        left_v.setContentsMargins(0, 0, 0, 0)
        left_v.setSpacing(6)

        # Cloud provider API keys
        keys_box = QGroupBox(tr("Cloud Provider API Keys"))
        keys_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        keys_form = QFormLayout(keys_box)
        keys_form.setContentsMargins(8, 4, 8, 4)
        keys_form.setVerticalSpacing(4)
        keys_form.setHorizontalSpacing(8)
        for env_var, _attr, label, is_secret in CLOUD_KEY_FIELDS:
            self._add_key_row(keys_form, env_var, label, is_secret)
        left_v.addWidget(keys_box)

        # GitHub Copilot
        copilot_box = QGroupBox(tr("GitHub Copilot"))
        copilot_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        copilot_layout = QHBoxLayout(copilot_box)
        copilot_layout.setContentsMargins(8, 4, 8, 4)
        self.copilot_status_label = QLabel("")
        self.copilot_status_label.setWordWrap(True)
        self.copilot_login_btn = QPushButton(tr("Login with GitHub"))
        self.copilot_login_btn.setProperty("role", "tonal")
        self.copilot_login_btn.clicked.connect(self._login_copilot)
        copilot_layout.addWidget(self.copilot_status_label, 1)
        copilot_layout.addWidget(self.copilot_login_btn)
        left_v.addWidget(copilot_box)
        left_v.addStretch(1)

        right_v = QVBoxLayout()
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(6)

        # OpenAI-compatible endpoint
        oai_box = QGroupBox(tr("OpenAI-compatible Endpoint"))
        oai_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        oai_form = QFormLayout(oai_box)
        oai_form.setContentsMargins(8, 4, 8, 4)
        oai_form.setVerticalSpacing(4)
        oai_form.setHorizontalSpacing(8)
        for env_var, _attr, label, is_secret in OPENAI_FIELDS:
            self._add_key_row(oai_form, env_var, label, is_secret)
        self._headers_edit = QPlainTextEdit()
        self._headers_edit.setPlaceholderText(
            tr("One per line: Header-Name: value   (or a JSON object)")
        )
        self._headers_edit.setPlainText(os.environ.get("XRAY_API_HEADERS", ""))
        self._headers_edit.setFixedHeight(60)
        oai_form.addRow(f"{tr('Custom Headers')}:", self._headers_edit)
        right_v.addWidget(oai_box)

        # Antigravity-Manager reverse proxy
        antigravity_box = QGroupBox(tr("Antigravity"))
        antigravity_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        antigravity_form = QFormLayout(antigravity_box)
        antigravity_form.setContentsMargins(8, 4, 8, 4)
        antigravity_form.setVerticalSpacing(4)
        antigravity_form.setHorizontalSpacing(8)
        for env_var, _attr, label, is_secret in ANTIGRAVITY_FIELDS:
            self._add_key_row(antigravity_form, env_var, label, is_secret)
        if not self._key_edits["ANTIGRAVITY_API_BASE"].text().strip():
            self._key_edits["ANTIGRAVITY_API_BASE"].setText(
                ai_client.ANTIGRAVITY_API_BASE
            )
        right_v.addWidget(antigravity_box)
        right_v.addStretch(1)

        cols.addLayout(left_v, 1)
        cols.addLayout(right_v, 1)
        page_layout.addLayout(cols)
        page_layout.addStretch(1)
        return page

    def _build_page_performance(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)
        layout.addWidget(self._build_limits_box())
        layout.addStretch(1)
        return page

    def _build_page_sync_settings(self) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(8, 6, 8, 6)
        page_layout.setSpacing(6)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(8)

        left_v = QVBoxLayout()
        left_v.setContentsMargins(0, 0, 0, 0)
        left_v.setSpacing(6)

        # KOReader Device
        box = QGroupBox(tr("KOReader Device"))
        form = QFormLayout(box)
        form.setContentsMargins(8, 6, 8, 6)
        form.setSpacing(4)
        self.device_edit = QLineEdit()
        self.device_edit.setPlaceholderText("192.168.1.42  or  192.168.1.42:8763")
        test_btn = QPushButton(tr("Test Connection"))
        test_btn.setProperty("role", "tonal")
        test_btn.clicked.connect(self._test_device)
        row = QHBoxLayout()
        row.addWidget(self.device_edit, 1)
        row.addWidget(test_btn)
        rw = QWidget()
        rw.setLayout(row)
        form.addRow(tr("Device IP[:port]:"), rw)

        self.autopush_chk = QCheckBox(tr("Push results automatically after each book"))
        form.addRow("", self.autopush_chk)

        self.device_config_status = QLabel(
            tr("On KOReader: X-Ray menu → Cloud Sync → Receive from PC")
        )
        self.device_config_status.setWordWrap(True)
        form.addRow(tr("Status:"), self.device_config_status)
        left_v.addWidget(box)
        left_v.addStretch(1)

        right_v = QVBoxLayout()
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(6)

        # WebDAV Cloud Sync
        wd_box = QGroupBox(tr("WebDAV Cloud Sync"))
        wd = QVBoxLayout(wd_box)
        wd.setContentsMargins(8, 6, 8, 6)
        wd.setSpacing(4)

        wd_form = QFormLayout()
        wd_form.setSpacing(4)
        self.webdav_url_edit = QLineEdit()
        self.webdav_url_edit.setPlaceholderText(
            "https://dav.example.com/remote.php/dav/files/USER/koreader/xray"
        )
        wd_form.addRow(tr("Server URL:"), self.webdav_url_edit)

        self.webdav_user_edit = QLineEdit()
        wd_form.addRow(tr("Username:"), self.webdav_user_edit)

        self.webdav_pass_edit = QLineEdit()
        self.webdav_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        pass_row = QHBoxLayout()
        pass_row.addWidget(self.webdav_pass_edit, 1)
        pass_show = QCheckBox(tr("Show"))
        pass_show.stateChanged.connect(
            lambda state: self.webdav_pass_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if state else QLineEdit.EchoMode.Password
            )
        )
        pass_row.addWidget(pass_show)
        pass_row_w = QWidget()
        pass_row_w.setLayout(pass_row)
        wd_form.addRow(tr("Password:"), pass_row_w)

        self.webdav_status_label = QLabel(tr("Not configured."))
        self.webdav_status_label.setWordWrap(True)
        wd_form.addRow(tr("Status:"), self.webdav_status_label)

        self.webdav_url_edit.textChanged.connect(self._on_webdav_credentials_edited)
        self.webdav_user_edit.textChanged.connect(self._on_webdav_credentials_edited)
        self.webdav_pass_edit.textChanged.connect(self._on_webdav_credentials_edited)
        self._on_webdav_credentials_edited()
        wd.addLayout(wd_form)

        hint = QLabel(
            tr(
                "Point KOReader and this app at the same WebDAV folder so "
                "X-Ray data syncs both ways."
            )
        )
        hint.setWordWrap(True)
        hint.setProperty("class", "hint")
        wd.addWidget(hint)

        wd_btns = QHBoxLayout()
        wd_test_btn = QPushButton(tr("Test Connection"))
        wd_test_btn.setProperty("role", "tonal")
        wd_test_btn.clicked.connect(self._test_webdav)
        wd_btns.addWidget(wd_test_btn)
        self.webdav_browse_btn = QPushButton(tr("Choose Path"))
        self.webdav_browse_btn.setProperty("role", "outlined")
        self.webdav_browse_btn.clicked.connect(self._browse_webdav_folder)
        wd_btns.addWidget(self.webdav_browse_btn)
        wd_btns.addStretch(1)
        wd.addLayout(wd_btns)

        self.webdav_autopush_chk = QCheckBox(
            tr("Upload to WebDAV automatically after each book")
        )
        wd.addWidget(self.webdav_autopush_chk)

        self.webdav_auto_refresh_chk = QCheckBox(
            tr("Auto-refresh WebDAV status")
        )
        self.webdav_auto_refresh_chk.setChecked(False)
        wd.addWidget(self.webdav_auto_refresh_chk)
        right_v.addWidget(wd_box)
        right_v.addStretch(1)

        cols.addLayout(left_v, 1)
        cols.addLayout(right_v, 1)
        page_layout.addLayout(cols)
        page_layout.addSpacing(8)
        page_layout.addStretch(1)
        return page

    def _build_page_general(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Calibre library
        calibre_box = QGroupBox(tr("Calibre Library"))
        calibre_form = QFormLayout(calibre_box)
        lib_row = QHBoxLayout()
        self.calibre_edit = QLineEdit(os.environ.get("CALIBRE_LIBRARY", ""))
        scan_btn = QPushButton(tr("Scan"))
        scan_btn.setProperty("role", "tonal")
        scan_btn.setToolTip(tr("Auto-detect Calibre library locations"))
        scan_btn.clicked.connect(self._auto_detect_calibre)
        browse = QPushButton(tr("Browse…"))
        browse.setProperty("role", "outlined")
        browse.clicked.connect(self._browse_calibre)
        lib_row.addWidget(self.calibre_edit, 1)
        lib_row.addWidget(scan_btn)
        lib_row.addWidget(browse)
        lib_row_w = QWidget()
        lib_row_w.setLayout(lib_row)
        calibre_form.addRow(tr("Calibre Library:"), lib_row_w)
        layout.addWidget(calibre_box)

        # Storage & options
        misc_box = QGroupBox(tr("General & Storage").replace("&", "&&"))
        misc_form = QFormLayout(misc_box)

        xray_out_row = QHBoxLayout()
        self.xray_output_edit = QLineEdit(os.environ.get("XRAY_OUTPUT_DIR", ""))
        self.xray_output_edit.setPlaceholderText(
            tr("Default: <app folder>/xray")
        )
        xray_browse = QPushButton(tr("Browse…"))
        xray_browse.setProperty("role", "outlined")
        xray_browse.clicked.connect(self._browse_xray_output)
        xray_out_row.addWidget(self.xray_output_edit, 1)
        xray_out_row.addWidget(xray_browse)
        xray_out_row_w = QWidget()
        xray_out_row_w.setLayout(xray_out_row)
        misc_form.addRow(tr("X-Ray Output Folder:"), xray_out_row_w)

        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 2.0)
        self.temp_spin.setSingleStep(0.1)
        self.temp_spin.setValue(float(getattr(ai_client, "TEMPERATURE", 0.4)))
        self.temp_spin.setMaximumWidth(120)
        misc_form.addRow(tr("Temperature:"), self.temp_spin)

        self.lang_combo = QComboBox()
        self.lang_combo.setMaximumWidth(220)
        for code, name in AVAILABLE_LANGUAGES:
            self.lang_combo.addItem(name, code)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        misc_form.addRow(tr("Language:"), self.lang_combo)
        layout.addWidget(misc_box)

        layout.addStretch(1)
        return page

    def _build_config_tab(self) -> QWidget:
        # Provider + model combos (kept alive for prefs/env/fallback compatibility)
        prov_box = QGroupBox(tr("Provider & Model").replace("&", "&&"))
        prov_form = QFormLayout(prov_box)
        self.provider_combo = QComboBox()
        populate_provider_combo(self.provider_combo)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)

        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(320)
        self.refresh_models_btn = QPushButton(tr("Refresh"))
        self.refresh_models_btn.setProperty("role", "tonal")
        self.refresh_models_btn.clicked.connect(self._refresh_models)
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_models_btn)
        model_row_w = QWidget()
        model_row_w.setLayout(model_row)

        prov_form.addRow(tr("Provider:"), self.provider_combo)
        prov_form.addRow(tr("Model:"), model_row_w)
        self.provider_hint = QLabel("")
        self.provider_hint.setStyleSheet("color: #b58900;")
        prov_form.addRow("", self.provider_hint)
        self._prov_box = prov_box

        # Category Bar
        cat_bar = QWidget()
        cat_bar.setObjectName("configCategoryBar")
        cat_layout = QHBoxLayout(cat_bar)
        cat_layout.setContentsMargins(10, 4, 10, 4)
        cat_layout.setSpacing(6)

        self._config_cat_group = QButtonGroup(self)
        self._config_cat_group.setExclusive(True)

        categories = [
            tr("AI Models & Chain"),
            tr("API Credentials"),
            tr("Performance & Limits"),
            tr("Cloud & Device Sync"),
            tr("General & Storage"),
        ]

        for i, title in enumerate(categories):
            btn = QPushButton(title.replace("&", "&&"))
            btn.setProperty("role", "category-pill")
            btn.setCheckable(True)
            if i == 0:
                btn.setChecked(True)
            self._config_cat_group.addButton(btn, i)
            cat_layout.addWidget(btn)

        cat_layout.addStretch(1)
        self._config_cat_group.idClicked.connect(self._on_config_category_changed)

        # Stack of category pages
        self._config_stack = _AdaptiveStackedWidget()
        self._config_stack.addWidget(self._build_page_models_chain())
        self._config_stack.addWidget(self._build_page_credentials())
        self._config_stack.addWidget(self._build_page_performance())
        self._config_stack.addWidget(self._build_page_sync_settings())
        self._config_stack.addWidget(self._build_page_general())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(self._config_stack)
        self._config_scroll = scroll

        # Action bar pinned at bottom
        action_bar = QWidget()
        action_bar.setObjectName("configActionBar")
        btn_row = QHBoxLayout(action_bar)
        btn_row.setContentsMargins(10, 6, 10, 6)
        btn_row.setSpacing(8)
        apply_btn = QPushButton(tr("Apply Settings"))
        apply_btn.setObjectName("apply_btn")
        apply_btn.setDefault(True)
        apply_btn.setProperty("role", "filled")
        apply_btn.clicked.connect(self._apply_config)
        load_env_btn = QPushButton(tr("Load .env"))
        load_env_btn.setProperty("role", "outlined")
        load_env_btn.clicked.connect(self._load_env)
        save_env_btn = QPushButton(tr("Save .env"))
        save_env_btn.setProperty("role", "tonal")
        save_env_btn.clicked.connect(self._apply_config)
        btn_row.addStretch(1)
        btn_row.addWidget(load_env_btn)
        btn_row.addWidget(save_env_btn)
        btn_row.addWidget(apply_btn)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(cat_bar)
        outer.addWidget(scroll, 1)
        outer.addWidget(action_bar)
        return container

    # ------------------------------------------------------------- books tab
    def _build_books_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # Single Streamlined Top Toolbar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.scan_btn = QPushButton(tr("Scan Library"))
        self.scan_btn.setObjectName("scan_btn")
        self.scan_btn.setProperty("role", "filled")
        self.scan_btn.clicked.connect(self._scan_library)

        add_btn = QPushButton(tr("Add EPUB…"))
        add_btn.setProperty("role", "tonal")
        add_btn.clicked.connect(self._add_epub)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(tr("Search books by title or author…"))
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)

        refresh_all_btn = QPushButton(tr("Refresh All"))
        refresh_all_btn.setProperty("role", "outlined")
        refresh_all_btn.clicked.connect(self._populate_table)

        # More Actions dropdown menu
        more_btn = QPushButton(tr("More Actions"))
        more_btn.setProperty("role", "outlined")
        more_menu = QMenu(more_btn)
        act_fix_toc = more_menu.addAction(tr("Fix EPUB TOC"))
        act_fix_toc.triggered.connect(self._fix_epub_toc)
        act_cleanup = more_menu.addAction(tr("Cleanup Ghost Folders"))
        act_cleanup.triggered.connect(self._cleanup_ghosts)
        more_menu.addSeparator()
        self._act_auto_refresh = more_menu.addAction(tr("Auto-refresh WebDAV status"))
        self._act_auto_refresh.setCheckable(True)
        if hasattr(self, "webdav_auto_refresh_chk"):
            self._act_auto_refresh.setChecked(self.webdav_auto_refresh_chk.isChecked())
            self._act_auto_refresh.toggled.connect(self.webdav_auto_refresh_chk.setChecked)
            self.webdav_auto_refresh_chk.toggled.connect(self._act_auto_refresh.setChecked)
        more_menu.addSeparator()
        act_sync_center = more_menu.addAction(tr("Sync Center"))
        act_sync_center.triggered.connect(lambda: self.tabs.setCurrentIndex(3))
        more_btn.setMenu(more_menu)

        top_bar.addWidget(self.scan_btn)
        top_bar.addWidget(add_btn)
        top_bar.addWidget(self.filter_edit, 1)
        top_bar.addWidget(refresh_all_btn)
        top_bar.addWidget(more_btn)
        layout.addLayout(top_bar)

        self.book_table = QTableWidget(0, 5)
        self.book_table.setHorizontalHeaderLabels(
            [tr("Title"), tr("Author"), tr("Added"), tr("Status"), tr("WebDAV")]
        )
        self.book_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.book_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.book_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.book_table.verticalHeader().setDefaultSectionSize(48)
        self.book_table.verticalHeader().setVisible(False)
        self.book_table.setShowGrid(False)
        self.book_table.setAlternatingRowColors(True)
        self.book_table.itemSelectionChanged.connect(self._update_push_button_label)
        self.book_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        header = self.book_table.horizontalHeader()
        header.setMinimumSectionSize(60)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(1, 115)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(2, 105)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(3, 125)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(4, 80)
        layout.addWidget(self.book_table, 1)

        # Separate selection from book actions so long labels fit compact windows.
        selection_bar = QHBoxLayout()
        selection_bar.setSpacing(8)
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(8)

        select_all = QPushButton(tr("Select All"))
        select_all.setProperty("role", "outlined")
        select_all.clicked.connect(self.book_table.selectAll)

        self.book_count_label = QLabel(tr("{n} books").format(n=0))
        self.book_count_label.setProperty("class", "bold")

        self.open_folder_btn = QPushButton(tr("Open Local Folder"))
        self.open_folder_btn.setProperty("role", "outlined")
        self.open_folder_btn.clicked.connect(self._open_local_folder)

        # WebDAV Cloud Actions menu button
        webdav_menu_btn = QPushButton(tr("WebDAV Cloud Actions"))
        webdav_menu_btn.setProperty("role", "tonal")
        wd_menu = QMenu(webdav_menu_btn)
        act_up = wd_menu.addAction(tr("Upload Selected to WebDAV"))
        act_up.triggered.connect(self._webdav_upload_selected)
        act_down = wd_menu.addAction(tr("Download Selected from WebDAV"))
        act_down.triggered.connect(self._webdav_download_selected)
        act_del = wd_menu.addAction(tr("Delete Selected from WebDAV"))
        act_del.triggered.connect(self._webdav_delete_selected)
        wd_menu.addSeparator()
        act_ref = wd_menu.addAction(tr("Refresh Selected"))
        act_ref.triggered.connect(self._refresh_selected_webdav_status)
        wd_menu.addSeparator()
        act_transfer = wd_menu.addAction(tr("Sync Center"))
        act_transfer.triggered.connect(lambda: self.tabs.setCurrentIndex(3))
        webdav_menu_btn.setMenu(wd_menu)

        self.delete_xray_btn = QPushButton(tr("Delete Local X-Ray"))
        self.delete_xray_btn.setObjectName("delete_xray_btn")
        self.delete_xray_btn.setProperty("role", "danger")
        self.delete_xray_btn.clicked.connect(self._delete_local_xray)

        selection_bar.addWidget(select_all)
        selection_bar.addWidget(self.book_count_label)
        selection_bar.addStretch(1)
        selection_bar.addWidget(self.open_folder_btn)
        layout.addLayout(selection_bar)

        bottom_bar.addWidget(webdav_menu_btn)
        bottom_bar.addWidget(self.delete_xray_btn)
        bottom_bar.addStretch(1)

        self.start_btn = QPushButton(tr("Generate X-Ray"))
        self.start_btn.setObjectName("start_btn")
        self.start_btn.setProperty("role", "filled")
        self.start_btn.clicked.connect(self._start_analysis)
        self._chain_info_label = _ChainInfoLabel(lambda: self._chain_tooltip_text())
        _start_w = QWidget()
        _start_l = QHBoxLayout(_start_w)
        _start_l.setContentsMargins(0, 0, 0, 0)
        _start_l.setSpacing(4)
        _start_l.addWidget(self.start_btn)
        _start_l.addWidget(self._chain_info_label)
        bottom_bar.addWidget(_start_w)

        layout.addLayout(bottom_bar)
        return w


    # ---------------------------------------------------------- progress tab
    def _build_progress_tab(self) -> QWidget:
        container = QWidget()
        scroll = QScrollArea()
        self._progress_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        w = QWidget()
        layout = QVBoxLayout(w)

        overall_box = QGroupBox(tr("Overall Progress"))
        ov = QFormLayout(overall_box)
        self.overall_bar = QProgressBar()
        self.overall_bar.setTextVisible(False)
        self.overall_label = QLabel(tr("Idle"))
        ov.addRow(tr("Batch:"), self.overall_bar)
        ov.addRow("", self.overall_label)
        # Stop button lives with the live progress it controls.
        stop_row = QHBoxLayout()
        stop_row.addStretch(1)
        self.stop_btn = QPushButton(tr("Stop"))
        self.stop_btn.setObjectName("stop_btn")
        self.stop_btn.setProperty("role", "danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_analysis)
        stop_row.addWidget(self.stop_btn)
        ov.addRow("", stop_row)
        layout.addWidget(overall_box)

        book_box = QGroupBox(tr("Current Book"))
        bk = QFormLayout(book_box)
        self.book_bar = QProgressBar()
        self.book_bar.setTextVisible(False)
        self.current_book_label = QLabel("—")
        self.chunk_label = QLabel("—")
        self.op_label = QLabel("—")
        bk.addRow(tr("Book:"), self.current_book_label)
        bk.addRow(tr("Progress:"), self.book_bar)
        bk.addRow(tr("Chunk:"), self.chunk_label)
        bk.addRow(tr("Operation:"), self.op_label)
        layout.addWidget(book_box)

        stats_box = QGroupBox(tr("Stats"))
        st = QHBoxLayout(stats_box)
        self.stat_chars = QLabel(tr("Characters: {n}").format(n=0))
        self.stat_locs = QLabel(tr("Locations: {n}").format(n=0))
        self.stat_events = QLabel(tr("Events: {n}").format(n=0))
        for lbl in (self.stat_chars, self.stat_locs, self.stat_events):
            lbl.setProperty("class", "md3-chip")
            st.addWidget(lbl)
        st.addStretch(1)
        layout.addWidget(stats_box)

        log_box = QGroupBox(tr("Log"))
        lg = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setFont(QFont("Consolas", 9))
        self.log_view.setMinimumHeight(160)
        lg.addWidget(self.log_view, 1)
        log_btns = QHBoxLayout()
        clear_btn = QPushButton(tr("Clear"))
        clear_btn.setProperty("role", "outlined")
        clear_btn.clicked.connect(self.log_view.clear)
        save_btn = QPushButton(tr("Save Log…"))
        save_btn.setProperty("role", "tonal")
        save_btn.clicked.connect(self._save_log)
        self.autoscroll_chk = QCheckBox(tr("Auto-scroll"))
        self.autoscroll_chk.setChecked(True)
        log_btns.addWidget(clear_btn)
        log_btns.addWidget(save_btn)
        log_btns.addWidget(self.autoscroll_chk)
        log_btns.addStretch(1)
        lg.addLayout(log_btns)
        layout.addWidget(log_box, 1)

        self._progress_scroll = scroll
        scroll.setWidget(w)
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        return container

    def _update_transfer_center_summaries(self) -> None:
        dev = self.device_edit.text().strip() if hasattr(self, "device_edit") else ""
        if hasattr(self, "transfer_device_target"):
            self.transfer_device_target.setText(dev or tr("(not set)"))
        wd = self.webdav_url_edit.text().strip() if hasattr(self, "webdav_url_edit") else ""
        if hasattr(self, "transfer_webdav_target"):
            self.transfer_webdav_target.setText(wd or tr("(not set)"))

    # -------------------------------------------------------------- sync tab
    def _build_sync_tab(self) -> QWidget:
        container = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        # Header / Intro Card
        hero_box = QGroupBox(tr("Sync Center"))
        hero_layout = QHBoxLayout(hero_box)
        hero_layout.setContentsMargins(10, 6, 10, 6)
        hero_info = QLabel(
            tr(
                "Point KOReader and this app at the same WebDAV folder so "
                "X-Ray data syncs both ways."
            )
        )
        hero_info.setWordWrap(True)
        hero_info.setProperty("class", "hint")
        cfg_settings_btn = QPushButton(tr("Configure Sync Settings"))
        cfg_settings_btn.setProperty("role", "tonal")
        cfg_settings_btn.clicked.connect(self._open_sync_settings)
        hero_layout.addWidget(hero_info, 1)
        hero_layout.addWidget(cfg_settings_btn)
        layout.addWidget(hero_box)

        # ------------------------------------------------------------ Device Direct Push
        dev_box = QGroupBox(tr("Device Wi-Fi Direct Push"))
        dev_form = QFormLayout(dev_box)
        dev_form.setContentsMargins(10, 6, 10, 6)
        dev_form.setSpacing(4)

        self.transfer_device_target = QLabel()
        self.transfer_device_target.setProperty("class", "bold")
        dev_form.addRow(tr("Device IP[:port]:"), self.transfer_device_target)

        self.device_status = QLabel(
            tr("On KOReader: X-Ray menu → Cloud Sync → Receive from PC")
        )
        self.device_status.setWordWrap(True)
        dev_form.addRow(tr("Status:"), self.device_status)

        dev_btn_row = QHBoxLayout()
        self.push_now_btn = QPushButton(tr("Push Selected Book to KOReader"))
        self.push_now_btn.setObjectName("push_now_btn")
        self.push_now_btn.setProperty("role", "filled")
        self.push_now_btn.clicked.connect(self._push_selected)
        dev_test_btn = QPushButton(tr("Test Connection"))
        dev_test_btn.setProperty("role", "tonal")
        dev_test_btn.clicked.connect(self._test_device)
        dev_btn_row.addWidget(self.push_now_btn)
        dev_btn_row.addWidget(dev_test_btn)
        dev_btn_row.addStretch(1)
        dev_btn_w = QWidget()
        dev_btn_w.setLayout(dev_btn_row)
        dev_form.addRow("", dev_btn_w)
        layout.addWidget(dev_box)

        # ------------------------------------------------------------ WebDAV Cloud Sync
        wd_box = QGroupBox(tr("WebDAV Cloud Storage"))
        wd_layout = QVBoxLayout(wd_box)
        wd_layout.setContentsMargins(10, 6, 10, 6)
        wd_layout.setSpacing(4)

        wd_form = QFormLayout()
        wd_form.setSpacing(4)
        self.transfer_webdav_target = QLabel()
        self.transfer_webdav_target.setProperty("class", "bold")
        wd_form.addRow(tr("Server URL:"), self.transfer_webdav_target)

        self.transfer_webdav_status = QLabel(tr("Not configured."))
        self.transfer_webdav_status.setWordWrap(True)
        wd_form.addRow(tr("Status:"), self.transfer_webdav_status)
        wd_layout.addLayout(wd_form)

        # Primary Cloud Actions
        cloud_actions_row = QHBoxLayout()
        cloud_actions_row.setSpacing(6)
        self.webdav_upload_btn = QPushButton(tr("Upload Selected to WebDAV"))
        self.webdav_upload_btn.setObjectName("webdav_upload_btn")
        self.webdav_upload_btn.setProperty("role", "filled")
        self.webdav_upload_btn.clicked.connect(self._webdav_upload_selected)

        self.webdav_download_btn = QPushButton(tr("Download Selected from WebDAV"))
        self.webdav_download_btn.setObjectName("webdav_download_btn")
        self.webdav_download_btn.setProperty("role", "tonal")
        self.webdav_download_btn.clicked.connect(self._webdav_download_selected)

        self.webdav_delete_btn = QPushButton(tr("Delete Selected from WebDAV"))
        self.webdav_delete_btn.setObjectName("webdav_delete_btn")
        self.webdav_delete_btn.setProperty("role", "danger")
        self.webdav_delete_btn.clicked.connect(self._webdav_delete_selected)

        cloud_actions_row.addWidget(self.webdav_upload_btn)
        cloud_actions_row.addWidget(self.webdav_download_btn)
        cloud_actions_row.addWidget(self.webdav_delete_btn)
        cloud_actions_row.addStretch(1)
        wd_layout.addLayout(cloud_actions_row)

        # Secondary Actions
        cloud_sec_row = QHBoxLayout()
        cloud_sec_row.setSpacing(6)
        self.webdav_refresh_btn = QPushButton(tr("Refresh Selected"))
        self.webdav_refresh_btn.setObjectName("webdav_refresh_btn")
        self.webdav_refresh_btn.setProperty("role", "outlined")
        self.webdav_refresh_btn.clicked.connect(self._refresh_selected_webdav_status)

        wd_test_btn = QPushButton(tr("Test Connection"))
        wd_test_btn.setProperty("role", "outlined")
        wd_test_btn.clicked.connect(self._test_webdav)

        transfer_browse_btn = QPushButton(tr("Choose Path"))
        transfer_browse_btn.setProperty("role", "outlined")
        transfer_browse_btn.clicked.connect(self._browse_webdav_folder)

        cloud_sec_row.addWidget(self.webdav_refresh_btn)
        cloud_sec_row.addWidget(wd_test_btn)
        cloud_sec_row.addWidget(transfer_browse_btn)
        cloud_sec_row.addStretch(1)
        wd_layout.addLayout(cloud_sec_row)

        layout.addWidget(wd_box)
        layout.addSpacing(12)
        layout.addStretch(1)

        scroll.setWidget(w)
        self._sync_scroll = scroll

        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        # Keep summaries in sync with fields
        if hasattr(self, "device_edit"):
            self.device_edit.textChanged.connect(self._update_transfer_center_summaries)
        if hasattr(self, "webdav_url_edit"):
            self.webdav_url_edit.textChanged.connect(self._update_transfer_center_summaries)
        self._update_transfer_center_summaries()

        return container

    # ----------------------------------------------------------- results tab
    def _build_results_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        top = QHBoxLayout()
        load_btn = QPushButton(tr("Open xray_data.json…"))
        load_btn.setProperty("role", "outlined")
        load_btn.clicked.connect(self._open_result_file)
        load_sel_btn = QPushButton(tr("Load Selected Book's Result"))
        load_sel_btn.setProperty("role", "filled")
        load_sel_btn.clicked.connect(self._load_selected_result)
        top.addWidget(load_btn)
        top.addWidget(load_sel_btn)
        top.addStretch(1)
        layout.addLayout(top)

        self.result_title = QLabel(tr("No result loaded."))
        self.result_title.setProperty("class", "bold")
        layout.addWidget(self.result_title)

        self.result_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels([tr("Entity"), tr("Detail")])
        self.result_tree.header().setMinimumSectionSize(36)
        self.result_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.result_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.result_tree.header().resizeSection(1, 56)
        self.result_tree.itemClicked.connect(self._on_result_item)
        self.result_splitter.addWidget(self.result_tree)
        self.result_detail = QTextEdit()
        self.result_detail.setReadOnly(True)
        self.result_splitter.addWidget(self.result_detail)
        self.result_splitter.setSizes([320, 440])
        layout.addWidget(self.result_splitter, 1)
        return w

    # =========================================== retry / fallback chain editor
    _CHAIN_COLS = (
        "Provider",
        "Model",
        "Retries",
        "Cooldown (s)",
        "Price ($/M tok)",
        "Balance API",
    )

    def _build_chain_box(self) -> QGroupBox:
        box = QGroupBox(tr("Retry / Fallback Chain"))
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 4, 8, 4)
        v.setSpacing(4)

        hint = QLabel(
            tr(
                "Models are tried top-to-bottom. Each is retried up to its "
                "retry count with the given cooldown between requests. A "
                "content-moderation refusal skips straight to the next row."
            )
        )
        hint.setWordWrap(True)
        v.addWidget(hint)

        self.chain_table = QTableWidget(0, len(self._CHAIN_COLS))
        self.chain_table.setIconSize(QSize(_PROVIDER_ICON_SIZE, _PROVIDER_ICON_SIZE))
        self.chain_table.setHorizontalHeaderLabels([tr(c) for c in self._CHAIN_COLS])
        self.chain_table.verticalHeader().setVisible(False)
        self.chain_table.verticalHeader().setDefaultSectionSize(provider_row_height())
        self.chain_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.chain_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        hh = self.chain_table.horizontalHeader()
        hh.setMinimumSectionSize(64)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(0, 146)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(2, 65)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(3, 86)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(4, 100)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(5, 92)
        # Keep overflow reachable on small screens and for chains longer than five rows.
        self.chain_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.chain_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.chain_table.setMaximumWidth(1000)
        self.chain_table.setFixedHeight(provider_row_height() * 3 + 34)
        v.addWidget(self.chain_table)

        # Defer price fetching so startup finishes instantly without network/thread overhead
        if not self._headless:
            QTimer.singleShot(600, self._start_chain_price_fetch)

        # Row controls & options.
        row_btns = QHBoxLayout()
        row_btns.setContentsMargins(0, 0, 0, 0)
        row_btns.setSpacing(4)
        add_btn = QPushButton(tr("Add Model"))
        add_btn.clicked.connect(self._open_add_model_dialog)
        add_blank_btn = QPushButton(tr("Add row"))
        add_blank_btn.clicked.connect(lambda: self._chain_add_row())
        rm_btn = QPushButton(tr("Remove"))
        rm_btn.clicked.connect(self._chain_remove_selected)
        up_btn = QPushButton(tr("↑"))
        up_btn.clicked.connect(lambda: self._chain_move(-1))
        down_btn = QPushButton(tr("↓"))
        down_btn.clicked.connect(lambda: self._chain_move(1))
        for b in (add_btn, add_blank_btn, rm_btn, up_btn, down_btn):
            row_btns.addWidget(b)
        self.chain_honor_retry_after = QCheckBox(
            tr("Honor server Retry-After header on rate limits")
        )
        self.chain_honor_retry_after.setChecked(True)
        row_btns.addStretch(1)
        v.addLayout(row_btns)
        v.addWidget(self.chain_honor_retry_after)

        # Chain-level options.
        opts_v = QVBoxLayout()
        opts_v.setContentsMargins(0, 0, 0, 0)
        opts_v.setSpacing(2)

        opt_row1 = QHBoxLayout()
        opt_row1.setContentsMargins(0, 0, 0, 0)
        opt_row1.addWidget(QLabel(tr("Max full-chain cycles:")))
        self.chain_max_cycles = QSpinBox()
        self.chain_max_cycles.setRange(1, 100)
        self.chain_max_cycles.setValue(retry_config.DEFAULT_MAX_CYCLES)
        self.chain_max_cycles.setMaximumWidth(70)
        opt_row1.addWidget(self.chain_max_cycles)
        opt_row1.addSpacing(12)
        opt_row1.addWidget(QLabel(tr("Wait between cycles (s):")))
        self.chain_inter_wait = QDoubleSpinBox()
        self.chain_inter_wait.setRange(0.0, 3600.0)
        self.chain_inter_wait.setSingleStep(1.0)
        self.chain_inter_wait.setValue(retry_config.DEFAULT_INTER_CYCLE_WAIT)
        self.chain_inter_wait.setMinimumWidth(80)
        self.chain_inter_wait.setMaximumWidth(84)
        opt_row1.addWidget(self.chain_inter_wait)
        opt_row1.addStretch(1)
        opts_v.addLayout(opt_row1)
        opt_row2 = QHBoxLayout()
        opt_row2.addWidget(QLabel(tr("When chain is exhausted:")))
        self.chain_on_exhausted = QComboBox()
        for key, label in (
            ("raise", tr("Raise error (skip this book)")),
            ("skip", tr("Skip request (empty result)")),
            ("exit", tr("Exit the program")),
        ):
            self.chain_on_exhausted.addItem(label, key)
        opt_row2.addWidget(self.chain_on_exhausted)
        opt_row2.addStretch(1)
        opts_v.addLayout(opt_row2)

        v.addLayout(opts_v)

        return box

    def _chain_add_row(
        self,
        provider: str = "openai",
        model: str = "",
        retries: int = retry_config.DEFAULT_RETRIES,
        cooldown: float = retry_config.DEFAULT_COOLDOWN,
        lazy: bool = False,
    ) -> None:
        table = self.chain_table
        r = table.rowCount()
        table.insertRow(r)

        prov_combo = QComboBox()
        populate_provider_combo(prov_combo)
        idx = prov_combo.findData(provider)
        if idx >= 0:
            prov_combo.setCurrentIndex(idx)
        prov_combo.currentIndexChanged.connect(lambda _, row=r: self._chain_on_provider_changed(row))
        table.setCellWidget(r, 0, wrap_cell_widget(prov_combo, margins=(4, 5, 4, 5)))

        model_combo = QComboBox()
        model_combo.setEditable(True)
        if not lazy:
            model_combo.addItems(fetch_models_for(provider))
        if model and model_combo.findText(model) < 0:
            model_combo.insertItem(0, model)
        model_combo.setCurrentText(model)
        if model_combo.lineEdit():
            model_combo.lineEdit().setCursorPosition(0)
            model_combo.lineEdit().home(False)
        model_combo.currentTextChanged.connect(lambda _, row=r: self._chain_refresh_cost_row(row))
        table.setCellWidget(r, 1, wrap_cell_widget(model_combo, margins=(4, 5, 4, 5)))

        retries_spin = QSpinBox()
        retries_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        retries_spin.setRange(1, 50)
        retries_spin.setValue(max(1, int(retries)))
        retries_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        table.setCellWidget(
            r,
            2,
            wrap_cell_widget(
                retries_spin,
                max_w=48,
                align=Qt.AlignmentFlag.AlignCenter,
                margins=(2, 5, 2, 5),
            ),
        )

        cooldown_spin = QDoubleSpinBox()
        cooldown_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cooldown_spin.setRange(0.0, 3600.0)
        cooldown_spin.setSingleStep(0.5)
        cooldown_spin.setValue(max(0.0, float(cooldown)))
        cooldown_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        table.setCellWidget(
            r,
            3,
            wrap_cell_widget(
                cooldown_spin,
                max_w=58,
                align=Qt.AlignmentFlag.AlignCenter,
                margins=(2, 5, 2, 5),
            ),
        )

        price_item = QTableWidgetItem("…" if not self._price_catalog else "")
        price_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        price_item.setFlags(price_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(r, 4, price_item)
        self._chain_set_balance_cell(r, provider)
        if self._price_catalog:
            self._chain_fill_cost_row(r, provider, model)
        self._update_gemini_batch_ui()
        self._update_chain_table_height()

    def _chain_set_balance_cell(self, r: int, provider: str) -> None:
        """Render the Balance API column widget based on provider support."""
        table = self.chain_table
        holder = QWidget()
        holder_layout = QHBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        if provider == "deepseek":
            btn = QPushButton(tr("Check"))
            btn.setObjectName("chain_balance_btn")
            btn.setMinimumWidth(68)
            btn.setMaximumWidth(74)
            btn.setToolTip(
                tr("Check DeepSeek user balance API.") + "\n\n" + deepseek_pricing_tooltip()
            )
            btn.clicked.connect(
                lambda _=False, b=btn: self._check_provider_balance(
                    provider="deepseek", trigger_button=b
                )
            )
            holder_layout.setContentsMargins(6, 4, 6, 4)
            holder_layout.addWidget(btn)
            table.setCellWidget(r, 5, holder)
            return

        info = QLabel("ⓘ")
        info.setToolTip(provider_balance_tooltip(provider))
        info.setStyleSheet("color: #607d8b; font-weight: bold; font-size: 13px;")
        holder_layout.addWidget(info)
        table.setCellWidget(r, 5, holder)

    def _refresh_deepseek_pricing_ui(self) -> None:
        """Refresh DeepSeek pricing badge in the chain table once per minute."""
        if not hasattr(self, "chain_table"):
            return
        if self._balance_thread is not None:
            return
        table = self.chain_table
        for r in range(table.rowCount()):
            prov_widget = unwrap_cell_widget(table.cellWidget(r, 0))
            provider = prov_widget.currentData() if prov_widget else "openai"
            if provider == "deepseek":
                self._chain_set_balance_cell(r, provider)

    def _start_chain_price_fetch(self) -> None:
        """Fetch LiteLLM prices in the background and populate cost columns."""
        if self._price_thread and self._price_thread.isRunning():
            return  # already in progress
        self._price_thread = QThread()
        self._price_fetcher = _PriceFetcher()
        self._price_fetcher.moveToThread(self._price_thread)
        self._price_thread.started.connect(self._price_fetcher.run)
        self._price_fetcher.done.connect(self._on_chain_prices_loaded)
        self._price_fetcher.done.connect(self._price_thread.quit)
        self._price_thread.finished.connect(self._cleanup_price_thread)
        self._price_thread.start()

    def _cleanup_price_thread(self) -> None:
        if self._price_thread is not None:
            self._price_thread.wait()
        self._price_thread = None
        self._price_fetcher = None

    def _on_chain_prices_loaded(self, catalog: dict, _last_modified: str) -> None:
        self._price_catalog = catalog
        self._chain_refresh_costs()

    def _chain_fill_cost_row(self, r: int, provider: str, model: str) -> None:
        price = _lookup_litellm_price(self._price_catalog, provider, model)
        table = self.chain_table
        item = table.item(r, 4)
        if item is None:
            return  # row not fully constructed yet
        if price:
            inp_per_m = price[0] * 1_000_000
            out_per_m = price[1] * 1_000_000
            if inp_per_m == 0 and out_per_m == 0:
                cost_text = "$0 / $0"
                inp_str = "$0"
                out_str = "$0"
            else:
                inp_str = f"${inp_per_m:.2f}" if inp_per_m >= 0.01 else f"${inp_per_m:.3f}"
                out_str = f"${out_per_m:.2f}" if out_per_m >= 0.01 else f"${out_per_m:.3f}"
                cost_text = f"{inp_str}/{out_str}"
            item.setText(cost_text)  # noqa: i18n
            tt = tr("Input: {inp}/M, Output: {out}/M").format(inp=inp_str, out=out_str)
            if provider == "deepseek":
                tt += "\n\n" + deepseek_pricing_tooltip()
            item.setToolTip(tt)
        else:
            item.setText("—")
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

    def _update_chain_table_height(self) -> None:
        """Dynamically size the chain table height to fit its rows without clipping or dead space."""
        if not hasattr(self, "chain_table"):
            return
        rows = max(1, min(self.chain_table.rowCount(), 5))
        header_h = self.chain_table.horizontalHeader().height() or 32
        self.chain_table.setFixedHeight(provider_row_height() * rows + header_h + 4)

    def _chain_refresh_costs(self) -> None:
        """Update cost columns for every row from the cached price catalog."""
        table = self.chain_table
        for r in range(table.rowCount()):
            self._chain_refresh_cost_row(r)

    def _chain_refresh_cost_row(self, r: int) -> None:
        table = self.chain_table
        if r < 0 or r >= table.rowCount():
            return
        prov_widget = unwrap_cell_widget(table.cellWidget(r, 0))
        provider = prov_widget.currentData() if prov_widget else "openai"
        mdl_widget = unwrap_cell_widget(table.cellWidget(r, 1))
        model = mdl_widget.currentText().strip() if mdl_widget else ""
        self._chain_fill_cost_row(r, provider, model)

    def _chain_on_provider_changed(self, r: int) -> None:
        """Repopulate the model combo for row r and refresh its cost."""
        table = self.chain_table
        if r < 0 or r >= table.rowCount():
            return
        prov_widget = unwrap_cell_widget(table.cellWidget(r, 0))
        provider = prov_widget.currentData() if prov_widget else "openai"
        mdl_widget = unwrap_cell_widget(table.cellWidget(r, 1))
        if mdl_widget:
            current = mdl_widget.currentText()
            mdl_widget.blockSignals(True)
            mdl_widget.clear()
            mdl_widget.addItems(fetch_models_for(provider))
            mdl_widget.setCurrentText(current)
            mdl_widget.blockSignals(False)
        self._chain_set_balance_cell(r, provider)
        self._chain_refresh_cost_row(r)
        self._update_gemini_batch_ui()

    def _open_add_model_dialog(self) -> None:
        """Open the provider/model picker popup and add the result to the chain."""
        dlg = _AddModelDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            provider = dlg.selected_provider()
            model = dlg.selected_model()
            # Save API key entered in the dialog back to the settings fields.
            env_var = _PROVIDER_KEY_MAPPING.get(provider, "")
            key_text = dlg.api_key_edit.text().strip()
            if env_var and key_text and env_var in self._key_edits:
                self._key_edits[env_var].setText(key_text)
            # Sync hidden combos so prefs/env-save/start-analysis fallback stays current.
            idx = self.provider_combo.findData(provider)
            if idx >= 0:
                self.provider_combo.setCurrentIndex(idx)
            self.model_combo.setEditText(model)
            self._chain_add_row(provider=provider, model=model)
            self.chain_table.selectRow(self.chain_table.rowCount() - 1)
            self._apply_config()

    def _chain_add_current(self) -> None:
        provider = self.provider_combo.currentData() or "openai"
        model = self.model_combo.currentText().strip()
        self._chain_add_row(provider=provider, model=model)
        self.chain_table.selectRow(self.chain_table.rowCount() - 1)

    def _chain_remove_selected(self) -> None:
        r = self.chain_table.currentRow()
        if r >= 0:
            self.chain_table.removeRow(r)
            self._update_gemini_batch_ui()
            self._update_chain_table_height()

    def _chain_move(self, delta: int) -> None:
        table = self.chain_table
        r = table.currentRow()
        n = table.rowCount()
        if r < 0:
            return
        target = r + delta
        if not (0 <= target < n):
            return
        rows = self._chain_rows()
        rows[r], rows[target] = rows[target], rows[r]
        self._populate_chain_table(
            RetryChain(entries=rows, options=self._chain_options_from_ui())
        )
        table.selectRow(target)

    def _chain_rows(self) -> list[RetryEntry]:
        """Read the table into a list of RetryEntry (unfiltered)."""
        entries: list[RetryEntry] = []
        table = self.chain_table
        for r in range(table.rowCount()):
            prov_widget = unwrap_cell_widget(table.cellWidget(r, 0))
            provider = prov_widget.currentData() if prov_widget else "openai"
            mdl_widget = unwrap_cell_widget(table.cellWidget(r, 1))
            model = mdl_widget.currentText().strip() if mdl_widget else ""
            retries_widget = unwrap_cell_widget(table.cellWidget(r, 2))
            retries = retries_widget.value() if retries_widget else retry_config.DEFAULT_RETRIES
            cooldown_widget = unwrap_cell_widget(table.cellWidget(r, 3))
            cooldown = cooldown_widget.value() if cooldown_widget else retry_config.DEFAULT_COOLDOWN
            entries.append(
                RetryEntry(
                    provider=provider,
                    model=model,
                    retries=int(retries),
                    cooldown=float(cooldown),
                )
            )
        return entries

    def _chain_options_from_ui(self) -> RetryChainOptions:
        return RetryChainOptions(
            max_cycles=int(self.chain_max_cycles.value()),
            inter_cycle_wait=float(self.chain_inter_wait.value()),
            on_exhausted=self.chain_on_exhausted.currentData() or "raise",
            honor_retry_after=self.chain_honor_retry_after.isChecked(),
        )

    def _chain_from_ui(self) -> RetryChain:
        """Build a validated RetryChain from the editor (drops empty rows)."""
        entries = [e for e in self._chain_rows() if e.is_valid()]
        return RetryChain(entries=entries, options=self._chain_options_from_ui())

    def _refresh_chain_model_combos_async(self) -> None:
        """Fetch model lists for every unique provider in the chain without blocking."""
        if self._chain_model_thread is not None:
            return
        provider_rows: dict[str, list[int]] = {}
        for r in range(self.chain_table.rowCount()):
            w = unwrap_cell_widget(self.chain_table.cellWidget(r, 0))
            if not w:
                continue
            p = w.currentData() or "openai"
            provider_rows.setdefault(p, []).append(r)
        if not provider_rows:
            return
        self._chain_model_rows = provider_rows
        self._chain_model_thread = QThread()
        self._chain_model_worker = _ChainModelRefreshWorker(list(provider_rows.keys()))
        self._chain_model_worker.moveToThread(self._chain_model_thread)
        self._chain_model_thread.started.connect(self._chain_model_worker.run)
        self._chain_model_worker.provider_done.connect(self._on_chain_model_refresh_done)
        self._chain_model_worker.finished.connect(self._chain_model_thread.quit)
        self._chain_model_thread.finished.connect(self._cleanup_chain_model_thread)
        self._chain_model_thread.start()

    def _on_chain_model_refresh_done(self, provider: str, models: list) -> None:
        rows = getattr(self, "_chain_model_rows", {}).get(provider, [])
        for r in rows:
            mdl_w = unwrap_cell_widget(self.chain_table.cellWidget(r, 1))
            if not mdl_w:
                continue
            current = mdl_w.currentText()
            mdl_w.blockSignals(True)
            mdl_w.clear()
            mdl_w.addItems(models)
            if current and mdl_w.findText(current) < 0:
                mdl_w.insertItem(0, current)
            mdl_w.setCurrentText(current)
            mdl_w.blockSignals(False)
            self._chain_fill_cost_row(r, provider, current)

    def _cleanup_chain_model_thread(self) -> None:
        if self._chain_model_thread is not None:
            self._chain_model_thread.wait()
        self._chain_model_thread = None
        self._chain_model_worker = None

    def _chain_tooltip_text(self) -> str:
        """Return a plain-text summary of the current model chain for the info tooltip."""
        chain = self._chain_from_ui()
        if not chain.entries:
            return tr("No models configured in the chain.")
        lines = [tr("Model chain:")]
        for i, e in enumerate(chain.entries, 1):
            lines.append(
                tr("  {i}. {provider} / {model}  (\u00d7{retries}, {cooldown:.0f}s cooldown)").format(
                    i=i, provider=e.provider, model=e.model,
                    retries=e.retries, cooldown=e.cooldown,
                )
            )
        opts = chain.options
        lines.append("")
        lines.append(tr("Max cycles: {n}").format(n=opts.max_cycles))
        if opts.inter_cycle_wait > 0:
            lines.append(
                tr("Wait between cycles: {n:.0f}s").format(n=opts.inter_cycle_wait)
            )
        if (
            hasattr(self, "gemini_batch_chk")
            and self.gemini_batch_chk.isChecked()
            and self._active_provider() == "gemini"
        ):
            lines.append("")
            lines.append(
                tr("  \u2022 Gemini Batch API: enabled (50% cost discount, async processing)")
            )
        return "\n".join(lines)

    def _populate_chain_table(self, chain: RetryChain) -> None:
        self.chain_table.setRowCount(0)
        for e in chain.entries:
            self._chain_add_row(
                provider=e.provider,
                model=e.model,
                retries=e.retries,
                cooldown=e.cooldown,
                lazy=True,
            )
        opts = chain.options
        self.chain_max_cycles.setValue(opts.max_cycles)
        self.chain_inter_wait.setValue(opts.inter_cycle_wait)
        idx = self.chain_on_exhausted.findData(opts.on_exhausted)
        if idx >= 0:
            self.chain_on_exhausted.setCurrentIndex(idx)
        self.chain_honor_retry_after.setChecked(opts.honor_retry_after)
        self._update_gemini_batch_ui()
        self._update_chain_table_height()

    # ============================================================= google gemini
    def _active_provider(self) -> str:
        if hasattr(self, "chain_table") and hasattr(self, "chain_max_cycles"):
            chain = self._chain_from_ui()
            if chain.primary is not None:
                return chain.primary.provider
        if hasattr(self, "provider_combo"):
            return self.provider_combo.currentData() or "openai"
        return "openai"

    def _build_gemini_box(self) -> QWidget:
        w = QWidget()
        w.setVisible(False)
        return w

    def _on_gemini_batch_toggled(self, checked: bool) -> None:
        ai_client.set_gemini_batch_enabled(checked)
        self._prefs["gemini_batch_api"] = checked

    def _update_gemini_batch_ui(self) -> None:
        if not hasattr(self, "gemini_batch_chk"):
            return
        is_gemini = (self._active_provider() == "gemini")
        self.gemini_batch_chk.setEnabled(is_gemini)
        if is_gemini:
            self.gemini_batch_chk.setToolTip(
                tr("Use Google Gemini Batch API for 50% cost savings.")
            )
        else:
            self.gemini_batch_chk.setToolTip(
                tr("Batch API is only supported when Google Gemini is the selected provider.")
            )

    # ================================================ performance / limits editor
    _LIMIT_COLS = ("Provider", "Max Workers", "Max Chunk Size (chars)")

    def _build_limits_box(self) -> QGroupBox:
        box = QGroupBox(tr("Concurrency & Chunk-Size Limits"))
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(4)

        box_tip = tr(
            "Per-provider limits. Max Workers = parallel chunk requests. "
            "Max Chunk Size = characters sent per request. Set either to 0 "
            "(auto) to use the built-in default (Groq auto-derives chunk "
            "size from its token-per-minute budget)."
        )
        box.setToolTip(box_tip)

        self.limits_table = QTableWidget(len(PROVIDERS), len(self._LIMIT_COLS))
        self.limits_table.setIconSize(QSize(_PROVIDER_ICON_SIZE, _PROVIDER_ICON_SIZE))
        self.limits_table.setHorizontalHeaderLabels([tr(c) for c in self._LIMIT_COLS])
        self.limits_table.setToolTip(box_tip)
        self.limits_table.verticalHeader().setVisible(False)
        self.limits_table.verticalHeader().setDefaultSectionSize(36)
        self.limits_table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        hh = self.limits_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(1, 130)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(2, 180)
        self.limits_table.setMaximumWidth(720)
        self.limits_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._limit_worker_spins: dict[str, QSpinBox] = {}
        self._limit_chunk_spins: dict[str, QSpinBox] = {}
        for row, (key, label) in enumerate(PROVIDERS):
            name_item = provider_table_item(key)
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            name_item.setData(Qt.ItemDataRole.UserRole, key)
            self.limits_table.setItem(row, 0, name_item)

            worker_spin = QSpinBox()
            worker_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            worker_spin.setRange(0, 64)
            worker_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            # value 0 = "auto": show the actual default that will be used instead
            # of a generic "auto" label.
            worker_spin.setSpecialValueText(str(ai_client.auto_max_workers(key)))
            worker_spin.setValue(0)
            self.limits_table.setCellWidget(
                row,
                1,
                wrap_cell_widget(
                    worker_spin,
                    max_w=70,
                    align=Qt.AlignmentFlag.AlignCenter,
                    margins=(4, 0, 4, 0),
                ),
            )
            self._limit_worker_spins[key] = worker_spin

            chunk_spin = QSpinBox()
            chunk_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chunk_spin.setRange(0, 200_000)
            chunk_spin.setSingleStep(1000)
            chunk_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            # value 0 = "auto": show the actual chunk size that will be used.
            # Groq derives it from the (unknown-model) TPM budget; others use the
            # global default.
            chunk_spin.setSpecialValueText(
                str(ai_client.auto_max_chunk_size(key, "__auto__" if key == "groq" else None))
            )
            chunk_spin.setValue(0)
            self.limits_table.setCellWidget(
                row,
                2,
                wrap_cell_widget(
                    chunk_spin,
                    max_w=100,
                    align=Qt.AlignmentFlag.AlignCenter,
                    margins=(4, 0, 4, 0),
                ),
            )
            self._limit_chunk_spins[key] = chunk_spin

        vh = self.limits_table.verticalHeader().defaultSectionSize()
        header_h = self.limits_table.horizontalHeader().height() or 26
        self.limits_table.setFixedHeight(vh * len(PROVIDERS) + header_h + 2)
        self.limits_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.limits_table)

        # Global consolidation batch size & Gemini Batch API
        consol_row = QHBoxLayout()
        consol_row.setContentsMargins(0, 0, 0, 0)
        consol_row.setSpacing(6)
        consol_label = QLabel(tr("Consolidation Batch Size:"))
        self.consolidation_spin = QSpinBox()
        self.consolidation_spin.setRange(0, 200)
        # value 0 = "auto": show the built-in default that will be used.
        self.consolidation_spin.setSpecialValueText(
            str(ai_client.CONSOLIDATE_BATCH_SIZE_DEFAULT)
        )
        self.consolidation_spin.setValue(0)
        self.consolidation_spin.setMaximumWidth(80)
        self.consolidation_spin.setToolTip(
            tr(
                "Number of entities (characters + locations + summary) merged "
                "into one consolidation request. Higher = fewer requests but "
                "larger payloads. 0 (auto) uses the built-in default."
            )
        )
        self.consolidation_dynamic_chk = QCheckBox(tr("Auto by model chunk size"))
        self.consolidation_dynamic_chk.setChecked(True)
        self.consolidation_dynamic_chk.toggled.connect(
            self._on_consolidation_dynamic_toggled
        )
        consol_row.addWidget(consol_label)
        consol_row.addWidget(self.consolidation_spin)
        consol_row.addWidget(self.consolidation_dynamic_chk)

        consol_row.addSpacing(16)
        self.gemini_batch_chk = QCheckBox(
            tr("Use Gemini Batch API (50% cost discount)")
        )
        self.gemini_batch_chk.toggled.connect(self._on_gemini_batch_toggled)
        consol_row.addWidget(self.gemini_batch_chk)
        self._update_gemini_batch_ui()

        consol_row.addStretch(1)
        v.addLayout(consol_row)
        return box

    def _limits_from_ui(self) -> tuple[dict[str, int], dict[str, int]]:
        """Return (max_workers, max_chunk_size) dicts, omitting 0 (=auto)."""
        workers = {
            key: spin.value()
            for key, spin in self._limit_worker_spins.items()
            if spin.value() > 0
        }
        chunk = {
            key: spin.value()
            for key, spin in self._limit_chunk_spins.items()
            if spin.value() > 0
        }
        return workers, chunk

    def _populate_limits_table(
        self, workers: dict[str, Any], chunk: dict[str, Any]
    ) -> None:
        for key, spin in self._limit_worker_spins.items():
            try:
                spin.setValue(int(workers.get(key, 0)))
            except (TypeError, ValueError):
                spin.setValue(0)
        for key, spin in self._limit_chunk_spins.items():
            try:
                spin.setValue(int(chunk.get(key, 0)))
            except (TypeError, ValueError):
                spin.setValue(0)

    def _on_consolidation_dynamic_toggled(self, enabled: bool) -> None:
        """Disable manual batch-size input when dynamic sizing is enabled."""
        self.consolidation_spin.setEnabled(not enabled)

    # ============================================================ prefs / env
    def _load_prefs_into_ui(self) -> None:
        import gui_i18n
        idx = self.lang_combo.findData(gui_i18n.get_language())
        if idx >= 0:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx)
            self.lang_combo.blockSignals(False)
        api = self._prefs.get("last_api", "openai")
        idx = self.provider_combo.findData(api)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        model = self._prefs.get("last_model", "")
        if model:
            self.model_combo.setEditText(model)
        self.device_edit.setText(self._prefs.get("device", ""))
        self.autopush_chk.setChecked(bool(self._prefs.get("auto_push", False)))
        self.webdav_url_edit.setText(self._prefs.get("webdav_url", ""))
        self.webdav_user_edit.setText(self._prefs.get("webdav_user", ""))
        self.webdav_pass_edit.setText(self._prefs.get("webdav_pass", ""))
        self.webdav_autopush_chk.setChecked(
            bool(self._prefs.get("webdav_auto_push", False))
        )
        self.webdav_auto_refresh_chk.setChecked(
            bool(self._prefs.get("webdav_auto_refresh_books", False))
        )
        if self._prefs.get("calibre_library"):
            self.calibre_edit.setText(self._prefs["calibre_library"])
        if self._prefs.get("xray_output_dir"):
            self.xray_output_edit.setText(self._prefs["xray_output_dir"])
        if "temperature" in self._prefs:
            self.temp_spin.setValue(float(self._prefs["temperature"]))
        # Populate the retry/fallback chain editor from prefs (or legacy keys).
        self._populate_chain_table(retry_config.load_retry_chain())
        # Populate the per-provider concurrency / chunk-size limits.
        self._populate_limits_table(
            self._prefs.get("max_workers") or {},
            self._prefs.get("max_chunk_size") or {},
        )
        try:
            self.consolidation_spin.setValue(
                int(self._prefs.get("consolidation_batch_size", 0))
            )
        except (TypeError, ValueError):
            self.consolidation_spin.setValue(0)
        self.consolidation_dynamic_chk.setChecked(
            bool(self._prefs.get("consolidation_batch_dynamic", True))
        )
        if hasattr(self, "gemini_batch_chk"):
            use_batch = bool(self._prefs.get("gemini_batch_api", False))
            self.gemini_batch_chk.setChecked(use_batch)
            ai_client.set_gemini_batch_enabled(use_batch)
        self._update_gemini_batch_ui()

    def _open_setup_wizard(self) -> None:
        if not self._setup_wizard_has_launched():
            self._prefs["setup_wizard_launched"] = True
            self._prefs["setup_wizard_seen"] = True
            self._apply_config()
            self._refresh_setup_wizard_menu_action()
        dlg = SetupWizard(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.apply_to_parent():
            self.statusBar().showMessage(tr("Setup wizard completed."), 5000)

    def _setup_wizard_has_launched(self) -> bool:
        return bool(self._prefs.get("setup_wizard_launched", False))

    def _refresh_setup_wizard_menu_action(self) -> None:
        if self._wizard_menu_action is None:
            return
        base = tr("Setup Wizard")
        is_new = not self._setup_wizard_has_launched()
        self._wizard_menu_action.setText((base + " ★") if is_new else base)
        font = self._wizard_menu_action.font()
        font.setBold(is_new)
        self._wizard_menu_action.setFont(font)

    def _create_desktop_shortcut(self) -> None:
        if os.name != "nt":
            QMessageBox.information(
                self,
                tr("Not supported"),
                tr("Desktop shortcut creation is only supported on Windows."),
            )
            return

        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop):
            QMessageBox.warning(
                self,
                tr("Error"),
                tr("Desktop folder not found: {path}").format(path=desktop),
            )
            return

        shortcut_path = os.path.join(desktop, "X-Ray.lnk")

        if getattr(sys, "frozen", False):
            target_path = sys.executable
            arguments = ""
            working_dir = os.path.dirname(sys.executable)
        else:
            launcher = os.path.join(_SCRIPT_DIR, "run_generator_gui.cmd")
            working_dir = _SCRIPT_DIR
            if os.path.isfile(launcher):
                target_path = launcher
                arguments = ""
            else:
                target_path = sys.executable
                arguments = f'"{os.path.join(_SCRIPT_DIR, "generator_gui.py")}"'

        def _ps_quote(value: str) -> str:
            return value.replace("'", "''")

        icon_path = os.path.join(_SCRIPT_DIR, "icons", "xray.ico")
        if not os.path.isfile(icon_path):
            bundle_icon = os.path.join(_BUNDLE_DIR, "icons", "xray.ico")
            if os.path.isfile(bundle_icon):
                icon_path = bundle_icon

        ps_lines = [
            "$w = New-Object -ComObject WScript.Shell",
            f"$s = $w.CreateShortcut('{_ps_quote(shortcut_path)}')",
            f"$s.TargetPath = '{_ps_quote(target_path)}'",
            f"$s.Arguments = '{_ps_quote(arguments)}'",
            f"$s.WorkingDirectory = '{_ps_quote(working_dir)}'",
            "$s.Description = 'KOReader X-Ray Generator GUI'",
        ]
        if os.path.isfile(icon_path):
            ps_lines.append(f"$s.IconLocation = '{_ps_quote(icon_path)},0'")
        ps_lines.append("$s.Save()\n")
        ps_script = "\n".join(ps_lines)

        try:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    ps_script,
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(
                self,
                tr("Error"),
                tr("Failed to create desktop shortcut: {error}").format(error=str(e)),
            )
            return

        self.statusBar().showMessage(
            tr("Desktop shortcut created: {path}").format(path=shortcut_path), 5000
        )

    def _deferred_init(self) -> None:
        """Runs after the window is visible; completes slow startup tasks."""
        # Populate model combos in the chain table from the network (non-blocking).
        self._refresh_chain_model_combos_async()
        # Auto-detect Calibre library if none is set, then scan.
        lib = self.calibre_edit.text().strip()
        if not lib:
            found = calibre_browser.find_calibre_libraries()
            if found:
                lib = found[0]
                self.calibre_edit.setText(lib)
        if lib and os.path.isdir(lib):
            self._scan_library()
        # Offer the first-run wizard after the rest of the UI is ready.
        self._maybe_offer_setup_wizard()

    def _maybe_offer_setup_wizard(self) -> None:
        if self._setup_wizard_has_launched():
            return
        has_calibre = bool(self.calibre_edit.text().strip())
        has_key = any(
            bool(self._key_edits.get(var) and self._key_edits[var].text().strip())
            for var in _PROVIDER_KEY_MAPPING.values()
        )
        if has_calibre and has_key:
            return
        answer = QMessageBox.question(
            self,
            tr("Run setup wizard?"),
            tr("Would you like a guided setup for provider, library, and sync settings?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._open_setup_wizard()

    def _save_prefs(self) -> bool:
        chain = self._chain_from_ui()
        primary = chain.primary
        workers, chunk = self._limits_from_ui()
        self._prefs.update(
            {
                "last_api": primary.provider if primary else self.provider_combo.currentData(),
                "last_model": primary.model if primary else self.model_combo.currentText().strip(),
                "device": self.device_edit.text().strip(),
                "auto_push": self.autopush_chk.isChecked(),
                "webdav_url": self.webdav_url_edit.text().strip(),
                "webdav_user": self.webdav_user_edit.text().strip(),
                "webdav_pass": self.webdav_pass_edit.text(),
                "webdav_auto_push": self.webdav_autopush_chk.isChecked(),
                "webdav_auto_refresh_books": self.webdav_auto_refresh_chk.isChecked(),
                "calibre_library": self.calibre_edit.text().strip(),
                "xray_output_dir": self.xray_output_edit.text().strip(),
                "temperature": self.temp_spin.value(),
                "gui_lang": self.lang_combo.currentData(),
                "gemini_batch_api": self.gemini_batch_chk.isChecked() if hasattr(self, "gemini_batch_chk") else False,
                "retry_chain": [e.to_dict() for e in chain.entries],
                "retry_chain_options": chain.options.to_dict(),
                "max_workers": workers,
                "max_chunk_size": chunk,
                "consolidation_batch_size": self.consolidation_spin.value(),
                "consolidation_batch_dynamic": self.consolidation_dynamic_chk.isChecked(),
                "api_keys": {
                    env_var: self._key_edits[env_var].text().strip()
                    for env_var, _attr, _label, _secret in KEY_FIELDS
                    if env_var in self._key_edits
                },
            }
        )
        if not calibre_browser._save_preferences(self._prefs):
            self._warn(tr("Settings not saved"), tr("Could not save preferences. Check the folder and try again."))
            return False
        return True

    def _on_language_changed(self) -> None:
        """Persist the chosen language; a restart applies it everywhere."""
        if not self._apply_config():
            return
        self.statusBar().showMessage(
            tr("Language changed. Restart the app to apply."), 6000
        )

    def _apply_config(self) -> bool:
        """Push the UI's key/endpoint values into the backend modules."""
        for env_var, attr, _label, _secret in KEY_FIELDS:
            if env_var in self._key_edits:
                val = self._key_edits[env_var].text().strip()
                os.environ[env_var] = val
                if attr:
                    setattr(ai_client, attr, val)
        # OpenAI-compatible custom headers (parsed from JSON or Key: Value lines).
        raw_headers = self._headers_edit.toPlainText().strip()
        os.environ["XRAY_API_HEADERS"] = raw_headers
        ai_client.API_DEFAULT_HEADERS = ai_client.parse_headers(raw_headers)
        lib = self.calibre_edit.text().strip()
        os.environ["CALIBRE_LIBRARY"] = lib
        _get_generator().CALIBRE_LIBRARY = lib
        xray_out = self.xray_output_edit.text().strip()
        os.environ["XRAY_OUTPUT_DIR"] = xray_out
        temp = float(self.temp_spin.value())
        ai_client.TEMPERATURE = temp
        _get_generator().TEMPERATURE = temp
        if hasattr(self, "gemini_batch_chk"):
            use_batch = self.gemini_batch_chk.isChecked()
            ai_client.set_gemini_batch_enabled(use_batch)
            _get_generator().set_use_gemini_batch(use_batch)
            self._prefs["gemini_batch_api"] = use_batch
        # Push per-provider concurrency / chunk-size overrides into the backend.
        workers, chunk = self._limits_from_ui()
        ai_client.configure_performance(
            max_workers=workers,
            max_chunk_size=chunk,
            consolidate_batch_size=self.consolidation_spin.value(),
            consolidate_batch_dynamic=self.consolidation_dynamic_chk.isChecked(),
        )
        # Keep preferences as a fallback even when .env is read-only.
        prefs_saved = self._save_prefs()
        env_saved = self._save_env(show_status=False)
        self._on_provider_changed()
        if not (prefs_saved and env_saved):
            self.statusBar().showMessage(tr("Settings not saved"))
            return False
        self.statusBar().showMessage(tr("Settings applied."), 4000)
        return True

    def _load_env(self) -> None:
        path = os.path.join(_SCRIPT_DIR, ".env")
        if not os.path.exists(path):
            QMessageBox.information(
                self, tr("No .env"),
                tr("No .env file found at:\n{path}").format(path=path),
            )
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    os.environ[key] = value
                    if key in self._key_edits:
                        self._key_edits[key].setText(value)
                    elif key == "XRAY_API_HEADERS":
                        self._headers_edit.setPlainText(value)
                    elif key == "CALIBRE_LIBRARY":
                        self.calibre_edit.setText(value)
                    elif key == "XRAY_OUTPUT_DIR":
                        self.xray_output_edit.setText(value)
                    elif key == "XRAY_MODEL":
                        self.model_combo.setEditText(value)
                        rows = self._chain_rows()
                        if rows and value:
                            rows[0].model = value
                            self._populate_chain_table(RetryChain(
                                entries=rows, options=self._chain_options_from_ui()
                            ))
                    elif key == "GEMINI_USE_BATCH_API":
                        val = value.lower() in ("1", "true", "yes", "on")
                        if hasattr(self, "gemini_batch_chk"):
                            self.gemini_batch_chk.setChecked(val)
        except (OSError, UnicodeError) as e:
            self._warn(tr("Load .env failed"), str(e))
            return
        if self._apply_config():
            self.statusBar().showMessage(tr("Loaded settings from .env"), 4000)

    def _save_env(self, show_status: bool = True) -> bool:
        path = os.path.join(_SCRIPT_DIR, ".env")
        managed_values: dict[str, str] = {}
        for env_var, _attr, _label, _secret in KEY_FIELDS:
            edit = self._key_edits.get(env_var)
            managed_values[env_var] = (
                edit.text().strip() if edit else os.environ.get(env_var, "")
            )
        raw_headers = self._headers_edit.toPlainText().strip()
        if raw_headers:
            managed_values["XRAY_API_HEADERS"] = json.dumps(
                ai_client.parse_headers(raw_headers)
            )
        else:
            managed_values["XRAY_API_HEADERS"] = ""
        managed_values["CALIBRE_LIBRARY"] = self.calibre_edit.text().strip()
        managed_values["XRAY_OUTPUT_DIR"] = self.xray_output_edit.text().strip()
        chain = self._chain_from_ui()
        primary = chain.primary
        model = primary.model if primary else self.model_combo.currentText().strip()
        managed_values["XRAY_MODEL"] = model
        if hasattr(self, "gemini_batch_chk"):
            managed_values["GEMINI_USE_BATCH_API"] = (
                "true" if self.gemini_batch_chk.isChecked() else "false"
            )

        try:
            lines = ["# X-Ray Generator Configuration (written by GUI)"]
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    lines = f.read().splitlines()
            written: set[str] = set()
            for index, line in enumerate(lines):
                key, sep, _ = line.partition("=")
                key = key.strip()
                if sep and key in managed_values:
                    lines[index] = f"{key}={managed_values[key]}"
                    written.add(key)
            lines.extend(f"{k}={v}" for k, v in managed_values.items() if k not in written)
            write_bytes(path, ("\n".join(lines) + "\n").encode("utf-8"))
        except (OSError, UnicodeError) as e:
            self._warn(tr("Save .env failed"), str(e))
            return False
        if show_status:
            self.statusBar().showMessage(
                tr("Saved settings to {path}").format(path=path), 5000
            )
        return True

    def _browse_calibre(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, tr("Select Calibre Library"), self.calibre_edit.text() or _SCRIPT_DIR
        )
        if d:
            self.calibre_edit.setText(d)

    def _browse_xray_output(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, tr("Select X-Ray Output Folder"),
            self.xray_output_edit.text() or get_xray_base_dir(),
        )
        if d:
            self.xray_output_edit.setText(d)

    def _auto_detect_calibre(self) -> None:
        """Scan common locations for Calibre libraries and let the user pick one."""
        found = calibre_browser.find_calibre_libraries()
        if not found:
            QMessageBox.information(
                self,
                tr("No Calibre Library Found"),
                tr("Could not find a Calibre library in common locations.\n"
                   "Use Browse… to select it manually."),
            )
            return
        if len(found) == 1:
            self.calibre_edit.setText(found[0])
            self.statusBar().showMessage(
                tr("Calibre library auto-detected: {path}").format(path=found[0]), 5000
            )
            return
        # Multiple found — let the user choose.
        item, ok = QInputDialog.getItem(
            self,
            tr("Select Calibre Library"),
            tr("Multiple Calibre libraries found. Select one:"),
            found,
            0,
            False,
        )
        if ok and item:
            self.calibre_edit.setText(item)

    # =========================================================== provider/model
    def _on_provider_changed(self) -> None:
        self._refresh_copilot_auth_ui()
        self._update_gemini_batch_ui()
        api = self.provider_combo.currentData()
        key_ok = self._provider_key_present(api)
        if key_ok:
            self.provider_hint.setText("")
        elif api == "copilot":
            self.provider_hint.setText(
                tr("Login with GitHub Copilot, then refresh models.")
            )
        else:
            self.provider_hint.setText(
                tr(
                    "⚠ No API key set for “{provider}”. "
                    "Fill it in above and click Apply Settings."
                ).format(provider=self.provider_combo.currentText())
            )

    def _provider_key_present(self, api: str) -> bool:
        if api == "openai":
            return True  # local endpoints may not need a key
        if api == "copilot":
            return copilot_auth.has_github_token()
        env_var = _PROVIDER_KEY_MAPPING.get(api, "")
        edit = self._key_edits.get(env_var)
        return bool(edit and edit.text().strip())

    def _refresh_copilot_auth_ui(self) -> None:
        if not hasattr(self, "copilot_status_label"):
            return
        status = copilot_auth.auth_status()
        if not status["has_github_token"]:
            text = tr("Use GitHub device login; no API key is required.")
            button = tr("Login with GitHub")
            color = "#666"
        elif not status["has_copilot_token"]:
            text = tr("GitHub login saved. Copilot token will be fetched on demand.")
            button = tr("Re-login with GitHub")
            color = "#1565c0"
        else:
            expires_at = int(status["copilot_expires_at"] or 0)
            expires_dt = datetime.fromtimestamp(expires_at, timezone.utc).astimezone()
            expires_text = expires_dt.strftime("%Y-%m-%d %H:%M")
            if status["copilot_valid"] and status["refresh_needed"]:
                text = tr("Copilot token expires soon ({time}); it will refresh automatically.").format(
                    time=expires_text
                )
                color = "#b58900"
            elif status["copilot_valid"]:
                text = tr("Copilot token valid until {time}.").format(time=expires_text)
                color = "#2e7d32"
            else:
                text = tr("Copilot token expired; it will refresh automatically.")
                color = "#b58900"
            button = tr("Re-login with GitHub")
        self.copilot_status_label.setText(text)
        self.copilot_status_label.setStyleSheet(f"color: {color};")
        if self._copilot_login_thread is None:
            self.copilot_login_btn.setText(button)

    def _login_copilot(self) -> None:
        if self._copilot_login_thread is not None:
            return
        self.copilot_login_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Starting GitHub Copilot login…"))

        self._copilot_login_thread = QThread()
        self._copilot_login_worker = CopilotLoginWorker()
        self._copilot_login_worker.moveToThread(self._copilot_login_thread)
        self._copilot_login_thread.started.connect(self._copilot_login_worker.run)
        self._copilot_login_worker.code.connect(self._on_copilot_login_code)
        self._copilot_login_worker.done.connect(self._on_copilot_login_done)
        self._copilot_login_worker.failed.connect(self._on_copilot_login_failed)
        self._copilot_login_worker.done.connect(self._copilot_login_thread.quit)
        self._copilot_login_worker.failed.connect(self._copilot_login_thread.quit)
        self._copilot_login_thread.finished.connect(self._cleanup_copilot_login_thread)
        self._copilot_login_thread.start()

    def _on_copilot_login_code(self, verification_uri: str, user_code: str, message: str) -> None:
        _ = message
        QDesktopServices.openUrl(QUrl(verification_uri))
        QMessageBox.information(
            self,
            tr("GitHub Copilot Login"),
            tr("Open {url} and enter code: {code}").format(
                url=verification_uri,
                code=user_code,
            ),
        )
        self.statusBar().showMessage(
            tr("Waiting for GitHub authorization…"), 4000
        )

    def _on_copilot_login_done(self) -> None:
        reset_model_caches()
        self._refresh_copilot_auth_ui()
        self._on_provider_changed()
        self.statusBar().showMessage(tr("GitHub Copilot login complete."), 4000)
        QMessageBox.information(
            self,
            tr("GitHub Copilot Login"),
            tr("GitHub Copilot login complete. You can refresh models now."),
        )

    def _on_copilot_login_failed(self, msg: str) -> None:
        QMessageBox.warning(
            self,
            tr("GitHub Copilot Login"),
            tr("GitHub Copilot login failed: {error}").format(error=msg),
        )
        self.statusBar().showMessage(tr("GitHub Copilot login failed."), 4000)

    def _cleanup_copilot_login_thread(self) -> None:
        self.copilot_login_btn.setEnabled(True)
        self._refresh_copilot_auth_ui()
        if self._copilot_login_thread is not None:
            self._copilot_login_thread.wait()
        self._copilot_login_thread = None
        self._copilot_login_worker = None

    def _refresh_models(self) -> None:
        if self._model_thread is not None:
            return
        self._apply_config()
        reset_model_caches()
        api = self.provider_combo.currentData()
        self.refresh_models_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Fetching models for {api}…").format(api=api))

        self._model_thread = QThread()
        self._model_worker = ModelFetchWorker(api)
        self._model_worker.moveToThread(self._model_thread)
        self._model_thread.started.connect(self._model_worker.run)
        self._model_worker.done.connect(self._on_models_done)
        self._model_worker.failed.connect(self._on_models_failed)
        self._model_worker.done.connect(self._model_thread.quit)
        self._model_worker.failed.connect(self._model_thread.quit)
        self._model_thread.finished.connect(self._cleanup_model_thread)
        self._model_thread.start()

    def _check_provider_balance(
        self,
        provider: str | None = None,
        trigger_button: QPushButton | None = None,
    ) -> None:
        """Run provider-specific balance/cost checks in a background thread."""
        if self._balance_thread is not None:
            return
        self._apply_config()
        provider = provider or self.provider_combo.currentData() or "openai"
        keys = {
            env_var: self._key_edits[env_var].text().strip()
            for env_var, _attr, _label, _secret in KEY_FIELDS
        }
        api_base = self._key_edits["XRAY_API_BASE"].text().strip() or ai_client.API_BASE_URL

        self._active_balance_btn = trigger_button
        if self._active_balance_btn is not None:
            self._active_balance_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Checking…"))

        self._balance_thread = QThread()
        self._balance_worker = ProviderBalanceWorker(provider, keys, api_base)
        self._balance_worker.moveToThread(self._balance_thread)
        self._balance_thread.started.connect(self._balance_worker.run)
        self._balance_worker.done.connect(self._on_balance_check_done)
        self._balance_worker.failed.connect(self._on_balance_check_failed)
        self._balance_worker.done.connect(self._balance_thread.quit)
        self._balance_worker.failed.connect(self._balance_thread.quit)
        self._balance_thread.finished.connect(self._cleanup_balance_thread)
        self._balance_thread.start()

    def _on_balance_check_done(self, text: str) -> None:
        QMessageBox.information(self, tr("Balance / Cost"), text)
        self.statusBar().showMessage(tr("Balance / cost check complete."), 4000)

    def _on_balance_check_failed(self, msg: str) -> None:
        text = tr("Failed to fetch provider balance/cost: {error}").format(error=msg)
        QMessageBox.warning(self, tr("Balance / Cost"), text)
        self.statusBar().showMessage(tr("Balance / cost check failed."), 4000)

    def _cleanup_balance_thread(self) -> None:
        if self._active_balance_btn is not None:
            self._active_balance_btn.setEnabled(True)
        self._active_balance_btn = None
        if self._balance_thread is not None:
            self._balance_thread.wait()
        self._balance_thread = None
        self._balance_worker = None

    def _on_models_done(self, models: list) -> None:
        current = self.model_combo.currentText()
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if current and current in models:
            self.model_combo.setCurrentText(current)
        elif models:
            self.model_combo.setCurrentIndex(0)
        self.statusBar().showMessage(
            tr("Loaded {n} models.").format(n=len(models)), 4000
        )
        self._refresh_copilot_auth_ui()

    def _on_models_failed(self, msg: str) -> None:
        QMessageBox.warning(self, tr("Model fetch failed"), msg)
        self.statusBar().showMessage(tr("Model fetch failed."), 4000)

    def _cleanup_model_thread(self) -> None:
        self.refresh_models_btn.setEnabled(True)
        if self._model_thread is not None:
            self._model_thread.wait()
        self._model_thread = None
        self._model_worker = None

    # =============================================================== library
    def _scan_library(self) -> None:
        if self._scan_thread is not None:
            return
        lib = self.calibre_edit.text().strip()
        if not lib or not os.path.isdir(lib):
            QMessageBox.warning(
                self, tr("Invalid library"),
                tr("Set a valid Calibre library path on the Configuration tab."),
            )
            return
        self.scan_btn.setEnabled(False)
        self.statusBar().showMessage(tr("Scanning Calibre library…"))

        self._scan_thread = QThread()
        self._scan_worker = ScanWorker(lib)
        self._scan_worker.moveToThread(self._scan_thread)
        self._scan_thread.started.connect(self._scan_worker.run)
        self._scan_worker.done.connect(self._on_scan_done)
        self._scan_worker.failed.connect(self._on_scan_failed)
        self._scan_worker.done.connect(self._scan_thread.quit)
        self._scan_worker.failed.connect(self._scan_thread.quit)
        self._scan_thread.finished.connect(self._cleanup_scan_thread)
        self._scan_thread.start()

    def _on_scan_done(self, books: list) -> None:
        self._books = books
        self._populate_table()
        self.statusBar().showMessage(
            tr("Found {n} books.").format(n=len(books)), 4000
        )

    def _on_scan_failed(self, msg: str) -> None:
        QMessageBox.warning(self, tr("Scan failed"), msg)
        self.statusBar().showMessage(tr("Scan failed."), 4000)

    def _cleanup_scan_thread(self) -> None:
        self.scan_btn.setEnabled(True)
        if self._scan_thread is not None:
            self._scan_thread.wait()
        self._scan_thread = None
        self._scan_worker = None

    def _add_epub(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, tr("Add EPUB files"), _SCRIPT_DIR, "EPUB files (*.epub)"
        )
        for f in files:
            if f not in self._extra_books:
                self._extra_books.append(f)
        if files:
            self._populate_table()

    def _fix_epub_toc(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select one or more books in the table first.")
            )
            return
        self.statusBar().showMessage(
            tr("Fixing TOC for {n} book(s)\u2026").format(n=len(paths))
        )
        QApplication.processEvents()
        fixed = 0
        from epub_reader import rebuild_toc_ncx

        for path in paths:
            try:
                if rebuild_toc_ncx(path):
                    fixed += 1
            except Exception as e:  # noqa: BLE001
                self._append_log(
                    tr("[{book}] TOC fix failed: {error}").format(
                        book=os.path.basename(path), error=str(e)
                    ) + "\n"
                )
        if fixed:
            self.statusBar().showMessage(
                tr("Fixed TOC for {n} of {total} book(s).").format(
                    n=fixed, total=len(paths)
                ),
                5000,
            )
        else:
            self.statusBar().showMessage(tr("No TOC changes needed."), 4000)

    def _cleanup_ghosts(self) -> None:
        lib = self.calibre_edit.text().strip()
        if not lib or not os.path.isdir(lib):
            QMessageBox.warning(self, tr("Invalid library"), tr("Set a valid library path."))
            return
        confirm = QMessageBox.question(
            self, tr("Cleanup ghost folders"),
            tr(
                "Remove book folders on disk that are not registered in Calibre?\n"
                "This deletes files. Continue?"
            ),
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        removed = calibre_browser.cleanup_ghost_folders(lib)
        QMessageBox.information(
            self, tr("Cleanup done"),
            tr("Removed {n} ghost folder(s).").format(n=removed),
        )

    def _populate_table(self) -> None:
        books = list(getattr(self, "_books", []))
        rows: list[dict] = list(books)
        for path in self._extra_books:
            rows.append(
                {
                    "title": os.path.basename(path),
                    "author": tr("(added file)"),
                    "added_date": "",
                    "epub_path": path,
                    "progress": read_progress(output_json_path(path)),
                }
            )
        self.book_table.setRowCount(len(rows))
        for r, b in enumerate(rows):
            title = QTableWidgetItem(b.get("title", ""))
            title.setData(Qt.ItemDataRole.UserRole, b["epub_path"])
            self.book_table.setItem(r, 0, title)
            self.book_table.setItem(r, 1, QTableWidgetItem(b.get("author", "")))
            date_item = QTableWidgetItem((b.get("added_date") or "")[:10])
            date_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            date_item.setFont(QFont("Consolas", 9))
            self.book_table.setItem(r, 2, date_item)

            prog = b.get("progress")
            status = QTableWidgetItem(status_text(prog))
            palette = md3_theme.get_palette(self._is_dark)
            status.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            status.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            if prog is not None and prog >= 100:
                status.setForeground(QColor(palette.on_success_container))
                status.setBackground(QColor(palette.success_container))
            elif prog:
                status.setForeground(QColor(palette.on_warning_container))
                status.setBackground(QColor(palette.warning_container))
            else:
                status.setForeground(QColor(palette.on_surface_variant))
                status.setBackground(QColor(palette.surface_container_high))
            self.book_table.setItem(r, 3, status)
            init_code = (
                webdav_sync.STATUS_NONE if self._webdav_config().is_configured()
                else webdav_sync.STATUS_UNCONFIGURED
            )
            self.book_table.setItem(r, 4, webdav_status_item(init_code))
        self.book_count_label.setText(tr("{n} books").format(n=len(rows)))
        self._apply_filter()
        # Fill the WebDAV column asynchronously if a server is configured.
        if self.webdav_auto_refresh_chk.isChecked():
            self._refresh_webdav_status()

    def _on_webdav_auto_refresh_toggled(self, enabled: bool) -> None:
        """Persist Books-tab WebDAV auto-refresh preference and optionally refresh now."""
        self._apply_config()
        if enabled and self.book_table.rowCount() > 0:
            self._refresh_webdav_status()

    def _apply_filter(self) -> None:
        text = self.filter_edit.text().strip().lower()
        for r in range(self.book_table.rowCount()):
            title = self.book_table.item(r, 0)
            author = self.book_table.item(r, 1)
            hay = f"{title.text() if title else ''} {author.text() if author else ''}".lower()
            self.book_table.setRowHidden(r, bool(text) and text not in hay)

    def _selected_paths(self) -> list[str]:
        paths: list[str] = []
        for idx in self.book_table.selectionModel().selectedRows():
            item = self.book_table.item(idx.row(), 0)
            if item:
                paths.append(item.data(Qt.ItemDataRole.UserRole))
        return paths

    def _selected_titles(self) -> list[str]:
        titles: list[str] = []
        for idx in self.book_table.selectionModel().selectedRows():
            item = self.book_table.item(idx.row(), 0)
            if item:
                titles.append(item.text())
        return titles

    def _update_push_button_label(self) -> None:
        """Reflect the current book selection in the Push button's label."""
        btn = getattr(self, "push_now_btn", None)
        if btn is None:
            return
        titles = self._selected_titles()
        if not titles:
            btn.setText(tr("Push Selected Book Now"))
        elif len(titles) == 1:
            btn.setText(tr("Push “{title}” Now").format(title=titles[0]))
        else:
            btn.setText(tr("Push {n} Selected Books Now").format(n=len(titles)))

    # ============================================================= analysis
    def _start_analysis(self) -> None:
        if self._proc_thread is not None:
            return
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No books selected"),
                tr("Select one or more books in the table first."),
            )
            return
        self._begin_analysis(paths)

    def _warn(self, title: str, text: str) -> None:
        if self._headless:
            print(f"{title}: {text}", file=sys.__stderr__, flush=True)
        else:
            QMessageBox.warning(self, title, text)

    def _analysis_plan(self) -> dict[str, Any]:
        """What Generate X-Ray runs with, read from the settings shown in the window."""
        # The retry chain is the source of truth; its primary entry drives the
        # client/model handed to the worker (the engine builds the rest lazily).
        chain = self._chain_from_ui()
        if chain.primary is not None:
            api = chain.primary.provider
            model = chain.primary.model
        else:
            api = self.provider_combo.currentData()
            model = self.model_combo.currentText().strip()
        return {
            "chain": chain,
            "api": api,
            "model": model,
            "device": self.device_edit.text().strip(),
            "auto_push": self.autopush_chk.isChecked(),
            "webdav_cfg": self._webdav_config(),
            "webdav_auto": self.webdav_autopush_chk.isChecked(),
            "use_batch": bool(
                api == "gemini"
                and hasattr(self, "gemini_batch_chk")
                and self.gemini_batch_chk.isChecked()
            ),
        }

    def describe_settings(self) -> dict[str, Any]:
        """The settings Generate X-Ray would use now, for other apps to display."""
        plan = self._analysis_plan()
        names = dict(PROVIDERS)
        entries = plan["chain"].entries or (
            [RetryEntry(provider=plan["api"], model=plan["model"])] if plan["model"] else []
        )
        # Generate X-Ray applies the output field to XRAY_OUTPUT_DIR before resolving the folder.
        os.environ["XRAY_OUTPUT_DIR"] = self.xray_output_edit.text().strip()
        webdav = plan["webdav_cfg"]
        return {
            "models": [
                {"provider": names.get(e.provider, e.provider), "model": e.model}
                for e in entries
            ],
            "apiKeyPresent": bool(plan["model"]) and self._provider_key_present(plan["api"]),
            "outputDir": get_xray_base_dir(),
            "pushToDevice": plan["device"] if plan["auto_push"] and plan["device"] else None,
            "webdavUpload": bool(plan["webdav_auto"] and webdav.is_configured()),
            "geminiBatch": plan["use_batch"],
        }

    def _begin_analysis(self, paths: list[str]) -> bool:
        """Start the batch the Generate X-Ray button runs; False if it can't start."""
        if self._proc_thread is not None:
            return False
        self._apply_config()
        plan = self._analysis_plan()
        api, model = plan["api"], plan["model"]
        if not model:
            self._warn(tr("No model"), tr("Choose a model on the Configuration tab."))
            return False
        if not self._provider_key_present(api):
            self._warn(tr("Missing API key"), tr("Set the API key for this provider."))
            return False

        device = plan["device"]
        auto_push = plan["auto_push"]
        if auto_push and device and len(paths) > 1:
            self._warn_multiple_push()
            return False
        webdav_cfg = plan["webdav_cfg"]
        webdav_auto = plan["webdav_auto"]
        self._failed_books = 0

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.overall_bar.setValue(0)
        self.book_bar.setValue(0)
        ai_client.reset_token_usage()
        self.tabs.setCurrentIndex(2)  # Progress tab
        self._append_log(
            tr("=== Starting batch: {n} book(s) | {api} / {model} ===\n").format(
                n=len(paths), api=api, model=model
            )
        )

        use_batch = plan["use_batch"]
        self._proc_thread = QThread()
        self._proc_worker = ProcessWorker(
            paths, api, model, device, auto_push, webdav_cfg, webdav_auto,
            use_gemini_batch=use_batch,
        )
        self._proc_worker.moveToThread(self._proc_thread)
        self._proc_thread.started.connect(self._proc_worker.run)
        self._proc_worker.progress.connect(self._on_progress)
        self._proc_worker.log.connect(self._append_log)
        self._proc_worker.book_started.connect(self._on_book_started)
        self._proc_worker.book_finished.connect(self._on_book_finished)
        self._proc_worker.pushed.connect(self._on_pushed)
        self._proc_worker.webdav_pushed.connect(self._on_webdav_pushed)
        self._proc_worker.finished.connect(self._proc_thread.quit)
        self._proc_thread.finished.connect(self._on_batch_finished)
        self._proc_thread.start()
        return True

    def _stop_analysis(self) -> None:
        if self._proc_worker is not None:
            self.stop_btn.setEnabled(False)
            self.overall_label.setText(tr("Stopping…"))
            self._proc_worker.stop()
            self._append_log(tr("Stop requested — stopping as soon as possible…\n"))

    def _on_book_started(self, path: str, index: int, total: int) -> None:
        self._batch_total = total
        self._batch_index = index
        self.current_book_label.setText(os.path.basename(path))
        self.book_bar.setValue(0)
        self.overall_label.setText(tr("Book {index} of {total}").format(index=index, total=total))
        self.overall_bar.setMaximum(total)
        self.overall_bar.setValue(index - 1)

    def _on_book_finished(self, path: str, success: bool, message: str) -> None:
        if not success:
            self._failed_books += 1
        state = tr("✓ done") if success else tr("✗ failed: {message}").format(message=message)
        self._append_log(f"[{os.path.basename(path)}] {state}\n")
        if hasattr(self, "_batch_index"):
            self.overall_bar.setValue(self._batch_index)
        self._refresh_row_status(path)

    def _on_pushed(self, path: str, success: bool) -> None:
        result = tr("ok") if success else tr("failed")
        self._append_log(
            tr("[{book}] pushed to device: {result}").format(
                book=os.path.basename(path), result=result
            )
            + "\n"
        )

    def _on_progress(self, d: dict) -> None:
        pct = int(d.get("pct") or 0)
        self.book_bar.setValue(max(0, min(100, pct)))
        chunk = d.get("chunk") or 0
        total = d.get("total") or 0
        if total:
            self.chunk_label.setText(f"{chunk} / {total}")  # noqa: i18n
        op = (d.get("op") or "").replace("_", " ")
        if op:
            self.op_label.setText(op)
        stats = d.get("stats") or {}
        if stats:
            self.stat_chars.setText(tr("Characters: {n}").format(n=stats.get('characters', 0)))
            self.stat_locs.setText(tr("Locations: {n}").format(n=stats.get('locations', 0)))
            self.stat_events.setText(tr("Events: {n}").format(n=stats.get('events', 0)))

    def _on_batch_finished(self) -> None:
        if self._proc_thread is not None:
            self._proc_thread.wait()
        stopped = self._proc_worker is not None and self._proc_worker._stop
        self._proc_thread = None
        self._proc_worker = None
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if stopped:
            summary = tr("Batch stopped")
        elif self._failed_books:
            summary = tr("Batch finished with {n} failed book(s)").format(n=self._failed_books)
        else:
            summary = tr("Batch complete")
        self.overall_label.setText(summary)
        self._append_log("=== " + summary + " ===\n")
        self.statusBar().showMessage(summary, 5000)
        if self._close_after_stop:
            self.close()
            return
        if self._headless:
            QApplication.quit()
            return
        usage = ai_client.get_token_usage()
        if usage:
            dlg = CostSummaryDialog(usage, self)
            dlg.exec()

    def _refresh_row_status(self, path: str) -> None:
        prog = read_progress(output_json_path(path))
        for r in range(self.book_table.rowCount()):
            item = self.book_table.item(r, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == path:
                status = QTableWidgetItem(status_text(prog))
                palette = md3_theme.get_palette(self._is_dark)
                status.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                status.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
                if prog is not None and prog >= 100:
                    status.setForeground(QColor(palette.on_success_container))
                    status.setBackground(QColor(palette.success_container))
                elif prog:
                    status.setForeground(QColor(palette.on_warning_container))
                    status.setBackground(QColor(palette.warning_container))
                else:
                    status.setForeground(QColor(palette.on_surface_variant))
                    status.setBackground(QColor(palette.surface_container_high))
                self.book_table.setItem(r, 3, status)
                break

    # ================================================================== log
    def _append_log(self, text: str) -> None:
        if self._headless and sys.__stdout__ is not None:
            # The worker redirects sys.stdout into this log, so write to the real stream.
            sys.__stdout__.write(text)
            sys.__stdout__.flush()
        sb = self.log_view.verticalScrollBar()
        prev_scroll = sb.value()

        # Insert at document end without forcing the viewport to jump.
        cursor = QTextCursor(self.log_view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)

        if self.autoscroll_chk.isChecked():
            sb.setValue(sb.maximum())
        else:
            sb.setValue(min(prev_scroll, sb.maximum()))

    def _save_log(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save Log"), os.path.join(_SCRIPT_DIR, "xray_gui.log"),
            tr("Log files (*.log *.txt)"),
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.log_view.toPlainText())
            self.statusBar().showMessage(
                tr("Log saved to {path}").format(path=path), 4000
            )
        except OSError as e:
            QMessageBox.warning(self, tr("Save failed"), str(e))

    # ================================================================= sync
    def _test_device(self) -> None:
        device = self.device_edit.text().strip()
        if not device:
            msg = tr("Enter a device IP first.")
            if hasattr(self, "device_status"):
                self.device_status.setText(msg)
            if hasattr(self, "device_config_status"):
                self.device_config_status.setText(msg)
            return
        ok, msg = test_device(device)
        res = ("✓ " if ok else "✗ ") + msg
        if hasattr(self, "device_status"):
            self.device_status.setText(res)
        if hasattr(self, "device_config_status"):
            self.device_config_status.setText(res)

    def _warn_multiple_push(self) -> None:
        self._warn(
            tr("One book at a time"),
            tr("Wi-Fi push writes to the open book. Select just that book, or turn off auto-push and use WebDAV for batches."),
        )

    def _push_selected(self) -> None:
        paths = self._selected_paths()
        if len(paths) > 1:
            self._warn_multiple_push()
            return
        if not paths:
            QMessageBox.information(self, tr("No selection"), tr("Select a book in the Books tab."))
            return
        device = self.device_edit.text().strip()
        if not device:
            QMessageBox.warning(self, tr("No device"), tr("Enter a KOReader device IP."))
            return
        for path in paths:
            jp = output_json_path(path)
            if os.path.exists(jp):
                # push_to_koreader prints its result; capture into the log.
                old = sys.stdout
                sys.stdout = _StdoutRedirector(self._append_log)
                try:
                    _get_generator().push_to_koreader(jp, device)
                finally:
                    sys.stdout = old
            else:
                self._append_log(
                    tr("[{book}] no xray_data.json to push.").format(
                        book=os.path.basename(path)
                    )
                    + "\n"
                )
        self.tabs.setCurrentIndex(2)

    # =============================================================== webdav
    def _webdav_config(self) -> webdav_sync.WebDavConfig:
        """Build a WebDavConfig from the current Sync-tab fields."""
        return webdav_sync.WebDavConfig(
            base_url=self.webdav_url_edit.text().strip(),
            username=self.webdav_user_edit.text().strip(),
            password=self.webdav_pass_edit.text(),
        )

    def _on_webdav_credentials_edited(self) -> None:
        """Reset WebDAV login state whenever URL/user/password changes."""
        self._webdav_authenticated = False
        msg = tr("Not configured.")
        if hasattr(self, "webdav_status_label"):
            self.webdav_status_label.setText(msg)
        if hasattr(self, "transfer_webdav_status"):
            self.transfer_webdav_status.setText(msg)

    def _browse_webdav_folder(self) -> None:
        """Open the WebDAV folder tree browser and update the URL field."""
        cfg = self._webdav_config()
        if not cfg.is_configured():
            msg = tr("Enter a WebDAV server URL and credentials before browsing.")
            if hasattr(self, "webdav_status_label"):
                self.webdav_status_label.setText(msg)
            if hasattr(self, "transfer_webdav_status"):
                self.transfer_webdav_status.setText(msg)
            return
        dlg = WebDavFolderDialog(cfg, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.webdav_url_edit.setText(dlg.selected_url())
            self._apply_config()

    def _test_webdav(self) -> None:
        cfg = self._webdav_config()
        if not cfg.is_configured():
            msg = tr("Enter a WebDAV server URL first.")
            if hasattr(self, "webdav_status_label"):
                self.webdav_status_label.setText(msg)
            if hasattr(self, "transfer_webdav_status"):
                self.transfer_webdav_status.setText(msg)
            return
        testing_msg = tr("Testing…")
        if hasattr(self, "webdav_status_label"):
            self.webdav_status_label.setText(testing_msg)
        if hasattr(self, "transfer_webdav_status"):
            self.transfer_webdav_status.setText(testing_msg)
        QApplication.processEvents()
        ok, msg = webdav_sync.test_connection(cfg)
        self._webdav_authenticated = ok
        res = ("✓ " if ok else "✗ ") + msg
        if hasattr(self, "webdav_status_label"):
            self.webdav_status_label.setText(res)
        if hasattr(self, "transfer_webdav_status"):
            self.transfer_webdav_status.setText(res)
        self._apply_config()

    def _all_paths(self) -> list[str]:
        """Every book path currently listed in the Books table."""
        paths: list[str] = []
        for r in range(self.book_table.rowCount()):
            item = self.book_table.item(r, 0)
            if item:
                p = item.data(Qt.ItemDataRole.UserRole)
                if p:
                    paths.append(p)
        return paths

    def _set_webdav_cell(self, path: str, code: str) -> None:
        for r in range(self.book_table.rowCount()):
            item = self.book_table.item(r, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == path:
                self.book_table.setItem(r, 4, webdav_status_item(code))
                break

    def _on_webdav_pushed(self, path: str, ok: bool) -> None:
        self._set_webdav_cell(
            path, webdav_sync.STATUS_SYNCED if ok else webdav_sync.STATUS_ERROR
        )

    def _refresh_webdav_status(self) -> None:
        cfg = self._webdav_config()
        if not cfg.is_configured() or self._webdav_thread is not None:
            return
        paths = self._all_paths()
        if not paths:
            return
        for p in paths:
            self._set_webdav_cell(p, "checking")
        self._webdav_thread = QThread()
        self._webdav_worker = WebDavStatusWorker(cfg, paths)
        self._webdav_worker.moveToThread(self._webdav_thread)
        self._webdav_thread.started.connect(self._webdav_worker.run)
        self._webdav_worker.status.connect(self._set_webdav_cell)
        self._webdav_worker.finished.connect(self._webdav_thread.quit)
        self._webdav_thread.finished.connect(self._cleanup_webdav_thread)
        self._webdav_thread.start()

    def _refresh_selected_webdav_status(self) -> None:
        cfg = self._webdav_config()
        if not cfg.is_configured():
            QMessageBox.warning(
                self, tr("No WebDAV server"),
                tr("Configure a WebDAV server on the Sync tab."),
            )
            return
        if self._webdav_thread is not None:
            self.statusBar().showMessage(tr("WebDAV is busy…"), 3000)
            return
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select a book in the Books tab.")
            )
            return
        for p in paths:
            self._set_webdav_cell(p, "checking")
        self._webdav_thread = QThread()
        self._webdav_worker = WebDavStatusWorker(cfg, paths)
        self._webdav_worker.moveToThread(self._webdav_thread)
        self._webdav_thread.started.connect(self._webdav_worker.run)
        self._webdav_worker.status.connect(self._set_webdav_cell)
        self._webdav_worker.finished.connect(self._webdav_thread.quit)
        self._webdav_thread.finished.connect(self._cleanup_webdav_thread)
        self._webdav_thread.start()

    def _open_local_folder(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select a book in the Books tab.")
            )
            return
        from epub_reader import get_sdr_name
        for path in paths:
            sdr = get_sdr_name(path)
            folder = os.path.join(get_xray_base_dir(), sdr)
            os.makedirs(folder, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _delete_local_xray(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select a book in the Books tab.")
            )
            return
        existing = [p for p in paths if os.path.exists(output_json_path(p))]
        if not existing:
            QMessageBox.information(
                self, tr("Delete Local X-Ray"),
                tr("No local X-Ray data found for the selected book(s).")
            )
            return
        reply = QMessageBox.question(
            self, tr("Delete Local X-Ray"),
            tr("Delete local X-Ray data for {n} book(s)?").format(n=len(existing)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for path in existing:
            try:
                os.remove(output_json_path(path))
            except OSError:
                pass
            self._refresh_row_status(path)
        self.statusBar().showMessage(
            tr("Deleted X-Ray data for {n} book(s).").format(n=len(existing)), 4000
        )

    def _webdav_upload_selected(self) -> None:
        self._start_webdav_op("upload")

    def _webdav_download_selected(self) -> None:
        self._start_webdav_op("download")

    def _webdav_delete_selected(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select a book in the Books tab.")
            )
            return
        titles = self._selected_titles()
        preview = ", ".join(f'"{t}"' for t in titles[:3])
        if len(titles) > 3:
            preview += tr(" and {n} more").format(n=len(titles) - 3)
        confirm = QMessageBox.question(
            self,
            tr("Delete Selected from WebDAV"),
            tr("Delete the remote X-Ray folder for {preview} from WebDAV?\nThis cannot be undone.").format(
                preview=preview
            ),
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self._start_webdav_op("delete")

    def _start_webdav_op(self, op: str) -> None:
        cfg = self._webdav_config()
        if not cfg.is_configured():
            QMessageBox.warning(
                self, tr("No WebDAV server"),
                tr("Configure a WebDAV server on the Sync tab."),
            )
            return
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, tr("No selection"), tr("Select a book in the Books tab.")
            )
            return
        if self._webdav_thread is not None:
            self.statusBar().showMessage(tr("WebDAV is busy…"), 3000)
            return
        self._apply_config()
        self.tabs.setCurrentIndex(2)  # show the log
        n = len(paths)
        msg = (
            tr("Uploading {n} book(s) to WebDAV…") if op == "upload"
            else tr("Downloading {n} book(s) from WebDAV…") if op == "download"
            else tr("Deleting {n} book(s) from WebDAV…")
        )
        self._append_log(msg.format(n=n) + "\n")
        for p in paths:
            self._set_webdav_cell(p, "checking")

        self._webdav_thread = QThread()
        self._webdav_worker = WebDavOpWorker(cfg, paths, op)
        self._webdav_worker.moveToThread(self._webdav_thread)
        self._webdav_thread.started.connect(self._webdav_worker.run)
        self._webdav_worker.status.connect(self._set_webdav_cell)
        self._webdav_worker.log.connect(self._append_log)
        self._webdav_worker.finished.connect(self._webdav_thread.quit)
        self._webdav_thread.finished.connect(self._cleanup_webdav_thread)
        self._webdav_thread.start()

    def _cleanup_webdav_thread(self) -> None:
        if self._webdav_thread is not None:
            self._webdav_thread.wait()
        self._webdav_thread = None
        self._webdav_worker = None

    # ============================================================== results
    def _open_result_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Open xray_data.json"),
            get_xray_base_dir(), tr("JSON files (*.json)"),
        )
        if path:
            self._load_result(path)

    def _load_selected_result(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(self, tr("No selection"), tr("Select a book in the Books tab."))
            return
        jp = output_json_path(paths[0])
        if not os.path.exists(jp):
            QMessageBox.information(self, tr("No result"), tr("No xray_data.json for that book yet."))
            return
        self._load_result(jp)
        self.tabs.setCurrentIndex(4)

    def _load_result(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            QMessageBox.warning(self, tr("Load failed"), str(e))
            return
        self._result_data = data
        title = data.get("book_title") or data.get("book") or tr("Unknown")
        author = data.get("author", "")
        prog = data.get("analysis_progress", 0)
        self.result_title.setText(
            tr("{title} — {author}  ({prog}%)").format(title=title, author=author, prog=prog)
        )

        self.result_tree.clear()

        chars = QTreeWidgetItem([tr("Characters"), str(len(data.get("characters", [])))])
        for c in data.get("characters", []):
            node = QTreeWidgetItem([c.get("name", ""), ""])
            node.setData(0, Qt.ItemDataRole.UserRole, ("character", c))
            chars.addChild(node)
            node.setFirstColumnSpanned(True)
        self.result_tree.addTopLevelItem(chars)

        locs = QTreeWidgetItem([tr("Locations"), str(len(data.get("locations", [])))])
        for loc in data.get("locations", []):
            node = QTreeWidgetItem([loc.get("name", ""), ""])
            node.setData(0, Qt.ItemDataRole.UserRole, ("location", loc))
            locs.addChild(node)
            node.setFirstColumnSpanned(True)
        self.result_tree.addTopLevelItem(locs)

        timeline = QTreeWidgetItem([tr("Timeline"), str(len(data.get("timeline", [])))])
        for ev in data.get("timeline", []):
            label = ev.get("event") or ev.get("description") or str(ev)
            node = QTreeWidgetItem([str(label)[:60], ""])
            node.setData(0, Qt.ItemDataRole.UserRole, ("event", ev))
            timeline.addChild(node)
            node.setFirstColumnSpanned(True)
        self.result_tree.addTopLevelItem(timeline)

        themes = QTreeWidgetItem([tr("Themes"), str(len(data.get("themes", [])))])
        for t in data.get("themes", []):
            if isinstance(t, dict):
                theme_name = t.get("name") or t.get("theme") or tr("Theme")
                node = QTreeWidgetItem([str(theme_name), ""])
                node.setData(0, Qt.ItemDataRole.UserRole, ("theme", t))
            else:
                node = QTreeWidgetItem([str(t), ""])
                node.setData(0, Qt.ItemDataRole.UserRole, ("theme", {"name": str(t), "description": ""}))
            themes.addChild(node)
            node.setFirstColumnSpanned(True)
        self.result_tree.addTopLevelItem(themes)

        meta = QTreeWidgetItem([tr("Summary / Author"), ""])
        meta.setData(
            0, Qt.ItemDataRole.UserRole,
            ("summary", {
                "summary": data.get("summary", ""),
                "author_bio": data.get("author_bio", ""),
            }),
        )
        meta.setFirstColumnSpanned(True)
        self.result_tree.addTopLevelItem(meta)
        self.result_tree.expandToDepth(0)

    def _on_result_item(self, item: QTreeWidgetItem, _column: int) -> None:
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload:
            self.result_detail.clear()
            return
        kind, obj = payload
        if kind == "character":
            lines = [f"# {obj.get('name', '')}\n"]
            descs = obj.get("descriptions", [])
            if descs:
                desc_text = descs[-1].get("text", "") if isinstance(descs[-1], dict) else str(descs[-1])
                lines.append(desc_text)
                lines.append("")
            events = obj.get("events", [])
            if events:
                lines.append(f"### {tr('Events')}\n")
                for ev in events:
                    pct = ev.get("absolute_percent", "?")
                    desc = ev.get("event") or ev.get("description") or ""
                    lines.append(f"* **[{pct}%]** {desc}")
            self.result_detail.setMarkdown("\n".join(lines))
        elif kind == "location":
            descs = obj.get("descriptions", [])
            text = descs[-1].get("text", "") if descs and isinstance(descs[-1], dict) else ""
            self.result_detail.setMarkdown(f"# {obj.get('name', '')}\n\n{text}")
        elif kind == "theme":
            name = obj.get("name") or obj.get("theme") or tr("Theme")
            desc = obj.get("description") or obj.get("text") or ""
            self.result_detail.setMarkdown(f"# {name}\n\n{desc}")
        elif kind == "event":
            self.result_detail.setPlainText(json.dumps(obj, ensure_ascii=False, indent=2))
        elif kind == "summary":
            self.result_detail.setMarkdown(
                f"# {tr('Summary')}\n\n{obj.get('summary', '')}\n\n"
                f"# {tr('Author')}\n\n{obj.get('author_bio', '')}"
            )

    # =============================================================== close
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._proc_thread is not None:
            reply = QMessageBox.question(
                self, tr("Analysis running"),
                tr("Analysis is still running. Stop and quit?"),
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            # Wait for worker cleanup even during a slow provider call.
            self._close_after_stop = True
            self._stop_analysis()
            event.ignore()
            return
        self._apply_config()
        event.accept()


def _create_splash_screen(is_dark: bool) -> QSplashScreen:
    width, height = 300, 160
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded card container
    bg_color = QColor("#1e1f20") if is_dark else QColor("#ffffff")
    border_color = QColor("#444746") if is_dark else QColor("#dadce0")
    text_color = QColor("#e3e3e3") if is_dark else QColor("#1f1f1f")
    sub_color = QColor("#8e918f") if is_dark else QColor("#747775")

    rect = QRectF(0.5, 0.5, width - 1, height - 1)
    path = QPainterPath()
    path.addRoundedRect(rect, 16, 16)
    painter.fillPath(path, bg_color)
    painter.setPen(QPen(border_color, 1))
    painter.drawPath(path)

    # Application icon
    icon_path = os.path.join(_SCRIPT_DIR, "icons", "xray.png")
    if os.path.exists(icon_path):
        icon_pixmap = QPixmap(icon_path).scaled(
            56, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        painter.drawPixmap(int((width - 56) / 2), 22, icon_pixmap)

    # Title
    font = QFont("Segoe UI", 12, QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(text_color)
    painter.drawText(QRect(0, 88, width, 24), Qt.AlignmentFlag.AlignCenter, tr("X-Ray Generator"))

    # Subtitle
    sub_font = QFont("Segoe UI", 9)
    painter.setFont(sub_font)
    painter.setPen(sub_color)
    painter.drawText(QRect(0, 114, width, 20), Qt.AlignmentFlag.AlignCenter, tr("KOReader Plugin"))

    painter.end()

    return QSplashScreen(pixmap, Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint)


def _headless_window() -> tuple[QApplication, "MainWindow"]:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(sys.argv[:1])
    return app, MainWindow(headless=True)


def describe_headless() -> int:
    """Print, as one JSON line, the settings Generate X-Ray would use now."""
    _app, window = _headless_window()
    print(json.dumps(window.describe_settings(), ensure_ascii=False), flush=True)
    return 0


def run_headless(paths: list[str]) -> int:
    """Run the Generate X-Ray button's batch for ``paths`` with the saved settings.

    Returns 0 when every book succeeded, 1 when any failed, 2 when it couldn't start.
    """
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        print(f"EPUB not found: {missing[0]}", file=sys.stderr, flush=True)
        return 2
    app, window = _headless_window()
    if not window._begin_analysis([os.path.abspath(p) for p in paths]):
        return 2
    app.exec()
    return 1 if window._failed_books else 0


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--describe":
        sys.exit(describe_headless())
    if len(sys.argv) > 1 and sys.argv[1] == "--generate":
        if len(sys.argv) < 3:
            print("Usage: generator_gui.py --generate BOOK.epub [BOOK.epub ...]", file=sys.stderr)
            sys.exit(2)
        sys.exit(run_headless(sys.argv[2:]))
    if sys.platform == "win32":
        try:
            import ctypes
            # Explicit AppUserModelID ensures Windows taskbar displays the app's icon
            # instead of grouping under generic python.exe / pythonw.exe.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("koreader.xray.generator")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("X-Ray Generator")
    icon_path = os.path.join(_SCRIPT_DIR, "icons", "xray.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    # Fast splash screen for sub-100ms visual response
    prefs = calibre_browser._load_preferences()
    is_dark = bool(prefs.get("is_dark", False))
    splash = _create_splash_screen(is_dark)
    splash.show()
    app.processEvents()

    # Block mouse-wheel scrolling from editing spin box / combo box values.
    wheel_guard = _WheelGuard(app)
    app.installEventFilter(wheel_guard)
    # Apply Material Design 3 theme
    md3_theme.apply_theme(app, is_dark)
    window = MainWindow()
    if os.path.exists(icon_path):
        window.setWindowIcon(QIcon(icon_path))
    window.show()
    splash.finish(window)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
