# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Guard the status path from the auth store to the Secure Boot screen.

A missing store or invalid header must not look like an unchanged snapshot.
A successful ordinary NVRAM write must not hide an authvars failure. A missing
protocol or failed flush must reach the user even after a successful edit.
"""
from pathlib import Path
import unittest

PKG = Path(__file__).resolve().parents[1] / "Silicon/Apple/AppleSiliconPkg"


class AuthVarsFlush(unittest.TestCase):
    def test_store_status(self):
        driver = (PKG / "Drivers/AppleEspNvramDxe/AppleEspNvramDxe.c").read_text()
        store = driver.split("\nFlushAuthVarsStoreToEsp (", 1)[1]
        before_crc, after_crc = store.split("PayloadCrc = AuraSecBootCrc32", 1)
        self.assertNotIn("return EFI_SUCCESS;", before_crc)
        self.assertIn("return EFI_SUCCESS;", after_crc.split("NextGen =", 1)[0])
        flush = driver.split("AuthStatus = FlushAuthVarsStoreToEsp", 1)[1].split("mFlushing = FALSE", 1)[0]
        self.assertIn("!EFI_ERROR (Status) && (AuthStatus != EFI_SUCCESS)", flush)
        self.assertIn("Status = AuthStatus;", flush)

    def test_flush_warning_does_not_advance_either_slot(self):
        driver = (PKG / "Drivers/AppleEspNvramDxe/AppleEspNvramDxe.c").read_text()
        writes = driver.split("Status = WriteEspFileAtomicSlot (")[1:]
        self.assertEqual(len(writes), 2)
        for write in writes:
            # Caching an unconfirmed CRC would suppress a retry of the same data.
            self.assertIn("if (Status == EFI_SUCCESS)", write.split("= TargetSlot;", 1)[0])

    def test_screen_checks_flush_result_before_success(self):
        bios = (PKG / "Application/AuroraBios/AuroraBios.c").read_text()
        action = bios.split("\nHandleSecBootAction (", 1)[1].split("\n}", 1)[0]
        self.assertIn("FlushStatus = FlushEspNvramAndAuthVars ();", action)
        self.assertLess(action.index("FlushStatus != EFI_SUCCESS"), action.index("flushed to ESP"))
        self.assertIn("ESP save unconfirmed", action)

    def test_slot_replacement_requires_confirmed_delete_and_write(self):
        # A failed delete can leave a longer file. The reader rejects trailing
        # bytes, even if writing a shorter payload and flushing both succeed.
        # A failed lookup must not be treated as an absent file, and a later
        # successful flush must not overwrite an earlier write warning.
        driver = (PKG / "Drivers/AppleEspNvramDxe/AppleEspNvramDxe.c").read_text()
        slot = driver.split("\nWriteEspFileAtomicSlot (", 1)[1].split("\n}", 1)[0]
        replace = slot.split("Dir->Close (Dir);", 1)[1].split("&File,", 1)[0]
        self.assertIn("Status = Old->Delete (Old);", replace)
        self.assertIn("Status != EFI_NOT_FOUND", replace)
        self.assertRegex(replace, r"Old->Delete \(Old\);\s+if \(Status != EFI_SUCCESS\) \{\s+return Status;")
        write = slot.split("Status = File->Write", 1)[1].split("Written += Chunk;", 1)[0]
        self.assertIn("Status != EFI_SUCCESS", write)
        self.assertIn("return (Status != EFI_SUCCESS) ? Status : EFI_DEVICE_ERROR;", write)
