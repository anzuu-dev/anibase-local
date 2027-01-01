import unittest
from anibase.library_candidates import group_candidates


class CandidateTests(unittest.TestCase):
    def test_mixed_directory_and_unresolved_files(self):
        files = ['[SubsPlease] Dandadan - 01 [1080p].mkv',
                 '[Fansub] Dandadan - 02v2.mkv', 'One Piece - 1123.mkv',
                 '01.mkv', 'Show 2024 [1080p].mkv']
        groups, unresolved = group_candidates(files)
        self.assertEqual(len(groups['dandadan']), 2)
        self.assertEqual(groups['one piece'][0][1]['episode'], 1123)
        self.assertEqual(unresolved, ['01.mkv', 'Show 2024 [1080p].mkv'])
