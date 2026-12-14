"""Negative controls for frozen comparison, without rerouting any board."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import electrical


class ElectricalReplay(unittest.TestCase):
    def test_partial_run_is_an_error(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                electrical.verify(Path(tmp), Path(tmp), Path(__file__).parent/'results')

    def test_matching_but_wrong_results_are_an_error(self):
        archive = Path(__file__).parent/'results'
        first = electrical.CASES[0]
        import json
        report = json.loads((archive/first/'report.json').read_text())
        hashes = [report['control']['source'], report['trials'][-1]['sha256']]
        with patch.object(electrical, 'digest', side_effect=hashes), \
                patch.object(electrical, 'audit', return_value={'lvs_opens': ['unexpected']}):
            with self.assertRaisesRegex(ValueError, 'electrical regression'):
                electrical.verify(archive, archive, archive)


if __name__ == '__main__':
    unittest.main()
