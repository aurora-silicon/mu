#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Execute AcpiPlatform's device-table and SoC-table loops with real helpers.

The loop preamble (Nv2Armed / UseMadtGicV2m decision), device-table loop,
SoC-table loop, AuroraNv2IsArmed, AppleAcpiStripMadtGicMsiFrames, and the
CPUF/MTP/S0ix admission functions are cut verbatim from AcpiPlatform.c, and
AuraG17GpuDevice.c, AuraJ813DisplayDevice.c and (where the revision has it)
AuraJ813UnifiedDisplay.c, AuraGenericGpuDevice.c, and AuraLps0Publisher.c are
compiled verbatim beside them.  Firmware services (FV2 ReadSection, EL2 NV2
HVC, FreePool, the ACPI table protocol, the ADT, the GCD map) are the modeled
boundary in acpi-table-loop-host.c.  The device SSDTs are compiled with iasl
from Platform/J813BoardPkg/AcpiTables and stored in the J813 order; DBG2,
FACP, DSDT, CSRT, MADT (APIC) and GTDT are fixtures.

Runs: the working tree (every case must pass); pre-Mu #132 (449acad, PR #131),
which decides CSRT/MADT GICv2m solely on Nv2Armed;
the quiet image's source (7ad68eb / 55af0b45, pre-NV2), whose key-off installs
must equal the working tree's byte for byte; 45087b59 / 8b7b45dd, which must
fail with the boot-145 use-after-free and double free; three working-tree
variants that withhold the unified table through a separate branch (free only;
free and clear; free and advance), which must all fail on a default boot; and
two working-tree CSRT-skip mutations (missing CurrentTable = NULL; missing
Instance++), which must fail on UseMadtGicV2m CSRT-skip cases.

Ways the loop can fail, written down before this check (each case names the
failure modes it can expose; U1-U10 are in Docs/j813-unified-display-marker.md):
  F1  a withheld table is freed twice (boot 145: DxeCore Pool.c assert);
  F2  ReadSection is handed a stale, already-freed CurrentTable and writes the
      next table into freed pool (use after free);
  F3  a withheld instance is re-read forever because Instance is not advanced;
  F4  tables after a withheld table are not installed (loop stops or skips);
  F5  a withheld table is installed anyway (marker absent/invalid, CPUF out);
  F6  a valid marker withholds the CPUF table (over-rejection);
  F7  a table read but neither installed nor freed (leak at loop exit);
  F8  an installed table differs from its storage bytes beyond the checksum
      and the G17 range patch, or carries a bad checksum;
  F9  a table installed twice or out of storage order;
  F10 a malformed marker, wrong value, or wrong chip-id admits CPUF;
  F11 the neighbouring withhold branch (N1/MTP/G17/display) regresses;
  F12 the DSDT USB-policy replacement leaks or double-frees, or its failure
      path frees the table twice before aborting;
  F13 the FADT gains LOW_POWER_S0_IDLE_CAPABLE without both aura markers
      (s0ix-v1 == 1 and psci-suspend-v1 == 1), or a malformed marker sets it;
  F14 both markers are set and the installed FADT lacks the flag, or the
      flag is set after the checksum (bad checksum);
  F15 a family or board FADT built with LOW_POWER_S0_IDLE_CAPABLE pre-set
      keeps the bit when either aura marker is absent/malformed, or clearing
      it clobbers neighbouring FADT flags or leaves a bad checksum;
  F16 the dynamic LPS0 (PNP0D80) SSDT is installed without both aura markers,
      withheld when both are set, leaks pool memory, or logs missing-prop
      warnings on default boots;
  F17 the installed AURALPS0 SSDT fails iasl -d disassembly or misses
      PNP0D80 / c4eb40a0-6cd2-11e2-bcfd-0800200c9a66 / 0x7B;
  F18 standalone T8132 fails to set UseMadtGicV2m independently of NV2,
      a native proxy loses CSRT, or standalone installs CSRT or strips
      MADT GICv2m, leaks/UAFs/loops on CSRT skip, or confuses ADT chip-id with
      PcdAppleSocIdentifier;
  F19 non-T8132 chips (T8142, T6031, T6040, T8152, T8103) at bare-metal EL1
      (nv2=off, supported-disarmed, bad-ack) drop CSRT or fail to strip MADT
      GICv2m before checksumming, or trigger UseMadtGicV2m from ADT chip-id;
  F20 non-T8132 chips with FEAT_NV2 armed fail to set UseMadtGicV2m, install
      device or SoC CSRT, strip MADT GICv2m, or disturb non-CSRT tables;
  F21 AuroraNv2IsArmed queries EL2 zero or multiple times, uses wrong HVC
      magic/op, treats CAP_SUPPORTED without CAP_ARMED as armed, or accepts
      CAP_ARMED with a bad ack;
  F22 AppleAcpiStripMadtGicMsiFrames leaves trailing/interior GICv2m subtables,
      corrupts following subtables on compaction, fails to update Length or
      checksum, or alters a MADT that has no GICv2m subtable;
  F23 historical fixture revisions (pre-NV2 quiet-7ad68eb and baseline-45087b59,
      NV2-only pre-mu132-449acad) fail to compile or fail to reflect their own
      revision's verbatim CSRT/MADT/NV2 policy;
  F24 harness extraction drifts from AcpiPlatform.c (missing loop-init, mixed
      UseMadtGicV2m/Nv2Armed between loops, or uncaught CSRT-skip bugs).
