/** @file
  Host regression tests (ASan/UBSan) for ESP bios.cfg -> UEFI NVRAM mirroring
  in Silicon/Apple/AppleSiliconPkg/Include/AuroraBiosConfigRead.h.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#define AURORA_BIOS_HOST_TEST
#include "../Silicon/Apple/AppleSiliconPkg/Include/AuroraBiosConfigRead.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct {
  BOOLEAN  Present;
  UINT32   Attributes;
  UINT8    Data[512];
  UINTN    DataSize;
  UINT32   GetCalls;
  UINT32   DeleteCalls;
  UINT32   SetCalls;
  BOOLEAN  FailDelete;
  BOOLEAN  FailSet;
} FAKE_NVRAM;

static BOOLEAN
FakeGetVar (
  VOID     *Ctx,
  UINT32   *Attributes,
  UINTN    *DataSize,
  VOID     *Data,
  BOOLEAN  *BufferTooSmall
  )
{
  FAKE_NVRAM  *Nv = (FAKE_NVRAM *)Ctx;

  Nv->GetCalls++;
  *BufferTooSmall = FALSE;

  if (!Nv->Present) {
    return FALSE;
  }

  *Attributes = Nv->Attributes;
  if (*DataSize < Nv->DataSize) {
    *DataSize       = Nv->DataSize;
    *BufferTooSmall = TRUE;
    return FALSE;
  }

  memcpy (Data, Nv->Data, Nv->DataSize);
  *DataSize = Nv->DataSize;
  return TRUE;
}

static BOOLEAN
FakeDeleteVar (
  VOID  *Ctx
  )
{
  FAKE_NVRAM  *Nv = (FAKE_NVRAM *)Ctx;

  Nv->DeleteCalls++;
  if (Nv->FailDelete) {
    return FALSE;
  }

  Nv->Present    = FALSE;
  Nv->Attributes = 0u;
  Nv->DataSize   = 0u;
  memset (Nv->Data, 0, sizeof (Nv->Data));
  return TRUE;
}

static BOOLEAN
FakeSetVar (
  VOID        *Ctx,
  UINT32      Attributes,
  UINTN       DataSize,
  const VOID  *Data
  )
{
  FAKE_NVRAM  *Nv = (FAKE_NVRAM *)Ctx;

  Nv->SetCalls++;
  if (Nv->FailSet || (DataSize > sizeof (Nv->Data))) {
    return FALSE;
  }

  /* Match UEFI VariableRuntimeDxe: changing attributes in place without
   * deleting the existing variable first fails with EFI_INVALID_PARAMETER. */
  if (Nv->Present && (Nv->Attributes != Attributes)) {
    return FALSE;
  }

  Nv->Present    = TRUE;
  Nv->Attributes = Attributes;
  Nv->DataSize   = DataSize;
  memcpy (Nv->Data, Data, DataSize);
  return TRUE;
}

