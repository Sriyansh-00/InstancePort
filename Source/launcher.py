"""InstancePort entry point. No network traffic until the user tests a connection."""

import sys
from pathlib import Path

# Running this file directly in VS Code uses this checkout's Python source.
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))


def start():
    if "--check-https" in sys.argv:
        import httpx

        try:
            with httpx.Client():
                pass  # Construct the actual HTTPS transport without opening a connection.
        except Exception:
            sys.exit(3)
        return
    if "--connections" not in sys.argv and "--native" not in sys.argv:
        from snmigrate.ui.studio import main

        main()
        return
    import keyring
    from keyring.backends.Windows import WinVaultKeyring
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from snmigrate.ui.desktop import Window, logo

    keyring.set_keyring(WinVaultKeyring())
    app = QApplication(sys.argv)
    app.setWindowIcon(logo())
    window = Window()
    if "--self-test" in sys.argv:
        QTimer.singleShot(
            100,
            lambda: app.exit(
                0
                if len(window.cards) == 2 and not window.windowIcon().pixmap(32, 32).isNull()
                else 1
            ),
        )
    else:
        window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    start()