Harness-side failure modes, checked here too: the loop text cannot be found
(markers drifted), the extracted loop no longer calls the admission function,
the ReadSection model is not PI-conformant (it follows FwVolReadSection: a
non-NULL *Buffer is filled in place; a truncating fill, which the loop would
overrun, is reported and stops the run), an ASL fixture fails to compile, the
G17 placeholders are not found exactly once.
"""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import struct
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = pathlib.Path('Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c')
DXE = SOURCE.parent
UNITS = {'g17': 'AuraG17GpuDevice.c', 'disp': 'AuraJ813DisplayDevice.c',
         'unified': 'AuraJ813UnifiedDisplay.c', 'generic_gpu': 'AuraGenericGpuDevice.c',
         'lps0': 'AuraLps0Publisher.c'}
ASL = pathlib.Path('Platform/J813BoardPkg/AcpiTables')
HOST = pathlib.Path('Tests/e2e/acpi-table-loop-host.c')
HOST_H = pathlib.Path('Tests/e2e/acpi-table-loop-host.h')
QUIET = '55af0b45c7a28eaf904511bf2a453409195bc1e8'
BASELINE = '8b7b45dd78b8f7ef8b773154417d9836e7127299'
PRE_MU132 = '449acaddf7f5741ae86060d55ff71dd26f4c974b'
MADT_HEADER_LENGTH = 44
MADT_TYPE_GICC = 0x0B
MADT_TYPE_GICD = 0x0C
MADT_TYPE_GIC_MSI_FRAME = 0x0D
MADT_TYPE_GICR = 0x0E

# Boot 147's AURA8170 ranges 3-8 (Windows' allocated resources, GPU.asl order).
REGIONS = [(0x103fff30000, 0x4000), (0x103fffb8000, 0x4000), (0x103fff38000, 0x80000),
           (0x103fff34000, 0x4000), (0x1000249c000, 0x134000), (0x100025d0000, 0x130000)]
FADT_LENGTH = 276                            # ACPI 6.3 FADT
FADT_FLAGS = 112
PWR_BUTTON_BIT = 1 << 4
HW_REDUCED_BIT = 1 << 20
S0IX_BIT = 1 << 21
FAMILY_FADT_FLAGS = HW_REDUCED_BIT | S0IX_BIT | PWR_BUTTON_BIT
OVER_16MIB = (0x10400000000, 0x2000000)      # outside RAM and the other regions
IN_RAM = (0x10100000000, 0x80000)


def table(sig, oem_table_id, body, rev=2):
    length = 36 + len(body)
    hdr = struct.pack('<4sIBB6s8sI4sI', sig.encode(), length, rev, 0, b'APPLE ',
                      oem_table_id, 1, b'APPL', 1)
    raw = bytearray(hdr + body)
    raw[9] = (-sum(raw)) & 0xff
    return bytes(raw)


def madt_gicc(uid, mpidr):
    raw = bytearray(80)
    raw[0] = MADT_TYPE_GICC
    raw[1] = 80
    struct.pack_into('<III', raw, 4, uid, uid, 1)
    struct.pack_into('<Q', raw, 68, mpidr)
    return bytes(raw)


def madt_gicd(base=0x5000000000):
    raw = bytearray(24)
    raw[0] = MADT_TYPE_GICD
    raw[1] = 24
    struct.pack_into('<Q', raw, 8, base)
    raw[20] = 3
    return bytes(raw)


def madt_gicr(base=0x5000040000, length=0x140000):
    return struct.pack('<BBHQI', MADT_TYPE_GICR, 16, 0, base, length)


def madt_gic_v2m(frame_id=0, base=0x00000000FFFFF000, flags=1, spi_count=16, spi_base=160):
    return struct.pack('<BBHIQIH H'.replace(' ', ''),
                       MADT_TYPE_GIC_MSI_FRAME, 24, 0, frame_id, base, flags, spi_count, spi_base)


def madt_table(subtables, oem_table_id=b'APPLEEFI'):
    body = struct.pack('<II', 0, 0) + b''.join(subtables)
    return table('APIC', oem_table_id, body, rev=5)


def madt_subtable_types(blob):
    types, off, end = [], MADT_HEADER_LENGTH, struct.unpack_from('<I', blob, 4)[0]
    assert end == len(blob) and end >= MADT_HEADER_LENGTH
    while off + 2 <= end:
        t, n = blob[off], blob[off + 1]
        assert n >= 2 and off + n <= end
        types.append(t)
        off += n
    assert off == end
    return types


def strip_madt_gic_v2m(blob):
    """Independent model of AppleAcpiStripMadtGicMsiFrames."""
    end = struct.unpack_from('<I', blob, 4)[0]
    assert end == len(blob) and end >= MADT_HEADER_LENGTH
    out = bytearray(blob[:MADT_HEADER_LENGTH])
    off = MADT_HEADER_LENGTH
    while off + 2 <= end:
        t, n = blob[off], blob[off + 1]
        assert n >= 2 and off + n <= end
        if t != MADT_TYPE_GIC_MSI_FRAME:
            out.extend(blob[off:off + n])
        off += n
    struct.pack_into('<I', out, 4, len(out))
    out[9] = 0
    out[9] = (-sum(out)) & 0xff
    return bytes(out)


DEVICE_CSRT = table('CSRT', b'BOARCSRT', b'\x02' * 24, rev=0)
SOC_CSRT = table('CSRT', b'T813AIC3', b'\x03' * 36, rev=0)
SOC_GTDT = table('GTDT', b'APPLEEFI', b'\x04' * 60, rev=3)
MADT_V2M = madt_table([madt_gicc(6, 0x10100), madt_gicc(0, 0x00000),
                       madt_gicd(), madt_gicr(), madt_gic_v2m()])
MADT_V2M_MID = madt_table([madt_gicc(6, 0x10100), madt_gic_v2m(0, 0xFFFFF000, 1, 16, 160),
                           madt_gicc(0, 0x00000), madt_gicd(),
                           madt_gic_v2m(1, 0xFFFFE000, 1, 16, 176), madt_gicr()])
MADT_PLAIN = madt_table([madt_gicc(6, 0x10100), madt_gicc(0, 0x00000),
                         madt_gicd(), madt_gicr()])
SOC_FIXTURES = {
    'v2m': [('CSRT', SOC_CSRT), ('APIC', MADT_V2M), ('GTDT', SOC_GTDT)],
    'v2m-mid': [('CSRT', SOC_CSRT), ('APIC', MADT_V2M_MID), ('GTDT', SOC_GTDT)],
    'plain': [('CSRT', SOC_CSRT), ('APIC', MADT_PLAIN), ('GTDT', SOC_GTDT)],
    'v2m-csrt-last': [('APIC', MADT_V2M), ('GTDT', SOC_GTDT), ('CSRT', SOC_CSRT)],
}


def compile_asl(out):
    aml = {}
    # GPUP (the unified table with the GPU pool, AURA817P) joins the storage
    # file when the tree has it; every case here builds with its gate off.
    # CPUF, DISP, and GPU are retired from the live tree and loaded from QUIET
    # so historical regressions and current fail-closed withholding both run
    # against real compiled AML.
    names = ['CPUF', 'DISP', 'GPU', 'GPUF', 'MTP', 'N1', 'SMCG']
    if (ROOT / ASL / 'GPUP.asl').exists():
        names.insert(names.index('GPUF') + 1, 'GPUP')
    inc_dir = ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'
    for name in names:
        src = ROOT / ASL / f'{name}.asl'
        if not src.exists():
            got = subprocess.run(
                ['git', '-C', str(ROOT), 'show', f'{QUIET}:{ASL / f"{name}.asl"}'],
                text=True, capture_output=True, check=True,
            )
            src = out / f'{name}.asl'
            src.write_text(got.stdout)
        pre = out / f'{name}.i'
        pp = subprocess.run(
            ['clang', '-E', '-P', '-x', 'c', f'-I{inc_dir}', f'-I{src.parent}', str(src), '-o', str(pre)],
            text=True, capture_output=True,
        )
        assert pp.returncode == 0, f'clang -E failed for {src}: {pp.stderr}'
        result = subprocess.run(['iasl', '-vw', '6035', '-p', str(out / name), str(pre)], text=True, capture_output=True)
        (out / f'{name}.iasl.log').write_text(result.stdout + result.stderr)
        assert result.returncode == 0, f'iasl failed for {src}'
        aml[name] = (out / f'{name}.aml').read_bytes()
    return aml


def fixture(aml):
    """Signatures, OEM table IDs and order of the J813 device-table file."""
    rows = [('DBG2', table('DBG2', b'APPLEEFI', b'\x00' * 8)),
            ('FACP', table('FACP', b'APPLEEFI', b'\x01' * 8 + b'\x00' * (FADT_LENGTH - 44))),
            ('CPUF', aml['CPUF']), ('DISP', aml['DISP']),
            ('DSDT', table('DSDT', b'J813\0\0\0\0', b'\x10\x05\\_SB_')),
            ('GPU', aml['GPU']), ('GPUF', aml['GPUF'])] + \
           ([('GPUP', aml['GPUP'])] if 'GPUP' in aml else []) + \
           [('MTP', aml['MTP']), ('N1', aml['N1']), ('SMCG', aml['SMCG'])]
    for label, blob in rows:
        assert len(blob) == struct.unpack_from('<I', blob, 4)[0], label
    return rows


def patch(blob, regions):
    """Independent model of AuraG17GpuDevice.c PatchDescriptor for all six."""
    raw = bytearray(blob)
    for n, (base, size) in enumerate(regions):
        needle = struct.pack('<Q', 0xA170000000000000 | (n << 36))
        hits = [m.start() for m in re.finditer(re.escape(needle), bytes(raw)) if m.start() >= 36 + 14]
        assert len(hits) == 1, f'placeholder {n} found {len(hits)} times'
        d = hits[0] - 14
        assert raw[d:d + 4] == b'\x8a\x2b\x00\x00', f'descriptor {n} malformed'
        struct.pack_into('<Q', raw, d + 14, base)
        struct.pack_into('<Q', raw, d + 22, base + size - 1)
        struct.pack_into('<Q', raw, d + 38, size)
    return bytes(raw)


LEGACY = ['DBG2', 'FACP', 'CPUF', 'DISP', 'DSDT', 'GPU', 'MTP', 'N1', 'SMCG']
UNIFIED = ['DBG2', 'FACP', 'CPUF', 'DSDT', 'GPUF', 'MTP', 'N1', 'SMCG']
NO_GPU = ['DBG2', 'FACP', 'CPUF', 'DSDT', 'MTP', 'N1', 'SMCG']


def minus(labels, *drop):
    return [x for x in labels if x not in drop]


# name -> (cpuf_last, harness flags, expected labels, log expectation, failure modes)
#   log: 'off' default-boot logging, 'on' unified selected, 'warn' malformed/ignored marker
CASES = {
    'marker-present': (False, ['marker=1'], LEGACY, 'off', 'F6 F7 F8 F9 U1'),
    'marker-absent': (False, ['marker=absent'], minus(LEGACY, 'CPUF'), 'off', 'F1 F2 F3 F4 F5 F7 F9 U1 U2'),
    'marker-zero': (False, ['marker=0'], minus(LEGACY, 'CPUF'), 'off', 'F1 F2 F10'),
    'marker-short': (False, ['marker=short'], minus(LEGACY, 'CPUF'), 'off', 'F1 F2 F10'),
    'wrong-chip': (False, ['marker=1', 'chip=0x8143'], minus(LEGACY, 'CPUF', 'DISP', 'GPU'), 'off', 'F1 F10 U5'),
    'other-t8142-board': (False, ['marker=1', 'board=0x26'], LEGACY, 'off', 'F6 U1'),
    'cpuf-last-absent': (True, ['marker=absent'], minus(LEGACY, 'CPUF'), 'off', 'F1 F3'),
    'neighbour-withhold': (False, ['marker=1', 'reject=AURA813N'], minus(LEGACY, 'N1'), 'off', 'F11'),
    'mtp-withheld': (False, ['marker=absent', 'mtp=1'], minus(LEGACY, 'CPUF', 'MTP'), 'off', 'F1 F11'),
    'usb-replace': (False, ['marker=absent', 'usb=replace'], minus(LEGACY, 'CPUF'), 'off', 'F12'),
    'usb-fail': (False, ['marker=absent', 'usb=fail'], ['DBG2', 'FACP', 'DISP'], 'off', 'F12'),
    'key-on/cpufreq-on': (False, ['marker=1', 'unified=1'], UNIFIED, 'on', 'U2 U8 U9'),
    'key-on/cpufreq-off': (False, ['marker=absent', 'unified=1'], minus(UNIFIED, 'CPUF'), 'on', 'F1 U2 U8'),
    'malformed-short/cpufreq-on': (False, ['marker=1', 'unified=short'], LEGACY, 'warn', 'U3'),
    'malformed-long/cpufreq-on': (False, ['marker=1', 'unified=long'], LEGACY, 'warn', 'U3'),
    'malformed-zero/cpufreq-on': (False, ['marker=1', 'unified=0'], LEGACY, 'warn', 'U3'),
    'malformed-two/cpufreq-off': (False, ['marker=absent', 'unified=2'], minus(LEGACY, 'CPUF'), 'warn', 'U2 U3'),
    'malformed-short/cpufreq-off': (False, ['marker=absent', 'unified=short'], minus(LEGACY, 'CPUF'), 'warn', 'U2 U3'),
    'gate-off/key-on': (False, ['marker=1', 'unified=1', 'gate=0'], LEGACY, 'warn', 'U5'),
    'key-on/not-j813': (False, ['marker=1', 'unified=1', 'chip=0x8143'], minus(NO_GPU, 'CPUF'), 'on', 'U5 U8'),
    'key-on/no-dcp': (False, ['marker=1', 'unified=1', 'dcp=0'], NO_GPU, 'on', 'U5 U8'),
    'key-on/over-16MiB': (False, ['marker=1', 'unified=1', 'region=0:%#x:%#x' % OVER_16MIB], NO_GPU, 'on', 'U7 U8'),
    'key-off/over-16MiB': (False, ['marker=1', 'region=0:%#x:%#x' % OVER_16MIB], LEGACY, 'off', 'U1 U7'),
    'key-on/ram-overlap': (False, ['marker=1', 'unified=1', 'region=2:%#x:%#x' % IN_RAM], NO_GPU, 'on', 'U6 U8'),
    's0ix-on': (False, ['marker=1', 's0ix=1', 'psci=1'], LEGACY, 'off', 'F14 F16 F17'),
    's0ix-no-psci': (False, ['marker=1', 's0ix=1'], LEGACY, 'off', 'F13 F16'),
    's0ix-psci-only': (False, ['marker=1', 'psci=1'], LEGACY, 'off', 'F13 F16'),
    's0ix-zero': (False, ['marker=1', 's0ix=0', 'psci=1'], LEGACY, 'off', 'F13 F16'),
    's0ix-two': (False, ['marker=1', 's0ix=2', 'psci=1'], LEGACY, 'off', 'F13 F16'),
    's0ix-short': (False, ['marker=1', 's0ix=short', 'psci=1'], LEGACY, 'off', 'F13 F16'),
    's0ix-psci-zero': (False, ['marker=1', 's0ix=1', 'psci=0'], LEGACY, 'off', 'F13 F16'),
    's0ix-psci-short': (False, ['marker=1', 's0ix=1', 'psci=short'], LEGACY, 'off', 'F13 F16'),
    's0ix-preset-absent': (False, ['marker=1'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-no-chosen': (False, ['marker=1', 'no-chosen'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-no-psci': (False, ['marker=1', 's0ix=1'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-psci-only': (False, ['marker=1', 'psci=1'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-zero': (False, ['marker=1', 's0ix=0', 'psci=1'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-short': (False, ['marker=1', 's0ix=short', 'psci=1'], LEGACY, 'off', 'F15 F16'),
    's0ix-preset-on': (False, ['marker=1', 's0ix=1', 'psci=1'], LEGACY, 'off', 'F14 F15 F16 F17'),
}
S0IX_ON = {'s0ix-on', 's0ix-preset-on'}
FADT_PRESET = {
    's0ix-preset-absent', 's0ix-preset-no-chosen', 's0ix-preset-no-psci',
    's0ix-preset-psci-only', 's0ix-preset-zero', 's0ix-preset-short',
    's0ix-preset-on',
}
KEY_OFF = ['marker-present', 'marker-absent']   # boot 147 shape, cpufreq on and off

# UseMadtGicV2m / CSRT / MADT GICv2m mode matrix:
# name -> (dev_csrt_pos, soc_fixture_kind, flags, non_csrt_expected_dev, log_kind, modes)
#   dev_csrt_pos: 'before' (after FACP, before CPUF) | 'last' (end of device FV)
GICV2M_CASES = {
    'gicv2m/t8132-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'pcie=3', 'chip=0x8132', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F1 F2 F3 F4 F7 F18 F21 F22 F23'),
    'gicv2m/t8132-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'pcie=2', 'chip=0x8132', 'nv2=armed'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F18 F21 F22 F23'),
    'gicv2m/t8132-nv2-supported': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'pcie=1', 'chip=0x8132', 'nv2=supported'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F18 F21'),
    'gicv2m/t8132-nv2-bad-ack': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'pcie=3', 'chip=0x8132', 'nv2=bad-ack'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F18 F21'),
    'gicv2m/t8132-csrt-last': (
        'last', 'v2m-csrt-last', ['marker=1', 'soc=0x8132', 'pcie=3', 'chip=0x8132', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F1 F3 F7 F18'),
    'gicv2m/t8132-adt-mismatch': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'pcie=3', 'chip=0x8142', 'nv2=off'],
        minus(LEGACY, 'CPUF'), 'off', 'F10 F18 F19'),
    'gicv2m/t8132-madt-multi-kept': (
        'before', 'v2m-mid', ['marker=1', 'soc=0x8132', 'pcie=3', 'chip=0x8132', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F18 F22'),
    **{f'gicv2m/t8132-proxy-{marker}': (
        'before', 'v2m', ['marker=1', 'soc=0x8132', 'chip=0x8132', 'nv2=off'] +
        ([] if marker == 'absent' else [f'pcie={marker}']),
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F18 F19 F21 F22')
       for marker in ('absent', '0', '2', 'short', '5')},
    'gicv2m/t8142-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=off'],
        LEGACY, 'off', 'F19 F21 F22 F23'),
    'gicv2m/t8142-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=armed'],
        LEGACY, 'off', 'F1 F2 F3 F4 F20 F21 F22 F23'),
    'gicv2m/t8142-nv2-armed-unified': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=armed', 'unified=1'],
        UNIFIED, 'on', 'F20 U2'),
    'gicv2m/t8142-nv2-supported': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=supported'],
        LEGACY, 'off', 'F19 F21 F23'),
    'gicv2m/t8142-nv2-bad-ack': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=bad-ack'],
        LEGACY, 'off', 'F19 F21 F23'),
    'gicv2m/t8142-adt-8132': (
        'before', 'v2m', ['marker=1', 'soc=0x8142', 'chip=0x8132', 'pcie=3', 'nv2=off'],
        minus(LEGACY, 'CPUF', 'DISP', 'GPU'), 'off', 'F10 F19'),
    'gicv2m/t8142-madt-plain': (
        'before', 'plain', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=off'],
        LEGACY, 'off', 'F22'),
    'gicv2m/t8142-madt-mid-strip': (
        'before', 'v2m-mid', ['marker=1', 'soc=0x8142', 'chip=0x8142', 'nv2=off'],
        LEGACY, 'off', 'F22 F23'),
    'gicv2m/t6031-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x6031', 'chip=0x6031', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F19 F23'),
    'gicv2m/t6031-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x6031', 'chip=0x6031', 'nv2=armed'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F20 F23'),
    'gicv2m/t6040-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x6040', 'chip=0x6040', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F19'),
    'gicv2m/t6040-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x6040', 'chip=0x6040', 'nv2=armed'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F20'),
    'gicv2m/t8152-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x8152', 'chip=0x8152', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F19'),
    'gicv2m/t8152-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x8152', 'chip=0x8152', 'nv2=armed'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F20'),
    'gicv2m/t8103-nv2-off': (
        'before', 'v2m', ['marker=1', 'soc=0x8103', 'chip=0x8103', 'nv2=off'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F19'),
    'gicv2m/t8103-nv2-armed': (
        'before', 'v2m', ['marker=1', 'soc=0x8103', 'chip=0x8103', 'nv2=armed'],
        minus(LEGACY, 'DISP', 'GPU'), 'off', 'F20'),
}
PRE_MU132_CASES = [
    'gicv2m/t8132-nv2-off', 'gicv2m/t8132-nv2-armed',
    'gicv2m/t8142-nv2-off', 'gicv2m/t8142-nv2-armed',
    'gicv2m/t8142-nv2-supported', 'gicv2m/t8142-nv2-bad-ack',
    'gicv2m/t8142-madt-mid-strip',
    'gicv2m/t6031-nv2-off', 'gicv2m/t6031-nv2-armed',
]
QUIET_GICV2M_CASES = ['gicv2m/t8132-nv2-off', 'gicv2m/t8142-nv2-armed']
CSRT_MUTATION_CASES = ['gicv2m/t8132-nv2-off', 'gicv2m/t8142-nv2-armed']


def regions_for(flags):
    regions = list(REGIONS)
    for flag in flags:
        if flag.startswith('region='):
            index, base, size = flag[7:].split(':')
            regions[int(index)] = (int(base, 0), int(size, 0))
    return regions


# Package headers the helpers include with angle brackets that hold the helpers'
# own contract rather than firmware services: inlined like quoted headers.
PACKAGE_HEADERS = {
    'IndustryStandard/AuraJ813GpuPool.h':
        pathlib.Path('Silicon/Apple/AppleSiliconPkg/Include/IndustryStandard/AuraJ813GpuPool.h'),
    'AuraT8132Pcie.h':
        pathlib.Path('Silicon/Apple/AppleSiliconPkg/Include/AuraT8132Pcie.h'),
    'AuroraNv2Ctl.h':
        pathlib.Path('Silicon/Apple/AppleSiliconPkg/Include/AuroraNv2Ctl.h'),
}


def revision_sources(rev):
    """{file name: text} for AcpiPlatform.c and the DXE helper sources."""
    names = ['AcpiPlatform.c', 'AuraAcpiPatchHelpers.h', 'AuraGpuDisplayPolicy.h'] + \
            list(UNITS.values()) + \
            [n.replace('.c', '.h') for n in UNITS.values()] + list(PACKAGE_HEADERS)
    out = {}
    for name in names:
        path = PACKAGE_HEADERS.get(name, DXE / name)
        if rev is None:
            if (ROOT / path).exists():
                out[name] = (ROOT / path).read_text()
        else:
            got = subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{path}'],
                                 capture_output=True, text=True)
            if got.returncode == 0:
                out[name] = got.stdout
    return out


def flatten(text, sources):
    """Drop angle-bracket includes except PACKAGE_HEADERS; inline those and the
    module's own quoted headers."""
    lines = []
    for line in text.splitlines():
        m = re.match(r'\s*#include\s+([<"])([^>"]+)[>"]', line)
        if m and m.group(1) == '<' and m.group(2) not in sources:
            continue
        if m:
            lines.append(flatten(sources[m.group(2)], sources))
            continue
        lines.append(line)
    return '\n'.join(lines) + '\n'


