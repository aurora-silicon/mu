#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Refuse an image whose ACPI table files AcpiPlatformDxe cannot find.

AcpiPlatformDxe reads the board, SoC and family tables from three firmware
files, named by PcdDeviceAcpiTableStorageFile, PcdSocAcpiTableStorageFile and
PcdDeviceFamilyAcpiTableStorageFile. It stops at the first one it cannot find,
before it installs any table. A table module built under another FILE_GUID
still builds and still lands in the image, so nothing fails until a Mac starts.

This reads the three GUIDs from AppleSiliconPkg.dec and the files of the built
firmware volume from GenFv's FVMAIN.Fv.txt, and fails when the volume holds the
driver but not all three files.

Ways this check can be wrong:

  - A platform sets one of the three PCDs to a value other than the default in
    the .dec. The expected GUID would then be the wrong one, so the check stops
    instead of guessing when any .dsc, .dsc.inc, .fdf or .fdf.inc names them.
  - The .dec, the driver's .inf or the volume listing changes shape or is
    missing. Each is an error, never a pass.
  - The listing names a file but not what is in it. A table file with no
    tables in it passes.
  - Only the volume given is read. Tables moved to another volume would fail
    here although the driver searches every volume.
  - An image without AcpiPlatformDxe is not checked: it publishes its tables
    some other way.
"""
import argparse
import re
import sys
import uuid
from pathlib import Path

DEC = "Silicon/Apple/AppleSiliconPkg/AppleSiliconPkg.dec"
DRIVER = "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatformDxe.inf"
PCDS = {
    "PcdDeviceAcpiTableStorageFile": "board",
    "PcdSocAcpiTableStorageFile": "SoC",
    "PcdDeviceFamilyAcpiTableStorageFile": "family",
}
GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def storage_guids(root):
    """The three GUIDs, from the PCD defaults in the package declaration."""
    text = (root / DEC).read_text()
    found = {}
    for pcd in PCDS:
        match = re.search(r"^\s*\w+\." + pcd + r"\s*\|\s*\{([^}]*)\}", text, re.M)
        if not match:
            raise SystemExit(f"error: {DEC} has no default for {pcd}")
        raw = bytes(int(byte, 16) for byte in match.group(1).split(","))
        if len(raw) != 16:
            raise SystemExit(f"error: {pcd} in {DEC} is not a 16-byte GUID")
        found[pcd] = uuid.UUID(bytes_le=raw)
    return found


def overrides(root):
    """Build description files that set one of the three PCDs themselves."""
    hits = []
    for top in ("Platform", "Silicon"):
        for path in sorted((root / top).rglob("*")):
            if path.suffix not in (".dsc", ".fdf", ".inc") or not path.is_file():
                continue
            if any(pcd in path.read_text(errors="replace") for pcd in PCDS):
                hits.append(path.relative_to(root))
    return hits


def driver_guid(root):
    match = re.search(r"^\s*FILE_GUID\s*=\s*(" + GUID + r")", (root / DRIVER).read_text(), re.M)
    if not match:
        raise SystemExit(f"error: {DRIVER} has no FILE_GUID")
    return uuid.UUID(match.group(1))


def volume_files(listing):
    files = {uuid.UUID(match) for match in re.findall(r"^0x[0-9A-Fa-f]+\s+(" + GUID + r")\s*$",
                                                       listing.read_text(), re.M)}
    if not files:
        raise SystemExit(f"error: {listing} lists no files")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--fv-listing", type=Path, required=True,
                        help="GenFv's FVMAIN.Fv.txt of the build to check")
    args = parser.parse_args()

    hits = overrides(args.source_root)
    if hits:
        raise SystemExit("error: the ACPI storage-file PCDs are set outside the .dec, so the "
                         "expected GUIDs are not known: " + ", ".join(map(str, hits)))
    wanted = storage_guids(args.source_root)
    files = volume_files(args.fv_listing)
    if driver_guid(args.source_root) not in files:
        print("ACPI storage files: not checked, the volume has no AcpiPlatformDxe")
        return
    missing = [f"{PCDS[pcd]} tables ({pcd}, {guid})"
               for pcd, guid in wanted.items() if guid not in files]
    if missing:
        sys.exit("error: AcpiPlatformDxe would stop at start: the volume lacks the "
                 + "; ".join(missing) + ". Check the FILE_GUID of the table module.")
    print("ACPI storage files: board, SoC and family tables present")


if __name__ == "__main__":
    main()
