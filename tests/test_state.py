# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ax6kit.errors import KitError
from ax6kit.state import FlashState, STEP_IDS, StateLock


class TestState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "state.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_and_atomic_save(self):
        st = FlashState.load(self.path)
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(st.current_step(), "s0_assets")
        st.mark_active("s0_assets")
        st.mark_done("s0_assets", {"count": 3})
        raw = json.load(open(self.path, encoding="utf-8"))
        self.assertEqual(raw["steps"]["s0_assets"]["status"], "done")
        self.assertEqual(raw["steps"]["s0_assets"]["evidence"]["count"], 3)
        self.assertEqual(st.current_step(), "s1_stock_ready")

    def test_unmet_dependency_blocks(self):
        st = FlashState.load(self.path)
        self.assertEqual(st.unmet_deps("s4_initramfs_written"),
                         ["s0_assets", "s1_stock_ready", "s2_ssh_unlocked", "s3_backup"])
        for sid in STEP_IDS[:4]:
            st.mark_active(sid)
            st.mark_done(sid)
        self.assertEqual(st.unmet_deps("s4_initramfs_written"), [])
        self.assertEqual(st.unmet_deps("s5_initramfs_booted"), ["s4_initramfs_written"])

    def test_failed_then_retry_keeps_evidence(self):
        st = FlashState.load(self.path)
        st.mark_active("s0_assets")
        st.mark_failed("s0_assets", {"code": "FLASH-002", "detail": "sha mismatch"})
        self.assertEqual(st.status("s0_assets"), "failed")
        self.assertEqual(st.data["steps"]["s0_assets"]["attempts"], 1)
        st.mark_active("s0_assets")
        st.mark_done("s0_assets", {"count": 3})
        self.assertEqual(st.data["steps"]["s0_assets"]["attempts"], 1 + 0 + 0 + 1)
        self.assertEqual(st.data["steps"]["s0_assets"]["last_error"], None)

    def test_reset_with_downstream(self):
        st = FlashState.load(self.path)
        for sid in STEP_IDS[:5]:
            st.mark_active(sid)
            st.mark_done(sid)
        st.reset_step("s1_stock_ready", "test")
        st.mark_deps_pending_if_skipped("s1_stock_ready")
        self.assertEqual(st.status("s1_stock_ready"), "pending")
        self.assertEqual(st.status("s4_initramfs_written"), "pending")
        self.assertEqual(st.current_step(), "s1_stock_ready")

    def test_lock_exclusive(self):
        lock_path = os.path.join(self.tmp.name, ".lock")
        with StateLock(lock_path):
            with self.assertRaises(KitError) as cm:
                with StateLock(lock_path):
                    pass
            self.assertEqual(cm.exception.code, "LOCK-001")
        # 释放后可再次获取
        with StateLock(lock_path):
            pass
        self.assertFalse(os.path.exists(lock_path))


if __name__ == "__main__":
    unittest.main()
