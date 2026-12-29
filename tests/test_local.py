import unittest

from backend.local import preview


class PreviewTest(unittest.TestCase):
    def test_csv(self):
        result = preview(b'label,x\n"a,b",1\n', 'csv')
        self.assertEqual(result['first_rows'], [['a,b', '1']])

    def test_tsv(self):
        result = preview(b'x\ty\n' + b'1\t2\n' * 8, 'tsv')
        self.assertEqual(result['rows'], 8)
        self.assertEqual(len(result['first_rows']), 5)

    def test_text(self):
        self.assertEqual(preview(b'# Hello', 'md')['excerpt'], '# Hello')

    def test_invalid_inputs(self):
        for data in (b'', b'a,b\n1', b'\x00', b'\xff'):
            with self.assertRaises(ValueError):
                preview(data, 'csv')