def extract_function(source, name):
    head = source.index(f'\n{name} (\n') + 1
    while True:
        prev = source.rindex('\n', 0, head - 1) + 1
        if not re.fullmatch(r'[A-Z_]+', source[prev:head - 1]):
            break
        head = prev
    tail = source.index('\n}\n', head) + 3
    return source[head:tail]


def extract(source, sources=None):
    """Cut the loop preamble, device-table loop, SoC-table loop and helpers verbatim."""
    anchor = (source.index('LocateFvInstanceWithTables ((EFI_GUID *)PcdGetPtr (PcdDeviceAcpiTableStorageFile), &FwVol);')
              if 'LocateFvInstanceWithTables' in source
              else source.index('Status = LocateFvInstanceWithDeviceTables (&FwVol);'))
    start = source.index('  while (Status == EFI_SUCCESS) {', anchor)
    end = source.index('\n  Instance     = 0;\n', start)
    preamble = source[anchor:start]
    init_stmts = re.findall(r'^[ \t]*(?:Nv2Armed|UseMadtGicV2m)[ \t]*=[^;]+;', preamble, re.MULTILINE)
    loop_init = ('\n'.join(init_stmts) + '\n') if init_stmts else ''
    loop = source[start:end] + '\n'
    assert 'PcdDeviceAcpiTableStorageFile' in loop and 'AppleCpuFreqTableAdmitted' in loop
    assert 'AppleG17GpuTableAdmitted' in loop and 'AppleJ813DisplayTableAdmitted' in loop

    soc_anchor = source.index('Locating SoC specific ACPI tables')
    soc_start = source.index('  while (Status == EFI_SUCCESS) {', soc_anchor)
    soc_end = source.index('\n  //\n  // Locate the firmware volume protocol', soc_start)
    soc_loop = source[soc_start:soc_end] + '\n'
    assert 'PcdSocAcpiTableStorageFile' in soc_loop and 'AppleAcpiTrimMadtToAdt' in soc_loop

    # Harness fidelity checks (F24): never let loop/soc_loop reference Nv2Armed
    # or UseMadtGicV2m without extracting the verbatim initialization and helper.
    if 'UseMadtGicV2m' in loop or 'UseMadtGicV2m' in soc_loop:
        assert re.search(r'\bUseMadtGicV2m\s*=', loop_init), 'UseMadtGicV2m init not extracted'
        assert 'UseMadtGicV2m' in loop and 'UseMadtGicV2m' in soc_loop, (
            'device and SoC loops disagree on UseMadtGicV2m')
    if 'Nv2Armed' in loop or 'Nv2Armed' in soc_loop or 'Nv2Armed' in loop_init:
        assert re.search(r'\bNv2Armed\s*=', loop_init), 'Nv2Armed init not extracted'
        assert '\nAuroraNv2IsArmed (\n' in source, 'AuroraNv2IsArmed missing'
    if 'AppleAcpiStripMadtGicMsiFrames' in soc_loop:
        assert '\nAppleAcpiStripMadtGicMsiFrames (\n' in source, 'AppleAcpiStripMadtGicMsiFrames missing'

    helpers = []
    if sources and 'AuraT8132Pcie.h' in sources:
        helpers.append(flatten(sources['AuraT8132Pcie.h'], sources))
    if sources and 'AuroraNv2Ctl.h' in sources:
        helpers.append(flatten(sources['AuroraNv2Ctl.h'], sources))
    elif '#define AURORA_NV2_CTL_MAGIC' in source:
        helpers.append('\n'.join(re.findall(r'^#define\s+AURORA_NV2_CTL_.*$', source, re.MULTILINE)) + '\n')

    names = ['AppleCpuFreqTableAdmitted', 'AppleMtpTableAdmitted', 'AppleAcpiPlatformChecksum']
    if '\nAuroraNv2IsArmed (\n' in source:
        names.append('AuroraNv2IsArmed')
    if '\nAppleAcpiStripMadtGicMsiFrames (\n' in source:
        names.append('AppleAcpiStripMadtGicMsiFrames')
    if '\nIsStaticGpuSsdt (\n' in source:
        names.append('IsStaticGpuSsdt')
    if '\nAppleApplyS0ixPolicy (\n' in source:
        # Every install loop must set the flag before it checksums the table.
        call = 'AppleApplyS0ixPolicy ((EFI_ACPI_DESCRIPTION_HEADER *)CurrentTable);'
        assert source.count(call) == source.count('AppleAcpiPlatformChecksum ((UINT8 *)CurrentTable'), 's0ix calls'
        assert loop.index(call) < loop.index('AppleAcpiPlatformChecksum ((UINT8 *)CurrentTable'), 's0ix order'
        if call in soc_loop:
            assert soc_loop.index(call) < soc_loop.index('AppleAcpiPlatformChecksum ((UINT8 *)CurrentTable'), 'soc s0ix order'
        names += ['AppleAuraChosenFlag', 'AppleApplyS0ixPolicy']
    for name in names:
        helpers.append(extract_function(source, name))
    return loop_init, loop, soc_loop, '\n'.join(helpers)


