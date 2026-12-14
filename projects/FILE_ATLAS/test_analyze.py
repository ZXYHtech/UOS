import tempfile
import unittest
import zipfile
from pathlib import Path
from atlas_analyze import analyze, LIMIT

class AnalyzeTests(unittest.TestCase):
    def test_text_and_bound(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'hello.py'
            p.write_text('print("你好")\n' + 'x' * (LIMIT + 10))
            result = analyze(p)
            self.assertEqual(result['kind'], 'code')
            self.assertIn('你好', result['text'])
            self.assertLessEqual(len(result['text']), LIMIT)
            self.assertEqual(result['ai'], '')

    def test_office_and_filename_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'Midjourney.docx'
            with zipfile.ZipFile(p, 'w') as z:
                z.writestr('word/document.xml', '<w:document xmlns:w="urn:w"><w:t>离线内容</w:t></w:document>')
            result = analyze(p)
            self.assertIn('离线内容', result['text'])
            self.assertIn('仅供参考', result['ai'])

    def test_bad_office(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'broken.docx'
            p.write_text('bad')
            self.assertEqual(analyze(p)['text'], '')

    def test_topics_and_filename(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'ChatGPT_Image_1.txt'
            p.write_text('会议预算 and database')
            result = analyze(p)
            self.assertIn('会议', result['tags'])
            self.assertIn('财务', result['tags'])
            self.assertIn('数据库', result['tags'])
            self.assertIn('ChatGPT_Image', result['ai'])

if __name__ == '__main__':
    unittest.main()