static void
MakeValidConfig (
  AURORA_BIOS_CONFIG  *Cfg
  )
{
  memset (Cfg, 0, sizeof (*Cfg));
  Cfg->Magic              = AURORA_BIOS_CONFIG_MAGIC;
  Cfg->Version            = AURORA_BIOS_CONFIG_VERSION;
  Cfg->PerformanceProfile = AURORA_PROFILE_BALANCED;
  Cfg->BootTimeoutSec     = 2u;
  Cfg->FastBoot           = 1u;
  Cfg->BootSplashLogo     = 0u;
  Cfg->DefaultBootTarget  = AURORA_BOOT_TARGET_OS;
  Cfg->GpuLocalPoolEnable = 1u;
  Cfg->ConsoleScaleMode   = 2u;
  Cfg->MouseSpeed         = 5u;
  Cfg->SerialDebugLevel   = AURORA_DEBUG_INFO;
  Cfg->UsbHidAutoConnect  = 0u;
  Cfg->ExternalUsbBoot    = 0u;
  Cfg->EnterBiosOnce      = 0u;
  Cfg->KbdBacklightLevel  = 2u;
  Cfg->DirectScanout      = 1u;
  Cfg->VirtualizationEnable = 1u;
  Cfg->CsmEnable          = 0u;
  Cfg->CsmBootMode        = AURORA_CSM_MODE_AUTO;
  Cfg->CsmTsoEnable       = 1u;
  Cfg->CsmHwMmuEnable     = 1u;
  Cfg->CsmVcpuCount       = 0u;
  Cfg->CsmRamMiB          = 2048u;
  Cfg->CsmBootDeviceOrder = AURORA_CSM_BOOT_AUTO;
  Cfg->CsmNicEnable       = 1u;
  Cfg->CsmPxeEnable       = 1u;
  Cfg->CsmAudioEnable     = 1u;
  Cfg->CsmUsbEnable       = 1u;
  Cfg->ArmBootDeviceOrder = AURORA_ARM_BOOT_UEFI_ORDER;
  Cfg->UiTheme            = AURORA_THEME_AURORA;
  Cfg->PcieResizableBar   = 1u;
  Cfg->TbtIommuMode       = AURORA_TBT_IOMMU_IDENTITY;
  Cfg->CsmFullHeightScale = 1u;
  Cfg->Crc32              = AuroraBiosConfigReadCrc32 (Cfg, AURORA_OFFSET_OF (AURORA_BIOS_CONFIG, Crc32));
}

static void
FinalizeConfig (
  AURORA_BIOS_CONFIG  *Cfg
  )
{
  Cfg->Crc32 = 0u;
  Cfg->Crc32 = AuroraBiosConfigReadCrc32 (Cfg, AURORA_OFFSET_OF (AURORA_BIOS_CONFIG, Crc32));
}

static AURORA_BIOS_NVRAM_SYNC_OPS
MakeOps (
  FAKE_NVRAM  *Nv
  )
{
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;

  Ops.GetVar    = FakeGetVar;
  Ops.DeleteVar = FakeDeleteVar;
  Ops.SetVar    = FakeSetVar;
  Ops.Ctx       = Nv;
  return Ops;
}

static void
TestMissingNvramPopulatedThenIdempotent (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          EspCfg;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&EspCfg);

  /* First boot after editing bios.cfg offline when nvram_{a,b}.bin lacks AuroraBiosConfig. */
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_UPDATED);
  assert (Nv.Present);
  assert (Nv.Attributes == AURORA_BIOS_CONFIG_NV_ATTRIBUTES);
  assert (Nv.DataSize == sizeof (EspCfg));
  assert (memcmp (Nv.Data, &EspCfg, sizeof (EspCfg)) == 0);
  assert (Nv.DeleteCalls == 0u);
  assert (Nv.SetCalls == 1u);

  /* Steady-state boot: byte-identical NVRAM must not trigger SetVariable or ESP flash writes. */
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_UNCHANGED);
  assert (Nv.DeleteCalls == 0u);
  assert (Nv.SetCalls == 1u);
}

static void
TestDivergentNvramUpdated (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          OldCfg;
  AURORA_BIOS_CONFIG          NewCfg;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&OldCfg);
  OldCfg.BootSplashLogo = 1u;
  FinalizeConfig (&OldCfg);

  assert (FakeSetVar (&Nv, AURORA_BIOS_CONFIG_NV_ATTRIBUTES, sizeof (OldCfg), &OldCfg));
  Nv.SetCalls = 0u;

  /* Offline edit flips BootSplashLogo 1 -> 0 in ESP bios.cfg. */
  NewCfg                = OldCfg;
  NewCfg.BootSplashLogo = 0u;
  FinalizeConfig (&NewCfg);

  assert (AuroraSyncEspBiosConfigToNvramWithOps (&NewCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_UPDATED);
  assert (Nv.DeleteCalls == 0u);
  assert (Nv.SetCalls == 1u);
  assert (Nv.DataSize == sizeof (NewCfg));
  assert (memcmp (Nv.Data, &NewCfg, sizeof (NewCfg)) == 0);
}

