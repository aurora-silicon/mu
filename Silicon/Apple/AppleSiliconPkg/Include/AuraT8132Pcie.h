/** @file
  T8132 PCIe handoff from Aura. The guest ADT carries one little-endian
  UINT32. Standalone uses a fixed GICv2m doorbell and a guarded window
  above guest RAM. Proxy boots follow the NV2 setting and use physical
  RAM top. Neither mode may read an NWH2 descriptor until Aura maps it.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef AURA_T8132_PCIE_H_
#define AURA_T8132_PCIE_H_

#include <Library/AppleDTLib.h>
#include <Library/PcdLib.h>

#define AURA_PCIE_STANDALONE  1U
#define AURA_PCIE_NWH2_READY  2U

STATIC
UINT32
AuraT8132PcieFlags (
  VOID
  )
{
  dt_node_t     *Chosen;
  CONST UINT32  *Flags;
  UINTN         Size;

  if (FixedPcdGet32 (PcdAppleSocIdentifier) != 0x8132) {
    return 0;
  }

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return 0;
  }

  Size  = 0;
  Flags = dt_node_prop (Chosen, "aura,windows-pcie-v1", &Size);
  if ((Flags == NULL) || (Size != sizeof (*Flags)) ||
      ((*Flags & ~(AURA_PCIE_STANDALONE | AURA_PCIE_NWH2_READY)) != 0))
  {
    return 0;
  }

  return *Flags;
}

#endif
