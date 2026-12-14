import tempfile
import unittest
import zipfile
from pathlib import Path
from atlas_analyze import analyze, LIMIT

class AnalyzeTests(unittest.TestCase):
    def test_project_formats_and_topics(self):
        with tempfile.TemporaryDirectory() as d:
            for filename, expected in [('控制器.PcbDoc', '电路设计'), ('外壳.step', '机械设计'),
                                       ('main.hex', '嵌入式'), ('BOM_2026.xlsx', '物料清单')]:
                p = Path(d) / filename
                p.touch()
                self.assertIn(expected, analyze(p)['tags'])
            p = Path(d) / "记录.md"
            p.write_text("供应商交付 STM32F103 入库 测试报告", encoding="utf8")
            self.assertTrue({'采购', '嵌入式', '仓储', '报告', '测试验证'} <= set(analyze(p)['tags']))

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
