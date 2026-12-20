"""Locate Stormworks install/user directories across platforms.

Resolution order for the user folder (saves, vehicle library):
  1. ``SW_STORMWORKS_USER`` environment variable.
  2. Linux/Proton: ``~/.steam/steam`` or ``~/.local/share/Steam``
     ``steamapps/compatdata/573090/pfx/drive_c/users/steamuser/AppData/Roaming/Stormworks``
  3. Windows: ``%APPDATA%/Stormworks``.

The ROM data folder (where addons/missions live) is derived from the Steam
root found next to the user folder, or from ``SW_STORMWORKS_ROM``.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "573090"
_USER_SUBPATH = Path(
    "steamapps/compatdata/{app}/pfx/drive_c/users/steamuser/AppData/Roaming/Stormworks"
).__str__().replace("{app}", APP_ID)


class StormworksNotFound(FileNotFoundError):
    """Raised when no Stormworks installation can be located."""


def user_folder() -> Path:
    """Return the Stormworks user folder (contains saves/ and data/vehicles/)."""
    env = os.environ.get("SW_STORMWORKS_USER")
    if env:
        p = Path(env).expanduser()
        if p.is_dir():
            return p
        raise StormworksNotFound(f"SW_STORMWORKS_USER points to a missing folder: {p}")

    home = Path.home()
    candidates = [
        home / ".steam" / "steam" / "steamapps" / "compatdata" / APP_ID
        / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Roaming" / "Stormworks",
        home / ".local" / "share" / "Steam" / "steamapps" / "compatdata" / APP_ID
        / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Roaming" / "Stormworks",
    ]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "Stormworks")
    candidates.append(home / ".config" / "Stormworks")

    for cand in candidates:
        if cand.is_dir():
            return cand
    tried = "\n  ".join(str(c) for c in candidates)
    raise StormworksNotFound(
        "Could not locate the Stormworks user folder. Looked in:\n  "
        + tried
        + "\nSet SW_STORMWORKS_USER to override."
    )


def _steam_root_from_user_folder(folder: Path) -> Path | None:
    """Return the enclosing 'steamapps' directory of a user-folder path."""
    parts = list(folder.parts)
    for i, name in enumerate(parts):
        if name == "steamapps":
            return Path(*parts[: i + 1])
    return None


def rom_data() -> Path:
    """Return the game's ROM data folder (rom/data, where addons/missions go)."""
    env = os.environ.get("SW_STORMWORKS_ROM")
    if env:
        p = Path(env).expanduser()
        if p.is_dir():
            return p
        raise StormworksNotFound(f"SW_STORMWORKS_ROM points to a missing folder: {p}")

    root = _steam_root_from_user_folder(user_folder())
    if root is not None:
        p = root / "common" / "Stormworks" / "rom" / "data"
        if p.is_dir():
            return p
    raise StormworksNotFound(
        "Could not locate Stormworks ROM data "
        "(expected <steamapps>/common/Stormworks/rom/data). Set SW_STORMWORKS_ROM."
    )


def saves_dir() -> Path:
    return user_folder() / "saves"


def list_saves() -> list[str]:
    """Names of save folders that contain a scene.xml."""
    d = saves_dir()
    if not d.is_dir():
        return []
    return sorted(
        p.name for p in d.iterdir() if p.is_dir() and (p / "scene.xml").is_file()
    )


def scene_xml(save_name: str | None = None) -> Path:
    """Path to a save's scene.xml (default: the only/first save)."""
    d = saves_dir()
    if save_name is not None:
        p = d / save_name / "scene.xml"
        if not p.is_file():
            raise StormworksNotFound(f"No scene.xml for save '{save_name}' in {d}")
        return p
    names = list_saves()
    if not names:
        raise StormworksNotFound(f"No saves found in {d}")
    return d / names[0] / "scene.xml"


def vehicle_library() -> list[str]:
    """Saved vehicle names (file stems under data/vehicles) usable with spawnVehicle."""
    d = user_folder() / "data" / "vehicles"
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.xml"))