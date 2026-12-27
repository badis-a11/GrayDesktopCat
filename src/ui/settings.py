"""Settings dialog for GrayDesktopCat."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from src.utils.config import DEFAULT_SETTINGS, Config
from src.utils import startup as windows_startup


class SettingsDialog(QDialog):
    """Edit pet appearance and behavior; changes apply immediately after Save."""

    def __init__(self, config: Config, on_apply: Callable[[], None], parent=None):
        super().__init__(parent)
        self.config = config
        self._on_apply = on_apply
        self.setWindowTitle("GrayDesktopCat Settings")
        self.setModal(True)
        self.setMinimumWidth(430)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        intro = QLabel(
            "Changes take effect as soon as you save. Scale multiplies the extracted "
            "240×280 sprites; positions are saved automatically when you drag the cat."
        )
        intro.setWordWrap(True)
        intro.setObjectName("settingsIntro")
        root.addWidget(intro)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(0.5, 2.0)
        self.scale_spin.setSingleStep(0.05)
        self.scale_spin.setDecimals(2)
        self.scale_spin.setSuffix(" ×")
        self.scale_spin.setToolTip("Size of the cat on screen (1.0 = 240×280 pixels)")

        self.fps_spin = QDoubleSpinBox()
        self.fps_spin.setRange(0.25, 3.0)
        self.fps_spin.setSingleStep(0.05)
        self.fps_spin.setDecimals(2)
        self.fps_spin.setSuffix(" ×")
        self.fps_spin.setToolTip("Animation speed multiplier")

        self.walk_speed_spin = QSpinBox()
        self.walk_speed_spin.setRange(10, 240)
        self.walk_speed_spin.setSingleStep(5)
        self.walk_speed_spin.setSuffix(" px/s")
        self.walk_speed_spin.setToolTip("How fast the cat wanders across the screen")

        self.sleep_after_spin = QSpinBox()
        self.sleep_after_spin.setRange(10, 600)
        self.sleep_after_spin.setSingleStep(5)
        self.sleep_after_spin.setSuffix(" s")
        self.sleep_after_spin.setToolTip("Inactivity before an idle cat curls up for a nap")

        self.auto_wander_check = QCheckBox("Let the cat wander, sit and nap on its own")
        self.always_on_top_check = QCheckBox("Keep the cat above other windows")
        self.startup_check = QCheckBox("Start GrayDesktopCat when Windows starts")
        self.startup_check.setObjectName("startupCheck")

        form.addRow("Size", self.scale_spin)
        form.addRow("Animation speed", self.fps_spin)
        form.addRow("Walk speed", self.walk_speed_spin)
        form.addRow("Nap after", self.sleep_after_spin)
        form.addRow("", self.auto_wander_check)
        form.addRow("", self.always_on_top_check)
        form.addRow("", self.startup_check)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        restore_button = buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        if restore_button is not None:
            restore_button.clicked.connect(self._restore_defaults)
        root.addWidget(buttons)

        self._load_from_config()
        self._load_startup_state()

    # ------------------------------------------------------------------ helpers
    def _load_from_config(self) -> None:
        self.scale_spin.setValue(float(self.config.get("pet.scale", 1.0)))
        self.fps_spin.setValue(float(self.config.get("behavior.fps_scale", 1.0)))
        self.walk_speed_spin.setValue(int(self.config.get("behavior.walk_speed", 60)))
        self.sleep_after_spin.setValue(int(self.config.get("behavior.sleep_after_seconds", 45)))
        self.auto_wander_check.setChecked(bool(self.config.get("behavior.auto_wander", True)))
        self.always_on_top_check.setChecked(bool(self.config.get("pet.always_on_top", True)))

    def _load_startup_state(self) -> None:
        """Show the Windows logon option only where it can actually work."""
        self._startup_supported = bool(windows_startup.is_supported())
        self._startup_initial = False
        if not self._startup_supported:
            self.startup_check.setChecked(False)
            self.startup_check.setEnabled(False)
            self.startup_check.setVisible(False)
            return
        status = windows_startup.get_status()
        self._startup_initial = bool(status.enabled)
        self.startup_check.setChecked(self._startup_initial)
        if status.error:
            self.startup_check.setToolTip(f"Could not read the Windows startup setting: {status.error}")
        else:
            self.startup_check.setToolTip(
                "Launch GrayDesktopCat automatically when you sign in to Windows "
                "(stored in your user account's Run registry key)."
            )

    def _restore_defaults(self) -> None:
        defaults = DEFAULT_SETTINGS
        self.scale_spin.setValue(float(defaults["pet"]["scale"]))
        self.fps_spin.setValue(float(defaults["behavior"]["fps_scale"]))
        self.walk_speed_spin.setValue(int(defaults["behavior"]["walk_speed"]))
        self.sleep_after_spin.setValue(int(defaults["behavior"]["sleep_after_seconds"]))
        self.auto_wander_check.setChecked(bool(defaults["behavior"]["auto_wander"]))
        self.always_on_top_check.setChecked(bool(defaults["pet"]["always_on_top"]))

    def _on_save(self) -> None:
        self.config.set("pet.scale", round(self.scale_spin.value(), 2), save=False)
        self.config.set("behavior.fps_scale", round(self.fps_spin.value(), 2), save=False)
        self.config.set("behavior.walk_speed", int(self.walk_speed_spin.value()), save=False)
        self.config.set("behavior.sleep_after_seconds", int(self.sleep_after_spin.value()), save=False)
        self.config.set("behavior.auto_wander", bool(self.auto_wander_check.isChecked()), save=False)
        self.config.set("pet.always_on_top", bool(self.always_on_top_check.isChecked()), save=False)
        save_error: str | None = None
        try:
            self.config.save()
        except OSError as exc:
            save_error = str(exc)

        # The startup entry lives in the registry, not in settings.json.  Only
        # touch it when the user actually changed the checkbox.
        startup_error: str | None = None
        if self._startup_supported and self.startup_check.isChecked() != self._startup_initial:
            ok, error = windows_startup.set_enabled(bool(self.startup_check.isChecked()))
            if ok:
                self._startup_initial = bool(self.startup_check.isChecked())
            else:
                startup_error = error or "Unknown error"

        problems: list[str] = []
        if save_error is not None:
            problems.append(f"Settings apply for this session but could not be saved:\n{save_error}")
        if startup_error is not None:
            problems.append(f"Settings were saved, but the Windows startup option could not be updated:\n{startup_error}")
        if problems:
            QMessageBox.warning(self, "GrayDesktopCat", "\n\n".join(problems))
        self._on_apply()
        self.accept()
