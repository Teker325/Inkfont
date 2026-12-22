"""Inkfont desktop launcher.

Starts the local server and opens a native window via pywebview when it is
available; otherwise falls back to the default browser.  Passing ``--no-window``
is handy for development and screenshots.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser

# pythonw.exe / a windowed EXE has no console; make prints harmless and UTF-8 safe.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, APP_DIR)

import pipeline  # noqa: E402
import server  # noqa: E402


def _log(message: str) -> None:
    try:
        path = os.path.join(APP_DIR, "inkfont-error.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except OSError:
        pass


class DesktopApi:
    """Small JS bridge used by the native window for real Save-As dialogs."""

    def __init__(self, app: server.App | None = None):
        self.window = None
        self.app = app

    def choose_save_path(self, filename: str = "") -> str:
        import webview  # type: ignore

        if self.window is None:
            return ""
        dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", 20)
        try:
            result = self.window.create_file_dialog(
                dialog,
                save_filename=filename or "inkfont-export",
                file_types=("All files (*.*)",),
            )
        except Exception as exc:  # pragma: no cover - GUI diagnostic
            _log("save dialog failed: " + repr(exc))
            return ""
        if not result:
            return ""
        chosen = result[0] if isinstance(result, (list, tuple)) else str(result)
        if chosen and self.app is not None:
            self.app.allow_export_path(chosen)
        return chosen


def free_port(start: int = 8770) -> int:
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("не удалось найти свободный порт")


def main() -> int:
    parser = argparse.ArgumentParser(description="Inkfont — студия однолинейных шрифтов")
    parser.add_argument("--port", type=int, default=0, help="порт; 0 = найти свободный")
    parser.add_argument("--data", default="", help="папка данных")
    parser.add_argument("--no-window", action="store_true", help="не открывать окно")
    parser.add_argument("--browser", action="store_true", help="открыть в браузере")
    args = parser.parse_args()

    pipeline.bootstrap_libs()
    port = args.port or free_port()
    app = server.App(args.data or None)
    httpd = server.make_server(app, "127.0.0.1", port)
    url = f"http://127.0.0.1:{port}/"
    print(f"[inkfont] {url}")
    print(f"[inkfont] data: {app.store.data_dir}")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def stop():
        try:
            httpd.shutdown()
        except Exception:
            pass
        try:
            httpd.server_close()
        except Exception:
            pass

    if args.no_window:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            stop()
        return 0

    if not args.browser:
        try:
            import webview  # type: ignore

            # Use a dedicated per-app WebView2 profile directory (with non-private mode)
            # so startup never deadlocks on a shared temp folder lock or rmtree cleanup.
            wv_storage = None
            if os.name == "nt":
                base_wv = os.path.join(app.store.data_dir, ".webview2")
                lock_file = os.path.join(base_wv, "EBWebView", "Default", "LOCK")
                in_use = False
                if os.path.isfile(lock_file):
                    try:
                        with open(lock_file, "a"):
                            pass
                    except OSError:
                        in_use = True
                if in_use:
                    wv_storage = os.path.join(app.store.tmp_dir, f"webview2-{os.getpid()}")
                else:
                    wv_storage = base_wv
                os.makedirs(wv_storage, exist_ok=True)

            bridge = DesktopApi(app)
            window = webview.create_window(
                "Inkfont — студия однолинейных шрифтов",
                url,
                width=1460,
                height=940,
                min_size=(1120, 720),
                background_color="#080c11",
                text_select=True,
                js_api=bridge,
            )
            bridge.window = window
            window.events.closed += lambda: threading.Thread(target=stop, daemon=True).start()
            start_kwargs = {}
            if wv_storage:
                start_kwargs["private_mode"] = False
                start_kwargs["storage_path"] = wv_storage
            webview.start(**start_kwargs)
            stop()
            return 0
        except Exception as exc:
            _log("pywebview failed: " + repr(exc) + "\n" + traceback.format_exc())
            print(f"[inkfont] pywebview недоступен ({exc}); открываю браузер")

    webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        try:
            log = os.path.join(APP_DIR, "inkfont-error.log")
            with open(log, "a", encoding="utf-8") as fh:
                fh.write("\n" + time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
                fh.write(traceback.format_exc())
        except OSError:
            pass
        raise