static void
TestV8NvramUpgradedToV9 (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          V8Cfg;
  AURORA_BIOS_CONFIG          MigratedEsp;
  UINT32                      V8Crc;
  UINT8                       *CrcDst;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&V8Cfg);
  V8Cfg.Version            = AURORA_BIOS_CONFIG_V8_VERSION;
  V8Cfg.CsmFullHeightScale = 0u;
  V8Crc                    = AuroraBiosConfigReadCrc32 (&V8Cfg, AURORA_BIOS_CONFIG_V8_CRC_OFFSET);
  CrcDst                   = (UINT8 *)&V8Cfg + AURORA_BIOS_CONFIG_V8_CRC_OFFSET;
  CrcDst[0]                = (UINT8)(V8Crc & 0xFFu);
  CrcDst[1]                = (UINT8)((V8Crc >> 8) & 0xFFu);
  CrcDst[2]                = (UINT8)((V8Crc >> 16) & 0xFFu);
  CrcDst[3]                = (UINT8)((V8Crc >> 24) & 0xFFu);

  assert (FakeSetVar (&Nv, AURORA_BIOS_CONFIG_NV_ATTRIBUTES, AURORA_BIOS_CONFIG_V8_SIZE, &V8Cfg));
  Nv.SetCalls = 0u;

  MigratedEsp = V8Cfg;
  assert (AuroraBiosConfigMigrateV8InPlace (&MigratedEsp, AURORA_BIOS_CONFIG_V8_SIZE, AuroraBiosConfigReadCrc32));
  assert (AuroraBiosConfigValidateStruct (&MigratedEsp));

  assert (AuroraSyncEspBiosConfigToNvramWithOps (&MigratedEsp, &Ops) == AURORA_BIOS_NVRAM_SYNC_UPDATED);
  assert (Nv.DataSize == sizeof (MigratedEsp));
  assert (Nv.DeleteCalls == 0u);
  assert (Nv.SetCalls == 1u);
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&MigratedEsp, &Ops) == AURORA_BIOS_NVRAM_SYNC_UNCHANGED);
  assert (Nv.SetCalls == 1u);
}

static void
TestAttributeMismatchDeletesBeforeSet (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          EspCfg;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&EspCfg);

  /* Volatile variable (missing EFI_VARIABLE_NON_VOLATILE) with identical payload. */
  assert (FakeSetVar (
            &Nv,
            EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS,
            sizeof (EspCfg),
            &EspCfg
            ));
  Nv.SetCalls = 0u;

  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_UPDATED);
  assert (Nv.DeleteCalls == 1u);
  assert (Nv.SetCalls == 1u);
  assert (Nv.Attributes == AURORA_BIOS_CONFIG_NV_ATTRIBUTES);
  assert (memcmp (Nv.Data, &EspCfg, sizeof (EspCfg)) == 0);
}

static void
TestOversizedCorruptNvramReplaced (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          EspCfg;
  UINT8                       Junk[400];

  memset (&Nv, 0, sizeof (Nv));
  memset (Junk, 0xA5, sizeof (Junk));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&EspCfg);

  assert (FakeSetVar (
            &Nv,
            EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS,
            sizeof (Junk),
            Junk
            ));
  Nv.SetCalls = 0u;

  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_UPDATED);
  assert (Nv.DeleteCalls == 1u);
  assert (Nv.SetCalls == 1u);
  assert (Nv.Attributes == AURORA_BIOS_CONFIG_NV_ATTRIBUTES);
  assert (Nv.DataSize == sizeof (EspCfg));
  assert (memcmp (Nv.Data, &EspCfg, sizeof (EspCfg)) == 0);
}

static void
TestInvalidEspConfigIgnored (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          GoodNv;
  AURORA_BIOS_CONFIG          BadCfg;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&GoodNv);
  assert (FakeSetVar (&Nv, AURORA_BIOS_CONFIG_NV_ATTRIBUTES, sizeof (GoodNv), &GoodNv));
  Nv.SetCalls = 0u;

  assert (AuroraSyncEspBiosConfigToNvramWithOps (NULL, &Ops) == AURORA_BIOS_NVRAM_SYNC_INVALID);

  /* Corrupt CRC32. */
  BadCfg        = GoodNv;
  BadCfg.Crc32 ^= 1u;
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&BadCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_INVALID);

  /* Valid CRC32, out-of-range field. */
  BadCfg                = GoodNv;
  BadCfg.BootSplashLogo = 2u;
  FinalizeConfig (&BadCfg);
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&BadCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_INVALID);

  assert (Nv.DeleteCalls == 0u);
  assert (Nv.SetCalls == 0u);
  assert (memcmp (Nv.Data, &GoodNv, sizeof (GoodNv)) == 0);
}

