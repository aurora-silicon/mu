/** @file
  Lightweight header-only UEFI NVRAM reader and validator for AURORA_BIOS_CONFIG.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef AURORA_BIOS_CONFIG_READ_H_
#define AURORA_BIOS_CONFIG_READ_H_

#ifndef AURORA_BIOS_HOST_TEST
#include <Uefi.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#else
#ifndef EFI_VARIABLE_NON_VOLATILE
#define EFI_VARIABLE_NON_VOLATILE        0x00000001u
#define EFI_VARIABLE_BOOTSERVICE_ACCESS  0x00000002u
#define EFI_VARIABLE_RUNTIME_ACCESS      0x00000004u
#endif
#endif
#include "../Application/AuroraBios/AuroraBiosConfig.h"

#define AURORA_BIOS_CONFIG_NV_ATTRIBUTES \
  (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)

typedef enum {
  AURORA_BIOS_NVRAM_SYNC_INVALID = 0,
  AURORA_BIOS_NVRAM_SYNC_UNCHANGED,
  AURORA_BIOS_NVRAM_SYNC_UPDATED,
  AURORA_BIOS_NVRAM_SYNC_ERROR
} AURORA_BIOS_NVRAM_SYNC_RESULT;

typedef struct {
  BOOLEAN  (*GetVar)(
    VOID    *Ctx,
    UINT32  *Attributes,
    UINTN   *DataSize,
    VOID    *Data,
    BOOLEAN *BufferTooSmall
    );
  BOOLEAN  (*DeleteVar)(
    VOID    *Ctx
    );
  BOOLEAN  (*SetVar)(
    VOID        *Ctx,
    UINT32      Attributes,
    UINTN       DataSize,
    const VOID  *Data
    );
  VOID     *Ctx;
} AURORA_BIOS_NVRAM_SYNC_OPS;

static inline BOOLEAN
AuroraBiosConfigBytesEqual (
  const VOID  *Left,
  const VOID  *Right,
  UINTN       Length
  )
{
  const UINT8  *A = (const UINT8 *)Left;
  const UINT8  *B = (const UINT8 *)Right;
  UINTN        I;

  for (I = 0; I < Length; I++) {
    if (A[I] != B[I]) {
      return FALSE;
    }
  }

  return TRUE;
}

static inline UINT32
AuroraBiosConfigReadCrc32 (
  const VOID  *Data,
  UINTN       Length
  )
{
  const UINT8  *Bytes = (const UINT8 *)Data;
  UINT32       Crc    = 0xFFFFFFFFu;
  UINTN        I;
  UINTN        Bit;

  for (I = 0; I < Length; I++) {
    Crc ^= (UINT32)Bytes[I];
    for (Bit = 0; Bit < 8u; Bit++) {
      if ((Crc & 1u) != 0u) {
        Crc = (Crc >> 1) ^ 0xEDB88320u;
      } else {
        Crc >>= 1;
      }
    }
  }

  return ~Crc;
}

static inline BOOLEAN
AuroraBiosConfigValidateStruct (
  const AURORA_BIOS_CONFIG  *Cfg
  )
{
  UINT32  Expected;

  if (Cfg == NULL) {
    return FALSE;
  }

  if ((Cfg->Magic != AURORA_BIOS_CONFIG_MAGIC) ||
      (Cfg->Version != AURORA_BIOS_CONFIG_VERSION))
  {
    return FALSE;
  }

  Expected = AuroraBiosConfigReadCrc32 (Cfg, AURORA_OFFSET_OF (AURORA_BIOS_CONFIG, Crc32));
  if (Expected != Cfg->Crc32) {
    return FALSE;
  }

  if ((Cfg->PerformanceProfile > AURORA_PROFILE_QUIET) ||
      (Cfg->BootTimeoutSec > 10u) ||
      (Cfg->FastBoot > 1u) ||
      (Cfg->BootSplashLogo > 1u) ||
      (Cfg->DefaultBootTarget > AURORA_BOOT_TARGET_CSM) ||
      (Cfg->GpuLocalPoolEnable > 1u) ||
      (Cfg->ConsoleScaleMode < 1u) || (Cfg->ConsoleScaleMode > 2u) ||
      (Cfg->MouseSpeed < 1u) || (Cfg->MouseSpeed > 10u) ||
      (Cfg->SerialDebugLevel > AURORA_DEBUG_VERBOSE) ||
      (Cfg->UsbHidAutoConnect > 1u) ||
      (Cfg->ExternalUsbBoot > 1u) ||
      (Cfg->EnterBiosOnce > 1u) ||
      (Cfg->KbdBacklightLevel > 4u) ||
      (Cfg->DirectScanout > 1u) ||
      (Cfg->VirtualizationEnable > 1u) ||
      (Cfg->CsmEnable > 1u) ||
      (Cfg->CsmBootMode > AURORA_CSM_MODE_UEFI_IA32) ||
      (Cfg->CsmTsoEnable > 1u) ||
      (Cfg->CsmHwMmuEnable > 1u) ||
      ((Cfg->CsmVcpuCount != 0u) && (Cfg->CsmVcpuCount != 1u) && (Cfg->CsmVcpuCount != 2u) && (Cfg->CsmVcpuCount != 4u)) ||
      (Cfg->CsmRamMiB < 256u) || (Cfg->CsmRamMiB > 4096u) ||
      (Cfg->CsmBootDeviceOrder > AURORA_CSM_BOOT_PXE) ||
      (Cfg->CsmNicEnable > 1u) ||
      (Cfg->CsmPxeEnable > 1u) ||
      (Cfg->CsmAudioEnable > 1u) ||
      (Cfg->CsmUsbEnable > 1u) ||
      (Cfg->ArmBootDeviceOrder > AURORA_ARM_BOOT_PXE) ||
      (Cfg->UiTheme >= AURORA_THEME_COUNT) ||
      (Cfg->PcieResizableBar > 1u) ||
      (Cfg->TbtIommuMode >= AURORA_TBT_IOMMU_COUNT) ||
      (Cfg->CsmFullHeightScale > 1u))
  {
    return FALSE;
  }

  return TRUE;
}

static inline AURORA_BIOS_NVRAM_SYNC_RESULT
AuroraSyncEspBiosConfigToNvramWithOps (
  const AURORA_BIOS_CONFIG          *EspCfg,
  const AURORA_BIOS_NVRAM_SYNC_OPS  *Ops
  )
{
  AURORA_BIOS_CONFIG  NvramCfg;
  UINT32              NvramAttrs = 0u;
  UINTN               NvramSize  = sizeof (NvramCfg);
  BOOLEAN             TooSmall   = FALSE;
  BOOLEAN             HaveNvram;

  if ((EspCfg == NULL) || !AuroraBiosConfigValidateStruct (EspCfg)) {
    return AURORA_BIOS_NVRAM_SYNC_INVALID;
  }

  if ((Ops == NULL) || (Ops->GetVar == NULL) || (Ops->SetVar == NULL)) {
    return AURORA_BIOS_NVRAM_SYNC_ERROR;
  }

  HaveNvram = Ops->GetVar (Ops->Ctx, &NvramAttrs, &NvramSize, &NvramCfg, &TooSmall);
  if (HaveNvram &&
      (NvramAttrs == AURORA_BIOS_CONFIG_NV_ATTRIBUTES) &&
      (NvramSize == sizeof (AURORA_BIOS_CONFIG)) &&
      AuroraBiosConfigBytesEqual (&NvramCfg, EspCfg, sizeof (AURORA_BIOS_CONFIG)))
  {
    return AURORA_BIOS_NVRAM_SYNC_UNCHANGED;
  }

  if (TooSmall || (HaveNvram && (NvramAttrs != AURORA_BIOS_CONFIG_NV_ATTRIBUTES))) {
    if ((Ops->DeleteVar == NULL) || !Ops->DeleteVar (Ops->Ctx)) {
      return AURORA_BIOS_NVRAM_SYNC_ERROR;
    }
  }

  if (!Ops->SetVar (Ops->Ctx, AURORA_BIOS_CONFIG_NV_ATTRIBUTES, sizeof (AURORA_BIOS_CONFIG), EspCfg)) {
    return AURORA_BIOS_NVRAM_SYNC_ERROR;
  }

  return AURORA_BIOS_NVRAM_SYNC_UPDATED;
}

typedef enum {
  AURORA_BIOS_CFG_SOURCE_NONE = 0,
  AURORA_BIOS_CFG_SOURCE_INTERNAL_ESP,
  AURORA_BIOS_CFG_SOURCE_NVRAM,
  AURORA_BIOS_CFG_SOURCE_FALLBACK_MEDIA
} AURORA_BIOS_CFG_SOURCE;

typedef struct {
  BOOLEAN  (*LoadInternalEsp)(
    VOID                *Ctx,
    AURORA_BIOS_CONFIG  *Cfg
    );
  BOOLEAN  (*LoadNvram)(
    VOID                *Ctx,
    AURORA_BIOS_CONFIG  *Cfg
    );
  BOOLEAN  (*LoadFallbackMedia)(
    VOID                *Ctx,
    AURORA_BIOS_CONFIG  *Cfg
    );
  VOID     (*MirrorToNvram)(
    VOID                      *Ctx,
    const AURORA_BIOS_CONFIG  *EspCfg
    );
  VOID     *Ctx;
} AURORA_BIOS_CONFIG_LOAD_OPS;

// Matches AppleEspNvramDxe InspectVolumeCandidate(): only non-removable GPT ESP
// partitions on internal storage (rejecting USB/SD/eMMC and RAM-disk/CDROM/FV)
// qualify as the trusted internal ESP for persistent NVRAM mirroring.
static inline BOOLEAN
AuroraIsInternalGptEspCandidate (
  BOOLEAN  HasBlockIo,
  BOOLEAN  RemovableMedia,
  BOOLEAN  IsGptEsp,
  BOOLEAN  HasExternalBus,
  BOOLEAN  HasNonDiskMedia
  )
{
  return (BOOLEAN)(HasBlockIo && !RemovableMedia && IsGptEsp && !HasExternalBus && !HasNonDiskMedia);
}

// Strict config load precedence:
//   1. Internal GPT ESP \EFI\Aurora\bios.cfg (mirrored once into UEFI NVRAM)
//   2. Persistent UEFI NVRAM AuroraBiosConfig variable
//   3. Fallback / removable media \EFI\Aurora\bios.cfg (never mirrored)
static inline AURORA_BIOS_CFG_SOURCE
AuroraLoadBiosConfigWithOps (
  AURORA_BIOS_CONFIG                 *Cfg,
  const AURORA_BIOS_CONFIG_LOAD_OPS  *Ops,
  BOOLEAN                            *MirroredToNvram
  )
{
  if ((Cfg == NULL) || (Ops == NULL)) {
    return AURORA_BIOS_CFG_SOURCE_NONE;
  }

  if ((Ops->LoadInternalEsp != NULL) && Ops->LoadInternalEsp (Ops->Ctx, Cfg)) {
    if ((Ops->MirrorToNvram != NULL) &&
        ((MirroredToNvram == NULL) || !(*MirroredToNvram)))
    {
      Ops->MirrorToNvram (Ops->Ctx, Cfg);
      if (MirroredToNvram != NULL) {
        *MirroredToNvram = TRUE;
      }
    }
    return AURORA_BIOS_CFG_SOURCE_INTERNAL_ESP;
  }

  if ((Ops->LoadNvram != NULL) && Ops->LoadNvram (Ops->Ctx, Cfg)) {
    return AURORA_BIOS_CFG_SOURCE_NVRAM;
  }

  if ((Ops->LoadFallbackMedia != NULL) && Ops->LoadFallbackMedia (Ops->Ctx, Cfg)) {
    return AURORA_BIOS_CFG_SOURCE_FALLBACK_MEDIA;
  }

  return AURORA_BIOS_CFG_SOURCE_NONE;
}

#ifndef AURORA_BIOS_HOST_TEST
static inline BOOLEAN
AuroraReadBiosConfigFromNvram (
  OUT AURORA_BIOS_CONFIG  *OutCfg
  )
{
  STATIC EFI_GUID     ConfigGuid = AURORA_BIOS_CONFIG_GUID_INIT;
  AURORA_BIOS_CONFIG  Tmp;
  UINTN               VarSize;
  EFI_STATUS          Status;

  if ((OutCfg == NULL) || (gRT == NULL) || (gRT->GetVariable == NULL)) {
    return FALSE;
  }

  VarSize = sizeof (Tmp);
  Status  = gRT->GetVariable (
                   AURORA_BIOS_CONFIG_VAR_NAME,
                   &ConfigGuid,
                   NULL,
                   &VarSize,
                   &Tmp
                   );
  if (EFI_ERROR (Status) ||
      ((VarSize != sizeof (Tmp)) && !AuroraBiosConfigMigrateV8InPlace (&Tmp, VarSize, AuroraBiosConfigReadCrc32)) ||
      !AuroraBiosConfigValidateStruct (&Tmp)) {
    return FALSE;
  }

  *OutCfg = Tmp;
  return TRUE;
}
#endif  // !AURORA_BIOS_HOST_TEST

#endif  // AURORA_BIOS_CONFIG_READ_H_
