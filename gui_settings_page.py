"""gui_settings_page.py - Settings page: the glue between the page and the window.
The window's methods for it, moved out of gui.py (2026-10-26); MainWindow inherits them as SettingsPageMixin."""
import config
import gui_settings
import settings
from gui_common import (
    CHATTERBOX_CLIENT_KEYS,
    CHATTERBOX_KEYS,
    KOKORO_CLIENT_KEYS,
    KOKORO_KEYS,
    RVC_KEYS,
    SPEAKER_KEYS,
    ask_yes_no,
)


class SettingsPageMixin:
    """Settings page: the glue between the page and the window (the methods of MainWindow that belong to it)."""

    # -- Settings page -------------------------------------------------------------------------------
    def _settings_page(self):
        self.settings_page = gui_settings.SettingsPage(
            self.settings_store, confirm=lambda text: ask_yes_no(self, "Settings", text)
        )
        self.settings_page.saved.connect(self.settings_saved)
        self.settings_page.test_voice.connect(self.test_voice)
        return self.settings_page

    def settings_saved(self, changed):
        """Do now what a saved change needs: the speaking voice, her real voice, a note about the rest."""
        for key, attribute in SPEAKER_KEYS.items():
            if key in changed:
                setattr(self.speaker, attribute, getattr(config, key))
        for key, attribute in KOKORO_CLIENT_KEYS.items():
            if key in changed and self.kokoro is not None:
                setattr(self.kokoro, attribute, getattr(config, key))
        for key, attribute in CHATTERBOX_CLIENT_KEYS.items():
            if key in changed and self.chatterbox is not None:
                setattr(self.chatterbox, attribute, getattr(config, key))
        if any(key in changed for key in KOKORO_KEYS):
            self.restart_kokoro()
        if any(key in changed for key in CHATTERBOX_KEYS):
            self.restart_chatterbox()
        if any(key in changed for key in RVC_KEYS):
            self.restart_rvc()
        if "VOICE_DEVICE" in changed:
            self.fill_mic_box()
        if any(settings.BY_KEY[key].when == settings.VOICE_ON for key in changed) and self.voice_button.isChecked():
            self.add_line("(restarting the listener with the new settings...)", "note")
            self.restart_voice()