static void
TestErrorPropagation (
  void
  )
{
  FAKE_NVRAM                  Nv;
  AURORA_BIOS_NVRAM_SYNC_OPS  Ops;
  AURORA_BIOS_CONFIG          EspCfg;

  memset (&Nv, 0, sizeof (Nv));
  Ops = MakeOps (&Nv);
  MakeValidConfig (&EspCfg);

  Nv.FailSet = TRUE;
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_ERROR);

  Nv.FailSet = FALSE;
  assert (FakeSetVar (
            &Nv,
            EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS,
            sizeof (EspCfg),
            &EspCfg
            ));
  Nv.FailDelete = TRUE;
  assert (AuroraSyncEspBiosConfigToNvramWithOps (&EspCfg, &Ops) == AURORA_BIOS_NVRAM_SYNC_ERROR);
}

static void
TestInternalGptEspCandidateClassification (
  void
  )
{
  /* Only non-removable GPT ESP on internal storage qualifies. */
  assert (AuroraIsInternalGptEspCandidate (TRUE, FALSE, TRUE, FALSE, FALSE));

  /* Reject missing BlockIo, removable media, non-ESP FAT32, USB/SD/eMMC, RAM-disk/CDROM/FV. */
  assert (!AuroraIsInternalGptEspCandidate (FALSE, FALSE, TRUE, FALSE, FALSE));
  assert (!AuroraIsInternalGptEspCandidate (TRUE, TRUE, TRUE, FALSE, FALSE));
  assert (!AuroraIsInternalGptEspCandidate (TRUE, FALSE, FALSE, FALSE, FALSE));
  assert (!AuroraIsInternalGptEspCandidate (TRUE, FALSE, TRUE, TRUE, FALSE));
  assert (!AuroraIsInternalGptEspCandidate (TRUE, FALSE, TRUE, FALSE, TRUE));
}

typedef struct {
  BOOLEAN             HaveInternalEsp;
  AURORA_BIOS_CONFIG  InternalEspCfg;
  BOOLEAN             HaveNvram;
  AURORA_BIOS_CONFIG  NvramCfg;
  BOOLEAN             HaveFallbackMedia;
  AURORA_BIOS_CONFIG  FallbackCfg;
  UINTN               MirrorCalls;
  AURORA_BIOS_CONFIG  MirroredCfg;
} FAKE_LOAD_ENV;

static BOOLEAN
FakeLoadInternalEsp (
  void                *Ctx,
  AURORA_BIOS_CONFIG  *Cfg
  )
{
  FAKE_LOAD_ENV  *Env = (FAKE_LOAD_ENV *)Ctx;

  if (!Env->HaveInternalEsp) {
    return FALSE;
  }
  *Cfg = Env->InternalEspCfg;
  return TRUE;
}

static BOOLEAN
FakeLoadNvram (
  void                *Ctx,
  AURORA_BIOS_CONFIG  *Cfg
  )
{
  FAKE_LOAD_ENV  *Env = (FAKE_LOAD_ENV *)Ctx;

  if (!Env->HaveNvram) {
    return FALSE;
  }
  *Cfg = Env->NvramCfg;
  return TRUE;
}

static BOOLEAN
FakeLoadFallback (
  void                *Ctx,
  AURORA_BIOS_CONFIG  *Cfg
  )
{
  FAKE_LOAD_ENV  *Env = (FAKE_LOAD_ENV *)Ctx;

  if (!Env->HaveFallbackMedia) {
    return FALSE;
  }
  *Cfg = Env->FallbackCfg;
  return TRUE;
}

static void
FakeMirror (
  void                      *Ctx,
  const AURORA_BIOS_CONFIG  *EspCfg
  )
{
  FAKE_LOAD_ENV  *Env = (FAKE_LOAD_ENV *)Ctx;

  Env->MirrorCalls++;
  Env->MirroredCfg = *EspCfg;
}

