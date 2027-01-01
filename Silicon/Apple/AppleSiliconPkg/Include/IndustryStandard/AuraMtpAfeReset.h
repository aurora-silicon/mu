/** @file
  Trackpad AFE reset through Aura, for firmware that has no SMC driver.

  A trackpad with power method 2 needs its AFE held in reset across the firmware
  upload. Where the ADT makes that line an SMC function, a standalone Aura drives it
  on request and says so in /chosen. Match public Aura hv.h.

  The including file provides AppleDTLib.h and BaseMemoryLib.h.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/
#ifndef AURA_MTP_AFE_RESET_H_
#define AURA_MTP_AFE_RESET_H_

#define AURA_MTP_AFE_RESET_PROPERTY  "aura,mtp-afe-reset-hvc-v1"
#define AURA_WIN_AFE_RESET_HVC_CALL  0x4155524146450000ULL /* "AURAFE\0\0" */
#define AURA_WIN_AFE_RESET_HVC_ACK   0x415552414F4B0000ULL /* "AURAOK\0\0" */

static inline BOOLEAN
AuraMtpAfeResetOffered (
  VOID
  )
{
  dt_node_t  *Chosen = dt_get ("/chosen");
  UINTN      Len     = 0u;
  CONST VOID *Prop;
  UINT32     Enabled = 0u;

  if (Chosen == NULL) {
    return FALSE;
  }

  Prop = dt_prop (Chosen, AURA_MTP_AFE_RESET_PROPERTY, &Len);
  if ((Prop == NULL) || (Len != sizeof (Enabled))) {
    return FALSE;
  }

  CopyMem (&Enabled, Prop, sizeof (Enabled));
  return (BOOLEAN)(Enabled == 1u);
}

static inline BOOLEAN
AuraMtpSetAfeReset (
  IN BOOLEAN  Assert
  )
{
 #if defined (__aarch64__)
  register UINT64  X0 __asm__ ("x0") = AURA_WIN_AFE_RESET_HVC_CALL;
  register UINT64  X1 __asm__ ("x1") = Assert ? 1ULL : 0ULL;
  register UINT64  X2 __asm__ ("x2") = 0;
  register UINT64  X3 __asm__ ("x3") = 0;

  __asm__ volatile (
    "hvc #0"
    : "+r" (X0), "+r" (X1), "+r" (X2), "+r" (X3)
    :
    : "memory"
    );

  return (BOOLEAN)((X0 == AURA_WIN_AFE_RESET_HVC_ACK) && (X1 == 0ULL));
 #else
  (VOID)Assert;
  return FALSE;
 #endif
}

#endif