SEPARATE = ('      if ((((EFI_ACPI_DESCRIPTION_HEADER *)CurrentTable)->Signature == SIGNATURE_32 (\'S\', \'S\', \'D\', \'T\')) &&\n'
            '          (CompareMem (&((EFI_ACPI_DESCRIPTION_HEADER *)CurrentTable)->OemTableId, "AURA817F", 8) == 0) &&\n'
            '          !AppleJ813UnifiedDisplaySelected ())\n'
            '      {\n'
            '        gBS->FreePool (CurrentTable);\n'
            '%s'
            '        continue;\n'
            '      }\n')
MUTATIONS = {'separate-free-only': '', 'separate-free-clear': '        CurrentTable = NULL;\n',
             'separate-free-advance': '        Instance++;\n'}
CSRT_MUTATIONS = {
    'csrt-skip-free-only': ('        Instance++;\n', '        CurrentTable = NULL;\n'),
    'csrt-skip-no-clear': ('        CurrentTable = NULL;\n',),
    'csrt-skip-no-advance': ('        Instance++;\n',),
}


def mutate(loop, extra):
    anchor = '      if (!AppleN1TableAdmitted ('
    assert loop.count(anchor) == 1, 'mutation anchor'
    return loop.replace(anchor, SEPARATE % extra + anchor)