static void
TestLoadPrecedenceInternalEspThenNvramThenFallback (
  void
  )
{
  FAKE_LOAD_ENV                Env;
  AURORA_BIOS_CONFIG_LOAD_OPS  Ops;
  AURORA_BIOS_CONFIG           Out;
  BOOLEAN                      Mirrored = FALSE;

  memset (&Env, 0, sizeof (Env));
  Ops.LoadInternalEsp   = FakeLoadInternalEsp;
  Ops.LoadNvram         = FakeLoadNvram;
  Ops.LoadFallbackMedia = FakeLoadFallback;
  Ops.MirrorToNvram     = FakeMirror;
  Ops.Ctx               = &Env;

  /* 1. No internal ESP, persistent NVRAM has ExternalUsbBoot=0, USB stick tries ExternalUsbBoot=1:
   *    NVRAM MUST win over removable media and nothing is mirrored. */
  Env.HaveInternalEsp = FALSE;
  Env.HaveNvram       = TRUE;
  MakeValidConfig (&Env.NvramCfg);
  Env.NvramCfg.ExternalUsbBoot = 0u;
  FinalizeConfig (&Env.NvramCfg);

  Env.HaveFallbackMedia = TRUE;
  MakeValidConfig (&Env.FallbackCfg);
  Env.FallbackCfg.ExternalUsbBoot = 1u;
  FinalizeConfig (&Env.FallbackCfg);

  assert (AuroraLoadBiosConfigWithOps (&Out, &Ops, &Mirrored) == AURORA_BIOS_CFG_SOURCE_NVRAM);
  assert (Out.ExternalUsbBoot == 0u);
  assert (Env.MirrorCalls == 0u);
  assert (!Mirrored);

  /* 2. Neither internal ESP nor NVRAM exists: fallback/removable media is used for this boot
   *    and NEVER mirrored into persistent NVRAM. */
  Env.HaveNvram = FALSE;
  assert (AuroraLoadBiosConfigWithOps (&Out, &Ops, &Mirrored) == AURORA_BIOS_CFG_SOURCE_FALLBACK_MEDIA);
  assert (Out.ExternalUsbBoot == 1u);
  assert (Env.MirrorCalls == 0u);
  assert (!Mirrored);

  /* 3. Internal GPT ESP present: wins over both NVRAM and fallback, mirrors once per boot. */
  Env.HaveInternalEsp = TRUE;
  Env.HaveNvram       = TRUE;
  MakeValidConfig (&Env.InternalEspCfg);
  Env.InternalEspCfg.BootSplashLogo = 0u;
  FinalizeConfig (&Env.InternalEspCfg);

  assert (AuroraLoadBiosConfigWithOps (&Out, &Ops, &Mirrored) == AURORA_BIOS_CFG_SOURCE_INTERNAL_ESP);
  assert (Out.BootSplashLogo == 0u);
  assert (Env.MirrorCalls == 1u);
  assert (Mirrored);
  assert (memcmp (&Env.MirroredCfg, &Env.InternalEspCfg, sizeof (Out)) == 0);

  /* Second call does not re-mirror. */
  assert (AuroraLoadBiosConfigWithOps (&Out, &Ops, &Mirrored) == AURORA_BIOS_CFG_SOURCE_INTERNAL_ESP);
  assert (Env.MirrorCalls == 1u);
}

int
main (
  void
  )
{
  TestMissingNvramPopulatedThenIdempotent ();
  TestDivergentNvramUpdated ();
  TestV8NvramUpgradedToV9 ();
  TestAttributeMismatchDeletesBeforeSet ();
  TestOversizedCorruptNvramReplaced ();
  TestInvalidEspConfigIgnored ();
  TestErrorPropagation ();
  TestInternalGptEspCandidateClassification ();
  TestLoadPrecedenceInternalEspThenNvramThenFallback ();

  printf ("PASS: AuroraBiosConfig ESP->NVRAM sync host tests (9/9)\n");
  return 0;
}
