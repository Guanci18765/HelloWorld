"""python -m unittest (im Ordner pc/)"""
import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import streamdeck_bridge as bridge

ROOT = Path(__file__).resolve().parent.parent
SKETCH = (ROOT / "firmware/StreamDeck_ESP32S3/StreamDeck_ESP32S3.ino").read_text(encoding="utf-8")
PINS = [int(p) for p in re.search(r"buttonPins\[\] = \{([^}]+)\}", SKETCH)[1].split(",")]
COMMANDS = re.findall(r'^  "(CMD_\w+)"', SKETCH, re.M)


class SketchMatches(unittest.TestCase):
    def test_every_button_has_an_action(self):
        self.assertEqual(len(COMMANDS), 8)
        for command in COMMANDS:
            known = {**bridge.MUTE_TARGETS, **bridge.MEDIA_KEYS, **bridge.LINKS, **bridge.SCREENS}
            self.assertIn(command, known)

    def test_readme_lists_the_pins_of_the_sketch(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| ([1-8]) \| (\d+) \| \d+ \|", readme, re.M)
        self.assertEqual([int(pin) for _, pin in rows], PINS)

    def test_uuids_match(self):
        for uuid in (bridge.NUS_SERVICE_UUID, bridge.NUS_RX_UUID, bridge.NUS_TX_UUID):
            self.assertIn(uuid.upper(), SKETCH)


class Actions(unittest.TestCase):
    def test_mute_follows_the_default_device(self):
        main, calls = MagicMock(), MagicMock()
        main.GetMute.return_value = 0
        calls.GetMute.return_value = 1
        with patch.object(bridge, "default_endpoints", return_value=[main, calls]) as endpoints:
            bridge.handle_command("CMD_MIC_MUTE")
        endpoints.assert_called_once_with(bridge.MICROPHONE)
        main.SetMute.assert_called_once_with(True, None)
        calls.SetMute.assert_called_once_with(True, None)

    def test_screen_toggles_back_to_both(self):
        with patch.object(bridge.subprocess, "run") as run:
            for command in ("CMD_SCREEN1", "CMD_SCREEN2", "CMD_SCREEN2"):
                bridge.handle_command(command)
        self.assertEqual([c.args[0][1] for c in run.call_args_list], ["/internal", "/external", "/extend"])

    def test_links_and_volume(self):
        with patch.object(bridge.webbrowser, "open") as browser, patch.object(bridge, "keyboard") as keyboard:
            bridge.handle_command("CMD_YOUTUBE")
            bridge.handle_command("CMD_VOL_UP")
        browser.assert_called_once_with(bridge.LINKS["CMD_YOUTUBE"])
        keyboard.tap.assert_called_once_with(bridge.Key.media_volume_up)


if __name__ == "__main__":
    unittest.main()
