#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon

"""PRP-list 1 MiB batched NVMe read and bounce-buffer read-ahead tests."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "Tests" / "test_ans_prp_read_batch.c"
ANS = (
    REPO
    / "Silicon"
    / "Apple"
    / "AppleSiliconPkg"
    / "Drivers"
    / "AppleNANDStorageDxe"
)
SHARED = ANS / "Shared"
RUNTIME = ANS / "AppleNANDStorageDxe.c"


def _host_cc() -> str:
    hb = Path("/opt/homebrew/opt/llvm/bin/clang")
    if hb.is_file():
        return str(hb.resolve())
    for candidate in ("clang", "cc", "gcc"):
        path = shutil.which(candidate)
        if path:
            return path
    raise unittest.SkipTest("no host C compiler found")


class TestAnsPrpReadBatch(unittest.TestCase):
    def test_prp_list_batch_and_read_to_bounce_asan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "test_ans_prp_read_batch"
            build = subprocess.run(
                [
                    _host_cc(),
                    "-std=c11",
                    "-O1",
                    "-g",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer",
                    "-DSILICON_PLATFORM=6030",
                    f"-I{SHARED}",
                    str(SOURCE),
                    str(SHARED / "AppleNvmeBlockCore.c"),
                    str(SHARED / "AppleNvmeControllerCore.c"),
                    str(SHARED / "AppleNvmeCore.c"),
                    "-o",
                    str(binary),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("PASS ans_prp_read_batch", run.stdout)
            self.assertNotIn("FAIL:", run.stderr)

    def test_runtime_invalidates_read_cache_on_reset_write_and_ebs(self) -> None:
        runtime = RUNTIME.read_text(encoding="utf-8")
        self.assertIn("ntasi_ans_block_set_prp_read_batch", runtime)
        self.assertIn("ntasi_ans_block_read_to_bounce", runtime)
        for fn in ("AnsReset (", "AnsWriteBlocks (", "AnsExitBootServices ("):
            start = runtime.index(fn)
            end = runtime.index("\n}\n", start)
            body = runtime[start:end]
            self.assertIn("ReadCacheValid  = FALSE;", body, fn)


if __name__ == "__main__":
    unittest.main()
