#!/usr/bin/env python3
"""Install the sw_bridge environment mod into Stormworks.

What it does:
  1. Copies ingame/sw_bridge/{playlist.xml,script.lua} into the game's ROM
     data folder: <rom>/missions/sw_bridge/  (default location for addons).
  2. Adds one playlist reference to each save's scene.xml inside
     <active_playlists>:  <playlist_name value="rom/data/missions/sw_bridge"/>
     (scene.xml.bak is created once, before the first modification).

Options:
  --list                 list saves and whether the bridge is installed
  --save NAME            target one save (repeatable; default: all saves)
  --all                  target every save (same as the default)
  --dry-run              show what would change, touch nothing
  --uninstall            remove the playlist references
  --purge                with --uninstall: also delete the rom copy
  --dev                  reference the repo folder directly via a Z: path
                         (Proton) instead of copying into rom/data —
                         edits to script.lua apply on the next save reload
  --user PATH            override the Stormworks user folder
  --rom PATH             override the game's ROM data folder

The game should be closed while installing (scene.xml is rewritten on save).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "ingame" / "sw_bridge"
ROM_REF = "rom/data/missions/sw_bridge"
ROM_SUBDIR = Path("missions") / "sw_bridge"

sys.path.insert(0, str(REPO_ROOT / "src"))
from stormworks_mcp import paths  # noqa: E402

PLAYLIST_LINE = '\t\t\t<playlist_name value="{ref}"/>'


def inject_playlist(scene_text: str, ref: str) -> tuple[str, bool]:
    """Insert the playlist reference before </active_playlists>. Idempotent."""
    if f'value="{ref}"' in scene_text:
        return scene_text, False
    m = re.search(r"</active_playlists>", scene_text)
    if not m:
        raise ValueError("scene.xml has no <active_playlists> section")
    line = PLAYLIST_LINE.format(ref=ref)
    return scene_text[: m.start()] + line + "\n" + scene_text[m.start():], True


def remove_playlist(scene_text: str, ref: str) -> tuple[str, bool]:
    """Remove the playlist reference line. Idempotent."""
    pattern = re.compile(
        r"[ \t]*<playlist_name value=\"" + re.escape(ref) + r"\"/>\r?\n?"
    )
    new = pattern.sub("", scene_text)
    return new, new != scene_text


def to_proton_path(p: Path) -> str:
    """Host POSIX path -> Proton Z: path (Z: maps to /)."""
    return "Z:" + str(p)


def game_running() -> bool:
    try:
        out = subprocess.run(
            ["pgrep", "-f", "stormworks64"], capture_output=True, text=True, timeout=5
        )
        return out.returncode == 0 and bool(out.stdout.strip())
    except Exception:
        return False


def cmd_list(user: Path) -> int:
    saves = paths.list_saves()
    print(f"User folder: {user}")
    if not saves:
        print("No saves found.")
        return 0
    ref = ROM_REF
    for name in saves:
        scene = user / "saves" / name / "scene.xml"
        installed = ref in scene.read_text(encoding="utf-8", errors="replace")
        print(f"  {'[x]' if installed else '[ ]'} {name}")
    return 0


def install(args) -> int:
    user = paths.user_folder()
    saves_dir = user / "saves"
    if not saves_dir.is_dir():
        print(f"No saves folder at {saves_dir}", file=sys.stderr)
        return 1

    all_names = paths.list_saves()
    if args.save:
        targets = args.save
        missing = [n for n in targets if n not in all_names]
        if missing:
            print(f"Unknown save(s): {', '.join(missing)}", file=sys.stderr)
            print(f"Available: {', '.join(all_names)}", file=sys.stderr)
            return 1
    else:
        targets = all_names
    if not targets:
        print("No saves found.", file=sys.stderr)
        return 1

    if args.dev:
        ref = to_proton_path(SRC_DIR / "playlist")
        print(f"Dev mode: referencing {ref} (no copy into rom/data)")
    else:
        ref = ROM_REF

    if game_running():
        print("WARNING: Stormworks appears to be running — close it before "
              "the save loads the playlist, or scene.xml may be overwritten.")

    rc = 0
    for name in targets:
        scene = saves_dir / name / "scene.xml"
        text = scene.read_text(encoding="utf-8")
        if args.uninstall:
            new, changed = remove_playlist(text, ref)
            action = "remove reference" if changed else "already removed"
        else:
            new, changed = inject_playlist(text, ref)
            action = "add reference" if changed else "reference already present"

        print(f"{name}: {action}")
        if args.dry_run:
            continue

        if not args.uninstall and not args.dev:
            dest = paths.rom_data() / ROM_SUBDIR
            dest.mkdir(parents=True, exist_ok=True)
            for fname in ("playlist.xml", "script.lua"):
                shutil.copyfile(SRC_DIR / fname, dest / fname)
            print(f"  copied sw_bridge -> {dest}")

        if changed:
            bak = scene.with_suffix(".xml.bak")
            if not bak.exists():
                shutil.copyfile(scene, bak)
                print(f"  backup -> {bak}")
            scene.write_text(new, encoding="utf-8")

    if args.uninstall and args.purge and not args.dev:
        dest = paths.rom_data() / ROM_SUBDIR
        if dest.is_dir():
            shutil.rmtree(dest)
            print(f"purged {dest}")

    if not args.dry_run and not args.uninstall:
        print("\nDone. Start Stormworks and load the save; the bridge announces "
              "itself in chat when it attaches.")
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="list saves + install state")
    ap.add_argument("--save", action="append", default=None,
                    help="target save name (repeatable)")
    ap.add_argument("--all", action="store_true", help="target every save (default)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--purge", action="store_true", help="with --uninstall: delete rom copy")
    ap.add_argument("--dev", action="store_true",
                    help="reference the repo folder via Z: path instead of copying")
    ap.add_argument("--user", default=None, help="override user folder")
    ap.add_argument("--rom", default=None, help="override ROM data folder")
    args = ap.parse_args(argv)

    if args.user:
        os.environ["SW_STORMWORKS_USER"] = args.user
    if args.rom:
        os.environ["SW_STORMWORKS_ROM"] = args.rom

    try:
        user = paths.user_folder()
    except paths.StormworksNotFound as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.list:
        return cmd_list(user)
    return install(args)


if __name__ == "__main__":
    raise SystemExit(main())