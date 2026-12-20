"""Tests for stormworks_mcp.paths with a synthetic Stormworks tree."""

import os
import tempfile
import unittest
from pathlib import Path


class PathsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {k: os.environ.get(k) for k in ("SW_STORMWORKS_USER", "SW_STORMWORKS_ROM")}
        root = Path(tempfile.mkdtemp(prefix="swmcp-"))
        self.root = root
        steamapps = root / "steamapps"
        user = (steamapps / "compatdata" / "573090" / "pfx" / "drive_c" / "users"
                / "steamuser" / "AppData" / "Roaming" / "Stormworks")
        (user / "saves" / "my save").mkdir(parents=True)
        (user / "saves" / "my save" / "scene.xml").write_text(
            "<scene>\n\t\t<active_playlists>\n\t\t</active_playlists>\n</scene>\n"
        )
        (user / "data" / "vehicles").mkdir(parents=True)
        (user / "data" / "vehicles" / "my boat.xml").write_text("<vehicle/>")
        (user / "data" / "vehicles" / "other craft.xml").write_text("<vehicle/>")
        (user / "saves" / "no-scene-here").mkdir()
        rom = steamapps / "common" / "Stormworks" / "rom" / "data"
        (rom / "missions").mkdir(parents=True)

        os.environ["SW_STORMWORKS_USER"] = str(user)
        os.environ["SW_STORMWORKS_ROM"] = str(rom)

        import importlib
        import stormworks_mcp.paths as paths
        importlib.reload(paths)
        self.paths = paths

    def tearDown(self) -> None:
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_user_folder(self) -> None:
        self.assertEqual(self.paths.user_folder(), self.root / "steamapps" / "compatdata"
                         / "573090" / "pfx" / "drive_c" / "users" / "steamuser"
                         / "AppData" / "Roaming" / "Stormworks")

    def test_list_saves_skips_dir_without_scene(self) -> None:
        self.assertEqual(self.paths.list_saves(), ["my save"])

    def test_scene_xml(self) -> None:
        p = self.paths.scene_xml("my save")
        self.assertTrue(p.is_file())
        with self.assertRaises(self.paths.StormworksNotFound):
            self.paths.scene_xml("missing save")

    def test_vehicle_library(self) -> None:
        self.assertEqual(self.paths.vehicle_library(), ["my boat", "other craft"])

    def test_rom_derivation_from_user_folder(self) -> None:
        os.environ.pop("SW_STORMWORKS_ROM")
        import importlib
        importlib.reload(self.paths)
        rom = self.paths.rom_data()
        self.assertEqual(rom, self.root / "steamapps" / "common" / "Stormworks" / "rom" / "data")

    def test_missing_user_folder_raises(self) -> None:
        os.environ["SW_STORMWORKS_USER"] = str(self.root / "nope")
        import importlib
        importlib.reload(self.paths)
        with self.assertRaises(self.paths.StormworksNotFound):
            self.paths.user_folder()


if __name__ == "__main__":
    unittest.main()