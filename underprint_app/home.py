"""The names the system files this app's settings and data folder under."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication

NAMES = ("MoAndTheMonkeys", "Underprint")  # the organisation and the app


def settle() -> None:
    """Said to Qt before anything reads a setting."""
    QCoreApplication.setOrganizationName(NAMES[0])
    QCoreApplication.setApplicationName(NAMES[1])
