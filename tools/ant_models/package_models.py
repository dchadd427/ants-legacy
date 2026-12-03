#!/usr/bin/env python3
"""Package built 3D Ants models (.glb) into deterministic .zip bundles.

Produces three archives inside ``--models-dir``:
  - ``ants_3d_models.zip``: all 6 ant units (``ants/<cls>.glb``) + all 216 map items
    (``items/<id>.glb``) + ``README.txt``
  - ``ants_units_3d.zip``: all 6 ant units (``ants/<cls>.glb``) + ``README.txt``
  - ``ants_items_3d.zip``: all 216 map items (``items/<id>.glb``) + ``README.txt``

Usage:
  python3 tools/ant_models/package_models.py --models-dir test_3d/models
"""
from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence, Tuple

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

try:
    from .build_all import ANT_CLASSES
    from .map_items import MAP_ITEM_SPECS
except ImportError:
    from build_all import ANT_CLASSES  # type: ignore
    from map_items import MAP_ITEM_SPECS  # type: ignore

DEFAULT_MODELS_DIR = THIS_DIR / "models"
ZIP_DATE_TIME: Tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)
ZIP_COMPRESS_TYPE = zipfile.ZIP_DEFLATED
ZIP_COMPRESS_LEVEL = 6

ALL_ZIP_NAME = "ants_3d_models.zip"
UNITS_ZIP_NAME = "ants_units_3d.zip"
ITEMS_ZIP_NAME = "ants_items_3d.zip"


def _build_readme(bundle_title: str, ant_count: int, item_count: int) -> bytes:
    """Return deterministic UTF-8 README.txt bytes for a 3D model bundle."""
    lines = [
        f"Ants (1998) — Stylized 3D Models ({bundle_title})",
        "=" * 56,
        "",
        "Format: Binary glTF 2.0 (.glb), Y-up, grounded at Y = 0.",
        "Compatible with Blender, Godot, Unity, Three.js, and any glTF 2.0 viewer.",
        "",
        "Contents:",
    ]
    if ant_count:
        lines.append(f"  ants/   — {ant_count} articulated ant unit models (.glb) with animation clips")
    if item_count:
        lines.append(f"  items/  — {item_count} map item models (.glb) (food, plants, toys, rocks, hills)")
    lines.extend([
        "",
        "Generated procedurally by tools/ant_models/.",
        "",
    ])
    return "\n".join(lines).encode("utf-8")


def _write_deterministic_zip(out_path: Path, entries: Mapping[str, bytes]) -> Path:
    """Write a byte-deterministic ZIP archive from ``{arcname: raw_bytes}``."""
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    try:
        with zipfile.ZipFile(
            tmp_path,
            mode="w",
            compression=ZIP_COMPRESS_TYPE,
            compresslevel=ZIP_COMPRESS_LEVEL,
        ) as zf:
            for arcname in sorted(entries):
                info = zipfile.ZipInfo(filename=arcname, date_time=ZIP_DATE_TIME)
                info.compress_type = ZIP_COMPRESS_TYPE
                info.create_system = 3  # Unix
                info.external_attr = 0o644 << 16
                zf.writestr(
                    info,
                    entries[arcname],
                    compress_type=ZIP_COMPRESS_TYPE,
                    compresslevel=ZIP_COMPRESS_LEVEL,
                )
        os.replace(tmp_path, out_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return out_path


def package_models(
    models_dir: os.PathLike[str] | str = DEFAULT_MODELS_DIR,
    *,
    expected_ants: Optional[Sequence[str]] = None,
    expected_items: Optional[Sequence[str]] = None,
) -> Dict[str, Path]:
    """Build all three deterministic .zip bundles inside ``models_dir``.

    Verifies that every expected ant and map-item ``.glb`` file exists and is non-empty.
    Raises ``FileNotFoundError`` if any expected ``.glb`` is missing or empty.
    """
    root = Path(models_dir)
    ant_ids = sorted(ANT_CLASSES if expected_ants is None else expected_ants)
    item_ids = sorted(
        (spec.id for spec in MAP_ITEM_SPECS) if expected_items is None else expected_items
    )

    missing: list[str] = []
    ant_entries: Dict[str, bytes] = {}
    for cls_name in ant_ids:
        src = root / f"{cls_name}.glb"
        if not src.is_file() or src.stat().st_size == 0:
            missing.append(str(src))
        else:
            ant_entries[f"ants/{cls_name}.glb"] = src.read_bytes()

    item_entries: Dict[str, bytes] = {}
    items_dir = root / "items"
    for item_id in item_ids:
        src = items_dir / f"{item_id}.glb"
        if not src.is_file() or src.stat().st_size == 0:
            missing.append(str(src))
        else:
            item_entries[f"items/{item_id}.glb"] = src.read_bytes()

    if missing:
        preview = ", ".join(missing[:10])
        suffix = f" (+{len(missing) - 10} more)" if len(missing) > 10 else ""
        raise FileNotFoundError(
            f"Missing or empty .glb model file(s) ({len(missing)} total): {preview}{suffix}"
        )

    all_entries: Dict[str, bytes] = {
        "README.txt": _build_readme(
            f"All {len(ant_ids) + len(item_ids)} Models",
            len(ant_ids),
            len(item_ids),
        ),
        **ant_entries,
        **item_entries,
    }
    units_entries: Dict[str, bytes] = {
        "README.txt": _build_readme(f"{len(ant_ids)} Ant Units", len(ant_ids), 0),
        **ant_entries,
    }
    items_only_entries: Dict[str, bytes] = {
        "README.txt": _build_readme(f"{len(item_ids)} Map Items", 0, len(item_ids)),
        **item_entries,
    }

    return {
        ALL_ZIP_NAME: _write_deterministic_zip(root / ALL_ZIP_NAME, all_entries),
        UNITS_ZIP_NAME: _write_deterministic_zip(root / UNITS_ZIP_NAME, units_entries),
        ITEMS_ZIP_NAME: _write_deterministic_zip(root / ITEMS_ZIP_NAME, items_only_entries),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Package built 3D Ants .glb models into deterministic .zip bundles."
    )
    parser.add_argument(
        "--models-dir",
        default=str(DEFAULT_MODELS_DIR),
        help="Directory containing <cls>.glb and items/<id>.glb (default: tools/ant_models/models)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress summary output on stdout",
    )
    args = parser.parse_args(argv)

    try:
        outputs = package_models(args.models_dir)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        for name, path in outputs.items():
            size_kb = path.stat().st_size / 1024.0
            print(f"packaged {name} ({size_kb:.1f} KiB) -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
