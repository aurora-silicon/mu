/** @file
  Wireless DART handoff v2 reservation derivation.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef NTASI_WIRELESS_RESERVATION_LIB_H_
#define NTASI_WIRELESS_RESERVATION_LIB_H_

#include <Uefi/UefiBaseType.h>

/**
  Derive the 16 KiB-aligned wireless DART handoff v2 reservation. Aura
  advertises a mapped window on T8132. Standalone uses a 64 KiB guard
  at the guest limit to avoid iBoot carveouts. Proxy boots and other
  platforms place the window at the top of physical RAM.
  In either case it must fit above the guest with at least 16 KiB to spare.

  @param[in]  SystemMemoryBase  Base of the firmware's system memory.
  @param[in]  SystemMemoryTop   Top of the guest's system memory.
  @param[out] ReservationBase   Base of the reservation, 0 on failure.
  @param[out] ReservationSize   Size of the reservation, 0 on failure.

  @retval TRUE   The reservation was derived.
  @retval FALSE  boot_args were missing or unusable, or the reservation would
                 not fit; wireless is withheld (logged).
**/
BOOLEAN
EFIAPI
NtasiDeriveWirelessReservation (
  IN  EFI_PHYSICAL_ADDRESS  SystemMemoryBase,
  IN  EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  OUT EFI_PHYSICAL_ADDRESS  *ReservationBase,
  OUT UINT32                *ReservationSize
  );

#endif
