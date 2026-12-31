import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from storage import positions


class PositionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'data' / 'positions.json'

    def test_a_position_part_way_is_kept_until_the_end_is_reached(self):
        self.assertIsNone(positions.get(self.path, 'a'))
        positions.save(self.path, 'a', 30, 1000)
        self.assertFalse(self.path.exists(), 'hardly started: nothing to write')
        positions.save(self.path, 'a', 300.04, 1000)
        self.assertEqual(positions.get(self.path, 'a'), 300.0)
        positions.save(self.path, 'a', 950, 1000)
        self.assertIsNone(positions.get(self.path, 'a'))

    def test_the_oldest_are_forgotten_and_a_bad_file_is_ignored(self):
        with patch.object(positions, 'MAX_ENTRIES', 2):
            for key in ('a', 'b', 'a', 'c'):
                positions.save(self.path, key, 100, 1000)
        self.assertEqual([positions.get(self.path, k) for k in 'abc'], [100, None, 100])
        for text in ('not json', '[1]'):
            self.path.write_text(text, encoding='utf-8')
            self.assertIsNone(positions.get(self.path, 'a'))


if __name__ == '__main__':
    unittest.main()
