/* SPDX-License-Identifier: MIT */
/*
 * TPM 2.0 CRB ACPI contract for Mu: the "TPM2" table and the MSFT0101
 * device hardware ID Windows binds its TPM driver to.
 *
 * Mirrors drivers/AppleTpmCrb/AppleTpmCrbCore.h in aurora-silicon/Glass,
 * which states this contract once for the EL2 CRB device (m1n1), Project Mu
 * and the host transport. Mu cannot include the Glass header (separate
 * repository and build), so the constants are copied here under the same
 * names. Tests/test_tpm_crb_acpi.py pins the expected values and checks the
 * two headers agree when a Glass checkout sits beside this tree.
 *
 * The MMIO locality page base is announced by the host in
 * /chosen/aura,tpm-base (8-byte little-endian u64) only when an emulated CRB
 * is attached. Without that property Mu publishes nothing and the boot has
 * no TPM, exactly as before this publisher existed.
 */
#ifndef AURA_TPM_CRB_ACPI_H_
#define AURA_TPM_CRB_ACPI_H_

/* /chosen property carrying the CRB locality page base (u64, little-endian). */
#define NTASI_TPM_ADT_BASE_PROP "aura,tpm-base"

/* CRB locality page geometry (TCG PC Client PTP v1.05, Tables 12 and 25). */
#define NTASI_TPM_CTRL_REQ      0x040u
#define NTASI_TPM_LOCALITY_SIZE 0x1000u

/* _HID of the TPM 2.0 ACPI device (Microsoft TEE ACPI Profile, 4.3.2). */
#define NTASI_TPM_ACPI_HID "MSFT0101"

/*
 * "TPM2" table, revision 4, 52 bytes, little-endian fields:
 *
 *   0x00 4  Signature              "TPM2"
 *   0x04 4  Length                 52
 *   0x08 1  Revision               4
 *   0x09 1  Checksum               sum of all 52 bytes is zero
 *   0x0a 6  OEM ID                 "AURORA"
 *   0x10 8  OEM Table ID           "AURATPM0"
 *   0x18 4  OEM Revision           1
 *   0x1c 4  Creator ID             "AUR "
 *   0x20 4  Creator Revision       1
 *   0x24 4  Flags                  PlatformClass in bits [15:0]: 0 = client
 *   0x28 8  AddressOfControlArea   locality_base + 0x40
 *   0x30 4  StartMethod            7 = Command Response Buffer
 */
#define NTASI_TPM2_ACPI_SIGNATURE             "TPM2"
#define NTASI_TPM2_ACPI_TABLE_LENGTH          52u
#define NTASI_TPM2_ACPI_REVISION              4u
#define NTASI_TPM2_ACPI_OEM_ID                "AURORA"
#define NTASI_TPM2_ACPI_OEM_TABLE_ID          "AURATPM0"
#define NTASI_TPM2_ACPI_OEM_REVISION          1u
#define NTASI_TPM2_ACPI_CREATOR_ID            "AUR "
#define NTASI_TPM2_ACPI_CREATOR_REVISION      1u
#define NTASI_TPM2_ACPI_FLAGS_OFFSET          36u
#define NTASI_TPM2_ACPI_CONTROL_AREA_OFFSET   40u
#define NTASI_TPM2_ACPI_START_METHOD_OFFSET   48u
#define NTASI_TPM2_ACPI_PLATFORM_CLASS_CLIENT 0u
#define NTASI_TPM2_ACPI_START_METHOD_CRB      7u

/*
 * The table points at the Control Area, TPM_CTRL_REQ (base + 0x40), not at
 * the locality page base: publishing the base would put the guest's first
 * CTRL_REQ write 0x40 bytes below the register the EL2 device decodes.
 */
#define NTASI_TPM_CTRL_AREA_OFFSET NTASI_TPM_CTRL_REQ

#endif /* AURA_TPM_CRB_ACPI_H_ */