def mutate_csrt_skip(loop, drop_lines):
    m = re.search(r'(if \(UseMadtGicV2m &&.*?continue;\n      \})', loop, re.DOTALL)
    assert m, 'CSRT skip branch not found for mutation'
    block = m.group(1)
    for drop_line in drop_lines:
        assert block.count(drop_line) == 1, f'CSRT skip mutation target missing: {drop_line!r}'
        block = block.replace(drop_line, '', 1)
    return loop[:m.start(1)] + block + loop[m.end(1):]


def build(out, label, sources, loop_override=None):
    inc = out / label / 'include'
    inc.mkdir(parents=True)
    loop_init, loop, soc_loop, helpers = extract(sources['AcpiPlatform.c'], sources)
    if loop_override:
        loop = loop_override(loop)
    (inc / 'loop-init.inc').write_text(loop_init)
    (inc / 'loop.inc').write_text(loop)
    (inc / 'soc-loop.inc').write_text(soc_loop)
    (inc / 'helpers.inc').write_text(helpers)
    shutil.copy2(ROOT / HOST_H, inc / 'acpi-table-loop-host.h')
    units = []
    for unit, name in UNITS.items():
        if name in sources:
            path = inc / f'{unit}.c'
            path.write_text('#include "acpi-table-loop-host.h"\n' + flatten(sources[name], sources))
            units.append(str(path))
    binary = out / label / 'loop'
    extra_defs = []
    if 'AuraLps0Publisher.c' in sources:
        extra_defs.append('-DHOST_HAS_LPS0_PUBLISHER=1')
    if 'AuraGpuDisplayPolicy.h' in sources:
        (inc / 'gpu-display-policy.inc').write_text(flatten(sources['AuraGpuDisplayPolicy.h'], sources))
        extra_defs.append('-DHOST_HAS_GPU_DISPLAY_POLICY=1')
    if '\nIsStaticGpuSsdt (\n' in sources['AcpiPlatform.c']:
        extra_defs.append('-DHOST_HAS_IS_STATIC_GPU_SSDT=1')
    command = ['clang', '-std=c17', '-D_GNU_SOURCE', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
               '-Wno-unused-parameter', '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
               '-I', str(inc)] + extra_defs + [str(ROOT / HOST)] + units + ['-o', str(binary)]
    result = subprocess.run(command, text=True, capture_output=True)
    (out / label / 'compile.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, f'compile failed: {out / label / "compile.log"}'
    return binary, command, hashlib.sha256((loop_init + loop + soc_loop).encode()).hexdigest(), sorted(units)


def preset_fadt_rows(rows):
    """Return a copy of rows with FACP carrying FamilyPkg pre-set S0ix flags."""
    out = []
    for lab, blob in rows:
        if lab == 'FACP':
            raw = bytearray(blob)
            struct.pack_into('<I', raw, FADT_FLAGS, FAMILY_FADT_FLAGS)
            raw[9] = 0
            raw[9] = (-sum(raw)) & 0xff
            blob = bytes(raw)
        out.append((lab, blob))
    return out


def verify_lps0_aml(out, label, name, aml_bytes):
    """Round-trip disassemble installed AURALPS0 SSDT via iasl -d (F17)."""
    if len(aml_bytes) < 36:
        return ['AURALPS0 table shorter than ACPI header']
    sig, length, rev, _cksum, oem_id, oem_tid = struct.unpack_from('<4sIBB6s8s', aml_bytes, 0)
    problems = []
    if sig != b'SSDT' or oem_id != b'AURORA' or oem_tid != b'AURALPS0':
        problems.append(f'unexpected AURALPS0 header sig={sig!r} oem={oem_id!r} tid={oem_tid!r}')
    if length != len(aml_bytes):
        problems.append(f'AURALPS0 length mismatch header={length} actual={len(aml_bytes)}')
    if sum(aml_bytes) & 0xff:
        problems.append('AURALPS0 bad checksum')
    aml_path = out / label / f'{name.replace("/", "_")}_lps0.aml'
    dsl_prefix = out / label / f'{name.replace("/", "_")}_lps0_dis'
    aml_path.write_bytes(aml_bytes)
    dis = subprocess.run(['iasl', '-d', '-p', str(dsl_prefix), str(aml_path)], text=True, capture_output=True)
    if dis.returncode != 0:
        problems.append(f'iasl -d failed on AURALPS0: {dis.stderr.strip()}')
        return problems
    dsl = dsl_prefix.with_suffix('.dsl').read_text()
    for token in ('Scope (\\_SB)', 'Device (LPS0)', 'PNP0D80',
                  'c4eb40a0-6cd2-11e2-bcfd-0800200c9a66', '0x7B',
                  'DOFC', 'DONC', 'ENTC', 'EXTC'):
        if token not in dsl:
            problems.append(f'AURALPS0 disassembly missing {token}')
    return problems


def flag_value(flags, prefix, default):
    for flag in flags:
        if flag.startswith(prefix):
            return flag[len(prefix):]
    return default


def gicv2m_policy(era, flags):
    """Expected NV2 / UseMadtGicV2m / CSRT / MADT outcome for a revision era."""
    soc_id = int(flag_value(flags, 'soc=', '0x8142'), 0)
    nv2 = flag_value(flags, 'nv2=', 'off')
    if era == 'pre-nv2':
        return {'hvc_calls': 0, 'nv2_armed': False, 'use_v2m': False,
                'skip_csrt': False, 'strip_madt': False}
    nv2_armed = (nv2 == 'armed')
    if era == 'nv2-only':
        return {'hvc_calls': 1, 'nv2_armed': nv2_armed, 'use_v2m': False,
                'skip_csrt': nv2_armed, 'strip_madt': not nv2_armed}
    assert era == 'pr132', era
    standalone = flag_value(flags, 'pcie=', 'absent') in ('1', '3')
    use_v2m = nv2_armed or (soc_id == 0x8132 and standalone)
    return {'hvc_calls': 1, 'nv2_armed': nv2_armed, 'use_v2m': use_v2m,
            'skip_csrt': use_v2m, 'strip_madt': not use_v2m}


def with_device_csrt(rows, position):
    if position == 'before':
        facp_idx = next(i for i, (lab, _) in enumerate(rows) if lab == 'FACP')
        return rows[:facp_idx + 1] + [('CSRT', DEVICE_CSRT)] + rows[facp_idx + 1:]
    if position == 'last':
        return list(rows) + [('CSRT', DEVICE_CSRT)]
    raise ValueError(f'unexpected dev_csrt position {position!r}')


def run_case(binary, out, label, name, rows, unified_aware, has_lps0=False,
             has_static_gpu_seen=False, era='pr132', retired_legacy=False):
    is_gicv2m = name in GICV2M_CASES
    soc_rows = None
    dev_csrt_pos = None
    if is_gicv2m:
        dev_csrt_pos, soc_kind, flags, base_expected, log_kind, modes = GICV2M_CASES[name]
        rows = with_device_csrt(rows, dev_csrt_pos)
        soc_rows = SOC_FIXTURES[soc_kind]
        policy = gicv2m_policy(era, flags)
        expected = list(base_expected)
        if retired_legacy:
            expected = minus(expected, 'CPUF', 'DISP', 'GPU')
        # Historical pre-NV2 quiet-7ad68eb hardcoded chip-id == 0x8142 in CPUF.
        if era == 'pre-nv2' and int(flag_value(flags, 'chip=', '0x8142'), 0) != 0x8142:
            expected = minus(expected, 'CPUF')
        if not policy['skip_csrt']:
            if dev_csrt_pos == 'before':
                facp_idx = expected.index('FACP')
                expected.insert(facp_idx + 1, 'CSRT')
            else:
                expected.append('CSRT')
    else:
        cpuf_last, flags, expected, log_kind, modes = CASES[name]
        if retired_legacy:
            expected = minus(expected, 'CPUF', 'DISP', 'GPU')
        policy = gicv2m_policy(era, flags)
        if name in FADT_PRESET:
            rows = preset_fadt_rows(rows)
        if cpuf_last:
            rows = [r for r in rows if r[0] != 'CPUF'] + [r for r in rows if r[0] == 'CPUF']
    slug = name.replace('/', '_')
    blob = out / label / f'{slug}.tables'
    blob.write_bytes(struct.pack('<I', len(rows)) +
                     b''.join(struct.pack('<I', len(t)) + t for _, t in rows))
    cmd = [str(binary), str(blob)] + list(flags)
    if soc_rows is not None:
        soc_blob = out / label / f'{slug}.soc.tables'
        soc_blob.write_bytes(struct.pack('<I', len(soc_rows)) +
                             b''.join(struct.pack('<I', len(t)) + t for _, t in soc_rows))
        cmd.append(f'soc-tables={soc_blob}')
    run = subprocess.run(cmd, text=True, capture_output=True, timeout=20)
    (out / label / f'{slug}.log').write_text(run.stdout + run.stderr)
    record = {'case': name, 'flags': flags, 'modes': modes, 'rc': run.returncode}
    try:
        got = json.loads(run.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        record.update(verdict='FAIL', problems=['no harness record (crash)'])
        return record, None
    problems = []
    if run.returncode != 0:
        problems.append(f'harness rc {run.returncode}')
    if got['violations']:
        problems.append('violations: ' + '; '.join(got['violations']))
    if got.get('nv2_hvc_calls') != policy['hvc_calls']:
        problems.append(f'nv2_hvc_calls {got.get("nv2_hvc_calls")} != {policy["hvc_calls"]} (F21)')
    if got.get('nv2_armed') != policy['nv2_armed']:
        problems.append(f'nv2_armed {got.get("nv2_armed")} != {policy["nv2_armed"]} (F21)')
    if got.get('use_madt_gic_v2m') != policy['use_v2m']:
        problems.append(f'use_madt_gic_v2m {got.get("use_madt_gic_v2m")} != {policy["use_v2m"]} (F18/F19/F20)')
    installed = [bytes.fromhex(h) for h in got['installed']]
    soc_installed = [bytes.fromhex(h) for h in got.get('soc_installed', [])]
    loop_installed = list(installed)
    if has_lps0:
        want_lps0 = (name in S0IX_ON) and (name != 'usb-fail')
        want_lps0_status = 'EFI_SUCCESS' if want_lps0 else 'EFI_NOT_FOUND'
        if got.get('lps0_status') != want_lps0_status:
            problems.append(f'lps0_status {got.get("lps0_status")} != {want_lps0_status}')
        lps0_tables = [t for t in loop_installed if len(t) >= 24 and t[:4] == b'SSDT' and t[16:24] == b'AURALPS0']
        if want_lps0:
            if len(lps0_tables) != 1:
                problems.append(f'expected 1 AURALPS0 SSDT, found {len(lps0_tables)}')
            else:
                problems.extend(verify_lps0_aml(out, label, name, lps0_tables[0]))
                loop_installed = [t for t in loop_installed if t is not lps0_tables[0]]
        elif lps0_tables:
            problems.append(f'AURALPS0 SSDT installed when S0ix is off ({name})')
    by_label = dict(rows)
    regions = regions_for(flags)
    want = []
    for lab in expected:
        t = by_label[lab]
        if lab in ('GPU', 'GPUF'):
            t = patch(t, regions)
        if lab == 'DSDT' and 'usb=replace' in flags:
            t = t[:-1] + bytes([t[-1] ^ 0xff])
        if lab == 'FACP':
            raw = bytearray(t)
            cur_flags = struct.unpack_from('<I', raw, FADT_FLAGS)[0]
            if name in S0IX_ON:
                cur_flags |= S0IX_BIT
            else:
                cur_flags &= ~S0IX_BIT
            struct.pack_into('<I', raw, FADT_FLAGS, cur_flags)
            t = bytes(raw)
        want.append(t)
    for t in installed + soc_installed:
        if sum(t) & 0xff:
            problems.append('installed table has a bad checksum')
    strip = lambda t: t[:9] + t[10:]
    if [strip(t) for t in loop_installed] != [strip(t) for t in want]:
        name_of = lambda t: (t[:4] + t[16:24]).decode('latin1')
        problems.append(f'installed {[name_of(t) for t in loop_installed]} != expected {[name_of(t) for t in want]}'
                        if [name_of(t) for t in loop_installed] != [name_of(t) for t in want]
                        else 'installed bytes differ from expected (patch or content)')
    if soc_rows is not None:
        if not got.get('soc_loop_ran'):
            problems.append('SoC loop did not run')
        if got.get('soc_loop_status') != 'EFI_NOT_FOUND':
            problems.append(f'SoC loop ended with {got.get("soc_loop_status")}, not storage exhaustion')
        if got.get('soc_read_calls') != len(soc_rows) + 1:
            problems.append(f'{got.get("soc_read_calls")} SoC ReadSection calls, expected {len(soc_rows) + 1}')
        want_soc = []
        madt_had_v2m = False
        want_v2m_count = 0
        for lab, t in soc_rows:
            if lab == 'CSRT' and policy['skip_csrt']:
                continue
            if lab == 'APIC':
                orig_v2m = madt_subtable_types(t).count(MADT_TYPE_GIC_MSI_FRAME)
                madt_had_v2m = orig_v2m > 0
                if policy['strip_madt']:
                    t = strip_madt_gic_v2m(t)
                    want_v2m_count = 0
                else:
                    want_v2m_count = orig_v2m
            want_soc.append(t)
        if [strip(t) for t in soc_installed] != [strip(t) for t in want_soc]:
            name_of = lambda t: (t[:4] + t[16:24]).decode('latin1')
            problems.append(
                f'soc_installed {[name_of(t) for t in soc_installed]} != expected {[name_of(t) for t in want_soc]}'
                if [name_of(t) for t in soc_installed] != [name_of(t) for t in want_soc]
                else 'soc_installed bytes differ from expected (MADT GICv2m strip or content)')
        installed_madt = [t for t in soc_installed if t[:4] == b'APIC']
        if len(installed_madt) != 1:
            problems.append(f'expected 1 SoC MADT, found {len(installed_madt)}')
        else:
            got_v2m_count = madt_subtable_types(installed_madt[0]).count(MADT_TYPE_GIC_MSI_FRAME)
            if got_v2m_count != want_v2m_count:
                problems.append(f'installed MADT has {got_v2m_count} GICv2m subtable(s), expected {want_v2m_count} (F22)')
        log_texts = [t for _, t in got['log']]
        has_dev_skip_log = any('skipping device CSRT' in t for t in log_texts)
        has_soc_skip_log = any('skipping CSRT' in t for t in log_texts)
        has_strip_log = any('GICv2m MADT subtable(s)' in t for t in log_texts)
        if policy['skip_csrt']:
            if not has_dev_skip_log or not has_soc_skip_log:
                problems.append(f'missing CSRT skip log (dev={has_dev_skip_log}, soc={has_soc_skip_log})')
        else:
            if has_dev_skip_log or has_soc_skip_log:
                problems.append('unexpected CSRT skip log when CSRT must be kept')
        if policy['strip_madt'] and madt_had_v2m:
            if not has_strip_log:
                problems.append('missing MADT GICv2m strip log (F22)')
        elif has_strip_log:
            problems.append('unexpected MADT GICv2m strip log (F22)')
    if got['live_allocations']:
        problems.append(f'{got["live_allocations"]} allocation(s) live at loop exit')
    if name == 'usb-fail':
        if got['loop_status'] != 'EFI_ABORTED':
            problems.append(f'loop status {got["loop_status"]} != EFI_ABORTED')
    elif got['loop_status'] != 'EFI_NOT_FOUND':
        problems.append(f'loop ended with {got["loop_status"]}, not storage exhaustion')
    reads = 5 if name == 'usb-fail' else len(rows) + 1
    if got['read_calls'] != reads:
        problems.append(f'{got["read_calls"]} ReadSection calls, expected {reads}')
    if name.startswith('s0ix-'):
        s0ix_logs = [t for _, t in got['log'] if 'Aura S0ix' in t]
        want_logs = 1 if (name in S0IX_ON or name in FADT_PRESET or
                          name in ('s0ix-no-psci', 's0ix-psci-zero', 's0ix-psci-short')) else 0
        if len(s0ix_logs) != want_logs:
            problems.append(f'{len(s0ix_logs)} S0ix log line(s), expected {want_logs}')
        if any('Missing DeviceTree prop: aura,windows-s0ix' in t or
               'Missing DeviceTree prop: aura,windows-psci' in t for _, t in got['log']):
            problems.append('an absent S0ix marker printed a Missing DeviceTree warning')
    if has_static_gpu_seen and name != 'usb-fail':
        want_installed = any(lab in ('GPU', 'GPUF', 'GPUP') for lab in expected)
        if not got.get('static_gpu_seen'):
            problems.append('StaticGpuTableSeen was FALSE despite static GPU SSDTs in storage (fail-closed bypass)')
        if got.get('static_gpu_installed') != want_installed:
            problems.append(f'StaticGpuTableInstalled {got.get("static_gpu_installed")} != {want_installed}')
    if unified_aware:
        log = got['log']
        unified_warn = [t for lvl, t in log if lvl & 0x2 and 'unified' in t]
        # When legacy split DISP (AURA818D) is retired, usb-fail aborts at DSDT
        # before the loop reaches any unified GPU table (GPUF/GPUP).
        aborted_before_gpu = retired_legacy and (name == 'usb-fail')
        want_reads = 0 if ('no-chosen' in flags or aborted_before_gpu) else 1
        if got['marker_reads'] != want_reads:
            problems.append(f'unified marker read {got["marker_reads"]} times, expected {want_reads} (U4)')
        if any('Missing DeviceTree prop: aura,windows-unified-display-v1' in t for _, t in log):
            problems.append('absent unified marker printed a Missing DeviceTree warning (U10)')
        if not aborted_before_gpu:
            if log_kind == 'off' and (unified_warn or not any('no unified marker' in t for lvl, t in log if lvl & 0x1)):
                problems.append('default boot did not log exactly the no-marker milestone (U10)')
            if log_kind == 'warn' and len(unified_warn) != 1:
                problems.append(f'malformed/ignored marker logged {len(unified_warn)} warnings, not 1 (U3)')
            if log_kind == 'on' and not any('unified marker set' in t for lvl, t in log if lvl & 0x1):
                problems.append('unified selection not logged as a milestone')
    record['verdict'] = 'FAIL' if problems else 'PASS'
    record.update({k: got[k] for k in ('outcome', 'loop_status', 'read_calls', 'live_allocations',
                                       'marker_reads', 'nv2_hvc_calls', 'nv2_armed', 'use_madt_gic_v2m',
                                       'soc_loop_ran', 'soc_loop_status', 'soc_read_calls', 'violations')})
    record['installed'] = [(t[:4] + t[16:24]).decode('latin1') for t in installed]
    if soc_rows is not None:
        record['soc_installed'] = [(t[:4] + t[16:24]).decode('latin1') for t in soc_installed]
    record['log'] = got['log']
    if problems:
        record['problems'] = problems
    return record, (got['installed'], got.get('soc_installed', []))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', type=pathlib.Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    aml_dir = out / 'aml'
    aml_dir.mkdir()
    rows = fixture(compile_asl(aml_dir))
    quiet_rows = [r for r in rows if r[0] not in ('GPUF', 'GPUP')]
    summary = {'schema': 'mu.acpi-table-loop.replay.v3', 'hardware_qualified': False,
               'modeled_boundary': 'FV2 ReadSection (FwVolReadSection semantics), EL2 NV2 HVC '
                                   '(ArmCallHvc), gBS->FreePool and FreePool, InstallAcpiTable, '
                                   'ADT (/chosen, /arm-io/sgx|dcp|disp0), GCD map, N1 admission, '
                                   'USB policy rewrite',
               'verbatim_from_source': ['Nv2Armed / UseMadtGicV2m preamble of AcpiPlatformEntryPoint',
                                        'device-table loop of AcpiPlatformEntryPoint',
                                        'SoC-table loop of AcpiPlatformEntryPoint',
                                        'AuroraNv2IsArmed', 'AppleAcpiStripMadtGicMsiFrames',
                                        'AppleCpuFreqTableAdmitted', 'AppleMtpTableAdmitted',
                                        'AppleAcpiPlatformChecksum', 'AppleApplyS0ixPolicy'] + list(UNITS.values()),
               'fixture': {lab: hashlib.sha256(t).hexdigest() for lab, t in rows},
               'soc_fixtures': {kind: {lab: hashlib.sha256(t).hexdigest() for lab, t in srows}
                                for kind, srows in SOC_FIXTURES.items()},
               'sources': {}, 'runs': {}}
    for name in [SOURCE] + [DXE / n for n in UNITS.values()] + list(PACKAGE_HEADERS.values()) + \
            [HOST, HOST_H, pathlib.Path('Tests/e2e/acpi-table-loop.py')]:
        if (ROOT / name).exists():
            dest = out / 'sources' / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest)
            summary['sources'][str(name)] = hashlib.sha256(dest.read_bytes()).hexdigest()

    current = revision_sources(None)
    assert 'AuraLps0Publisher.c' in current, 'AuraLps0Publisher.c missing from working tree'
    assert 'AuraInstallLps0Table (AcpiTable)' in current['AcpiPlatform.c'], (
        'AcpiPlatformEntryPoint must call AuraInstallLps0Table (AcpiTable)')
    assert 'if (!StaticGpuTableSeen && !StaticGpuTableInstalled)' in current['AcpiPlatform.c'], (
        'AcpiPlatformEntryPoint must guard AuraInstallGenericGpuTable with !StaticGpuTableSeen && !StaticGpuTableInstalled')
    plans = [('current', current, None, rows, list(CASES) + list(GICV2M_CASES), True, 'pr132'),
             ('pre-mu132-449acad', revision_sources(PRE_MU132), None, rows, PRE_MU132_CASES, True, 'nv2-only'),
             ('quiet-7ad68eb', revision_sources(QUIET), None, quiet_rows, KEY_OFF + QUIET_GICV2M_CASES, False, 'pre-nv2'),
             ('baseline-45087b59', revision_sources(BASELINE), None, quiet_rows, list(CASES)[:11], False, 'pre-nv2')]
    for mname, extra in MUTATIONS.items():
        plans.append((f'mutation-{mname}', current, (lambda loop, e=extra: mutate(loop, e)), rows,
                      list(CASES), True, 'pr132'))
    for mname, drop_line in CSRT_MUTATIONS.items():
        plans.append((f'mutation-{mname}', current, (lambda loop, d=drop_line: mutate_csrt_skip(loop, d)), rows,
                      CSRT_MUTATION_CASES, True, 'pr132'))
    installs = {}
    for label, sources, override, table_rows, case_names, aware, era in plans:
        binary, command, loop_sha, units = build(out, label, sources, override)
        has_lps0 = 'AuraLps0Publisher.c' in sources
        has_static_gpu_seen = 'StaticGpuTableSeen' in sources['AcpiPlatform.c']
        retired_legacy = (label == 'current') or label.startswith('mutation-')
        results = []
        for name in case_names:
            record, hexes = run_case(binary, out, label, name, table_rows, aware,
                                     has_lps0=has_lps0, has_static_gpu_seen=has_static_gpu_seen,
                                     era=era, retired_legacy=retired_legacy)
            results.append(record)
            installs[(label, name)] = hexes
        summary['runs'][label] = {'era': era, 'loop_sha256': loop_sha,
                                  'units': [pathlib.Path(u).name for u in units],
                                  'command': command, 'cases': results}

    cur = summary['runs']['current']['cases']
    summary['current_pass'] = all(r['verdict'] == 'PASS' for r in cur)
    # Default boot: every surviving table installed by the merged loop equals
    # the quiet image's installed bytes verbatim, and retired CPUF/DISP/GPU
    # tables are never installed.
    retired_ids = {b'J813CPUF', b'AURA818D', b'AURA817G'}
    def drop_retired(hex_list):
        if hex_list is None:
            return None
        return [h for h in hex_list if bytes.fromhex(h)[16:24] not in retired_ids]
    def drop_retired_pair(pair):
        if pair is None:
            return None
        return (drop_retired(pair[0]), pair[1])
    summary['key_off_equals_quiet'] = {
        name: installs[('current', name)] is not None and
        len(installs[('current', name)][0]) == len(drop_retired(installs[('current', name)][0])) and
        installs[('current', name)][0] == drop_retired(installs[('quiet-7ad68eb', name)][0]) for name in KEY_OFF}
    summary['quiet_runs_pass'] = all(r['verdict'] == 'PASS' for r in summary['runs']['quiet-7ad68eb']['cases'])
    summary['pre_mu132_pass'] = all(r['verdict'] == 'PASS' for r in summary['runs']['pre-mu132-449acad']['cases'])
    summary['pre_mu132_delta'] = {
        't8132_nv2_off_dev_differs': (installs[('current', 'gicv2m/t8132-nv2-off')][0] !=
                                      drop_retired(installs[('pre-mu132-449acad', 'gicv2m/t8132-nv2-off')][0])),
        't8132_nv2_off_soc_differs': (installs[('current', 'gicv2m/t8132-nv2-off')][1] !=
                                      installs[('pre-mu132-449acad', 'gicv2m/t8132-nv2-off')][1]),
        't8142_nv2_off_equals': (installs[('current', 'gicv2m/t8142-nv2-off')] ==
                                 drop_retired_pair(installs[('pre-mu132-449acad', 'gicv2m/t8142-nv2-off')])),
        't8142_nv2_armed_equals': (installs[('current', 'gicv2m/t8142-nv2-armed')] ==
                                   drop_retired_pair(installs[('pre-mu132-449acad', 'gicv2m/t8142-nv2-armed')])),
    }
    base = summary['runs']['baseline-45087b59']['cases']
    boot145 = {'marker-absent', 'marker-zero', 'marker-short', 'wrong-chip',
               'cpuf-last-absent', 'mtp-withheld', 'usb-replace', 'usb-fail'}
    summary['baseline_caught'] = all(
        any('(F1)' in v for v in r.get('violations', [])) and any('(F2)' in v for v in r.get('violations', []))
        for r in base if r['case'] in boot145)
    summary['mutations_caught'] = {}
    for mname in MUTATIONS:
        rs = {r['case']: r for r in summary['runs'][f'mutation-{mname}']['cases']}
        summary['mutations_caught'][mname] = {
            'default_boot_failed': all(rs[n]['verdict'] == 'FAIL' for n in KEY_OFF),
            'violations': sorted({f for n in KEY_OFF for v in rs[n].get('violations', [])
                                  for f in re.findall(r'\((F\d+)\)', v)}),
            'failed_cases': sum(r['verdict'] == 'FAIL' for r in rs.values())}
    for mname in CSRT_MUTATIONS:
        rs = {r['case']: r for r in summary['runs'][f'mutation-{mname}']['cases']}
        summary['mutations_caught'][mname] = {
            'default_boot_failed': all(rs[n]['verdict'] == 'FAIL' for n in CSRT_MUTATION_CASES),
            'violations': sorted({f for n in CSRT_MUTATION_CASES for v in rs[n].get('violations', [])
                                  for f in re.findall(r'\((F\d+)\)', v)}),
            'failed_cases': sum(r['verdict'] == 'FAIL' for r in rs.values())}
    summary['result'] = 'PASS' if (summary['current_pass'] and all(summary['key_off_equals_quiet'].values())
                                   and summary['quiet_runs_pass'] and summary['pre_mu132_pass']
                                   and all(summary['pre_mu132_delta'].values())
                                   and summary['baseline_caught']
                                   and all(m['default_boot_failed'] for m in summary['mutations_caught'].values())
                                   ) else 'FAIL'
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({'result': summary['result'],
                      'current': {r['case']: r['verdict'] for r in cur},
                      'key_off_equals_quiet': summary['key_off_equals_quiet'],
                      'quiet_runs_pass': summary['quiet_runs_pass'],
                      'pre_mu132_pass': summary['pre_mu132_pass'],
                      'pre_mu132_delta': summary['pre_mu132_delta'],
                      'baseline_caught': summary['baseline_caught'],
                      'mutations_caught': summary['mutations_caught']}, indent=1))
    raise SystemExit(0 if summary['result'] == 'PASS' else 1)


if __name__ == '__main__':
    main()
