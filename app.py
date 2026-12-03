#!/usr/bin/env python3
# ============================================================
# EX DOWNLOADER — desktop entry point
# Starts the local API server, then opens a NATIVE desktop
# window (pywebview) showing the HTML UI. Nothing opens in
# Chrome/Google — the app owns its own window, which is what
# you want when packaging everything into a single .exe.
#
# Run:            python app.py
# Build the exe:  build_exe.bat   (Windows)
# ============================================================

import sys
import threading
import time

import server


class Api:
    """Methods callable from the page as pywebview.api.<name>()."""
    _window = None

    def minimize(self):
        Api._window.minimize()

    def close(self):
        Api._window.destroy()


def round_corners(window, radius=18):
    """Round the borderless window (Windows).

    Windows 11: let DWM round it natively (anti-aliased, no leftover border).
    Older Windows: clip the window to a rounded region instead.
    """
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = int(window.native.Handle.ToInt64())
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

        build = sys.getwindowsversion().build
        if build >= 22000:
            try:
                dwm = ctypes.windll.dwmapi
                pref = ctypes.c_int(2)  # DWMWCP_ROUND
                hr1 = dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
                none = ctypes.c_uint(0xFFFFFFFE)  # DWMWA_COLOR_NONE: no border line
                dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(none), 4)
                if hr1 == 0:
                    # native radius is ~8px; make the page match it
                    window.evaluate_js(
                        "document.documentElement.style.setProperty('--r','8px')")
                    return
            except Exception:
                pass

        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        try:
            dpi = user32.GetDpiForWindow(hwnd) or 96
        except Exception:
            dpi = 96
        d = int(radius * dpi / 96) * 2
        rgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, d, d)
        user32.SetWindowRgn(hwnd, rgn, True)
        # The region does the rounding; drop the page's own rounded border so
        # no thin line is left poking out at the corners.
        try:
            window.evaluate_js(
                "document.documentElement.style.setProperty('--r','0px');"
                "document.querySelector('.card').style.border='0';")
        except Exception:
            pass
    except Exception as exc:
        print(f"Could not round the window corners: {exc}")


def main():
    srv = server.start_server()
    if srv is None:
        sys.exit("Could not bind a local port.")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"EX DOWNLOADER running at {url}")

    try:
        import webview
    except ImportError:
        webview = None

    if webview is not None:
        try:
            window = webview.create_window(
                "EX DOWNLOADER",
                url,
                width=620,
                height=920,  # no native title bar any more; fits the tallest UI state
                resizable=False,
                frameless=True,   # no native title bar: controls live inside the app
                easy_drag=False,  # only the .pywebview-drag-region strip moves the window
                background_color="#151617",
                js_api=Api(),
            )
            Api._window = window
            def _round():
                round_corners(window)
                # re-apply once the window has settled (DPI scaling can resize it)
                threading.Timer(0.5, lambda: round_corners(window)).start()

            window.events.shown += _round
            window.events.resized += lambda w, h: round_corners(window)
            webview.start()  # blocks until the window is closed
            return
        except Exception as exc:
            print(f"Native window unavailable ({exc}) — falling back to the browser.")

    # Fallback (e.g. pywebview not installed): still usable in a browser.
    import webbrowser
    webbrowser.open(url)
    print("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
