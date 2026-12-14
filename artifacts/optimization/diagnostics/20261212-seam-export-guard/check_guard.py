"""Run against the no-edit control export."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from control import commands, hashes

folder = Path(sys.argv.pop(1))
data = (folder/'native-F_Cu.gtl').read_bytes()


class GuardTests(unittest.TestCase):
    def test_timestamp(self):
        import re
        changed = re.sub(rb'\d{4}-\d\d-\d\d', b'2000-01-01', data)
        self.assertNotEqual(data, changed)
        self.assertEqual(commands(data), commands(changed))

    def test_vertex(self):
        import re
        changed = re.sub(rb'(?m)^X(-?\d+)Y', lambda m: f'X{int(m[1])+1}Y'.encode(), data, count=1)
        self.assertNotEqual(commands(data), commands(changed))

    def test_tool_version(self):
        self.assertNotEqual(commands(data), commands(data.replace(b'(PCBNEW ', b'(PCBNEW v')))

    def test_bad_headers(self):
        for bad in (data + data, data.replace(b'%MOMM', b'%MOIN'), data[:-6],
                    data.replace(b'%TF.CreationDate,', b'%TF.CreationDate,bad')):
            with self.assertRaises(ValueError):
                commands(bad)

    def test_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'copy'
            shutil.copytree(folder, p)
            self.assertEqual(len(hashes(p)), 4)
            (p/'extra.gbr').touch()
            with self.assertRaises(ValueError):
                hashes(p)
            (p/'extra.gbr').unlink()
            (p/'native-In2_Cu.g2').unlink()
            with self.assertRaises(ValueError):
                hashes(p)


if __name__ == '__main__':
    unittest.main()
