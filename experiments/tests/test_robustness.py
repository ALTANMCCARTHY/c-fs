from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from pipeline import adversarial
from pipeline.adversarial import CONFLICT, concurrent_compatible, fork_case
from pipeline.robustness import (CLONE_VFORK_WRITER, STABLE_C, STABLE_SO,
                                 clone_vfork_case, compile_so, retry_case, use_gate)


class RobustnessRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        source = STABLE_C.read_text()
        no_occ = source.replace('} else if (!files_equal(entry.target, entry.base)) {', '} else if (0) {')
        needle = 'if (shadows[g].active && shadows[g].shared_refs)\n            __sync_add_and_fetch(shadows[g].shared_refs, 1);'
        no_shared = source.replace(needle, 'if (0)\n            __sync_add_and_fetch(shadows[g].shared_refs, 1);', 1)
        assert no_occ != source and no_shared != source
        cls.no_occ = Path(compile_so(no_occ, cls.root / 'no_occ.c', cls.root / 'no_occ.so', 'O2', cls.root / 'no_occ.log')['binary'])
        cls.no_shared = Path(compile_so(no_shared, cls.root / 'no_shared.c', cls.root / 'no_shared.so', 'O2', cls.root / 'no_shared.log')['binary'])
        payload_c = cls.root / 'clone_vfork_writer.c'
        cls.payload = cls.root / 'clone_vfork_writer'
        payload_c.write_text(CLONE_VFORK_WRITER)
        subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-o', str(cls.payload), str(payload_c)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        use_gate(STABLE_SO)
        cls._tmp.cleanup()

    def tearDown(self):
        use_gate(STABLE_SO)

    def test_explicit_retry_recomputes_from_latest(self):
        row = retry_case(self.root / 'retry', (0, 1))
        self.assertEqual(row['stale_indices'], [1], row)
        self.assertTrue(row['retry_applied'], row)
        self.assertEqual(row['retry_writer_rc'], 0, row)
        self.assertIsNone(row['retry_close_error'], row)
        self.assertTrue(row['stale_edit_absent_before_retry'], row)
        self.assertTrue(row['stale_edit_present_after_retry'], row)
        self.assertTrue(row['successful_retry_committed_new_edit'], row)

    def test_no_occ_reproduces_silent_lost_update(self):
        use_gate(self.no_occ)
        row = concurrent_compatible(self.root / 'ablate_occ')
        self.assertTrue(row['silent_lost_update'], row)

    def test_no_shared_refs_reproduces_early_commit(self):
        use_gate(self.no_shared)
        row = fork_case(self.root / 'ablate_shared', 'fork-conflict', CONFLICT)
        self.assertTrue(row['target_changed'], row)

    def test_raw_sys_clone_is_a_documented_boundary(self):
        row = clone_vfork_case(self.payload, self.root / 'clone', 'clone', CONFLICT)
        self.assertTrue(row['target_changed'], row)

    def test_vfork_payload_is_contained_without_overgeneralizing(self):
        row = clone_vfork_case(self.payload, self.root / 'vfork', 'vfork', CONFLICT)
        self.assertTrue(row['target_is_base'], row)


if __name__ == '__main__':
    unittest.main()
