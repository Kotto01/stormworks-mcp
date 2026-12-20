"""Tests for the environment-mod installer (scene.xml injection + rom copy)."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "install_env_mod", REPO / "tools" / "install_env_mod.py"
)
iem = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(iem)

SCENE = """<?xml version="1.0" encoding="UTF-8"?>
<scene version="4">
\t\t<active_playlists>
\t\t\t<playlist_name value="rom/data/missions/default_cargo"/>
\t\t</active_playlists>
\t\t<active_mods>
\t\t\t<mod_path value="S:\\workshop\\content\\573090\\3358440146"/>
\t\t</active_mods>
</scene>
"""


class InjectTests(unittest.TestCase):
    def test_inject_adds_reference(self) -> None:
        new, changed = iem.inject_playlist(SCENE, iem.ROM_REF)
        self.assertTrue(changed)
        self.assertIn(f'<playlist_name value="{iem.ROM_REF}"/>', new)
        # original entry preserved
        self.assertIn('value="rom/data/missions/default_cargo"', new)

    def test_inject_idempotent(self) -> None:
        new, changed = iem.inject_playlist(SCENE, iem.ROM_REF)
        again, changed2 = iem.inject_playlist(new, iem.ROM_REF)
        self.assertFalse(changed2)
        self.assertEqual(again, new)

    def test_inject_requires_active_playlists(self) -> None:
        with self.assertRaises(ValueError):
            iem.inject_playlist("<scene></scene>", iem.ROM_REF)

    def test_remove_round_trip(self) -> None:
        new, changed = iem.inject_playlist(SCENE, iem.ROM_REF)
        back, changed2 = iem.remove_playlist(new, iem.ROM_REF)
        self.assertTrue(changed2)
        self.assertNotIn(iem.ROM_REF, back)
        self.assertIn('value="rom/data/missions/default_cargo"', back)
        _, changed3 = iem.remove_playlist(back, iem.ROM_REF)
        self.assertFalse(changed3)

    def test_proton_path(self) -> None:
        self.assertEqual(
            iem.to_proton_path(Path("/home/x/proj/playlist")),
            "Z:/home/x/proj/playlist",
        )


class InstallE2ETests(unittest.TestCase):
    """Full install via the CLI against a synthetic Stormworks tree."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="swmcp-install-"))
        steamapps = self.root / "steamapps"
        self.user = (steamapps / "compatdata" / "573090" / "pfx" / "drive_c" / "users"
                     / "steamuser" / "AppData" / "Roaming" / "Stormworks")
        (self.user / "saves" / "my save").mkdir(parents=True)
        (self.user / "saves" / "my save" / "scene.xml").write_text(SCENE)
        self.rom = steamapps / "common" / "Stormworks" / "rom" / "data"
        (self.rom / "missions").mkdir(parents=True)
        self.env = dict(os.environ)
        self.env["SW_STORMWORKS_USER"] = str(self.user)
        self.env["SW_STORMWORKS_ROM"] = str(self.rom)
        self.env["PYTHONPATH"] = str(REPO / "src")

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(REPO / "tools" / "install_env_mod.py"), *args],
            capture_output=True, text=True, env=self.env, timeout=30,
        )

    def test_install_then_uninstall(self) -> None:
        scene = self.user / "saves" / "my save" / "scene.xml"

        # dry run changes nothing
        r = self._run("--all", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(iem.ROM_REF, scene.read_text())

        # real install
        r = self._run("--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(iem.ROM_REF, scene.read_text())
        dest = self.rom / "missions" / "sw_bridge"
        self.assertTrue((dest / "playlist.xml").is_file())
        self.assertTrue((dest / "script.lua").is_file())
        self.assertTrue((self.user / "saves" / "my save" / "scene.xml.bak").is_file())
        bak = (self.user / "saves" / "my save" / "scene.xml.bak").read_text()
        self.assertNotIn(iem.ROM_REF, bak)  # backup predates the change

        # idempotent re-install
        r = self._run("--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(iem.ROM_REF, scene.read_text())
        self.assertEqual(scene.read_text().count(iem.ROM_REF), 1)

        # list shows installed
        r = self._run("--list")
        self.assertIn("[x] my save", r.stdout)

        # uninstall + purge
        r = self._run("--all", "--uninstall", "--purge")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(iem.ROM_REF, scene.read_text())
        self.assertFalse(dest.is_dir())

    def test_install_single_save(self) -> None:
        r = self._run("--save", "my save")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self._run("--save", "ghost save")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()