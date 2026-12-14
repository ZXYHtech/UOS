"""Bounded, offline inspection of local files. No file contents are executed."""
from pathlib import Path
import re
import select
from contextlib import contextmanager
import threading
import json
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

LIMIT = 100_000
EXTENSIONS = {
    'image': '.png .jpg .jpeg .gif .bmp .webp .tif .tiff .heic',
    'code': '.py .js .ts .tsx .jsx .java .c .h .cpp .hpp .rs .go .swift .sh .css .html .json .yaml .yml .xml .sql .vue .rb .php .toml',
    'document': '.txt .md .rtf .pdf .doc .docx .pptx .xlsx .odt .csv',
    'archive': '.zip .tar .gz .bz2 .xz .7z .rar',
    'audio': '.mp3 .wav .flac .aac .m4a .ogg',
    'video': '.mp4 .mov .mkv .avi .webm',
}
NAMES = {'image': '图片', 'code': '代码', 'document': '文档', 'archive': '压缩包', 'audio': '音频', 'video': '视频', 'other': '其他'}
AI_PATTERNS = [
    (r'(?i)(?<![a-z0-9])(?:midjourney|stable[ _-]diffusion|dall[ _-]?e|comfyui|automatic1111|chatgpt[ _-]image)(?![a-z0-9])', '发现生成工具名称'),
    (r'(?i)(?<![a-z0-9])(?:ai[ _-]?generated|generated[ _-]?by[ _-]?ai)(?![a-z0-9])', '发现 AI 生成标记'),
]
TOPICS = {'人工智能': r'(?i)\b(?:machine learning|neural network|artificial intelligence)\b|人工智能|机器学习', '财务': r'(?i)\b(?:invoice|revenue|budget)\b|财务|发票|预算', '会议': r'(?i)\b(?:meeting|minutes)\b|会议|纪要', '数据库': r'(?i)\b(?:database|select\s+.+\s+from|sqlite)\b|数据库', '网页': r'(?i)\b(?:html|css|javascript|react)\b|网页', '网络': r'(?i)\b(?:http|https|api|request)\b|网络'}
VISUAL = {'cat': '猫', 'dog': '狗', 'bird': '鸟', 'person': '人物', 'people': '人物', 'flower': '花', 'tree': '树', 'car': '汽车', 'food': '食物', 'building': '建筑', 'mountain': '山', 'animal': '动物', 'water': '水', 'sky': '天空', 'document': '文档', 'screenshot': '截图'}

TOPICS.update({
    '电路设计': r'电路图|原理图|电路板|焊盘|布线|(?i:\b(?:schematic|pcb|altium|kicad|gerber)\b)',
    '嵌入式': r'单片机|固件|烧录|串口|寄存器|(?i:\b(?:stm32\w*|esp32\w*|firmware|freertos|uart|gpio)\b)',
    '机械设计': r'结构件|三维模型|机械图|装配图|零件图|(?i:\b(?:solidworks|autocad|cad)\b)',
    '物料清单': r'物料清单|用料表|(?i:(?<![a-z])bom(?![a-z]))',
    '测试验证': r'单元测试|测试报告|验收|测试用例|(?i:\b(?:pytest|unittest|assert|testcase)\b)',
    '项目管理': r'项目计划|进度|里程碑|任务清单|项目管理|需求分析|需求文档|排期|迭代计划',
    '采购': r'采购|供应商|询价|订货|报价单|(?i:\b(?:procurement|supplier)\b)',
    '仓储': r'出入库|入库|出库|库存|仓储|盘点|收货|(?i:\b(?:inventory|warehouse)\b)',
    '销售': r'销售|客户订单|销售额|电商|发货单|(?i:\b(?:sales|customer)\b)',
    '合同': r'合同|甲方|乙方|保密协议|(?i:\b(?:contract|nda)\b)',
    '说明文档': r'说明书|操作指南|使用说明|技术手册|产品说明|(?i:\b(?:readme|manual|datasheet)\b)',
    '报告': r'研究报告|调研|总结|报告|分析结果|(?i:\b(?:report|analysis)\b)',
    '设计素材': r'设计稿|海报|宣传图|效果图|渲染图|(?i:\b(?:figma|poster|logo|mockup)\b)',
})
FORMATS = {
    '电路设计': 'pcbdoc schdoc prjpcb kicad_pcb kicad_sch kicad_pro gbr drl',
    '嵌入式': 'hex elf ioc uvprojx ino',
    '机械设计': 'step stp stl dwg dxf sldprt sldasm f3d',
    '设计素材': 'psd ai fig sketch svg blend',
    '电子表格': 'csv tsv xls xlsx ods',
    '演示文稿': 'ppt pptx odp keynote key',
    '研究笔记': 'ipynb bib',
    '脚本': 'py sh bat cmd ps1 rb',
    '配置': 'ini toml yaml yml json cfg conf',
}
FORMATS_BY_SUFFIX = {s: tag for tag, values in FORMATS.items() for s in values.split()}
PATTERNS = {name: re.compile(pattern) for name, pattern in TOPICS.items()}


def content_tags(path, text):
    path = Path(path)
    source = path.stem.replace('_', ' ') + '\n' + text[:LIMIT]
    tags = [tag for tag, pattern in PATTERNS.items() if pattern.search(source)]
    ext = path.suffix.lower().lstrip('.')
    if ext in FORMATS_BY_SUFFIX:
        tags.append(FORMATS_BY_SUFFIX[ext])
    if re.fullmatch('[a-z0-9]{1,12}', ext):
        tags.append(ext.upper())
    return list(dict.fromkeys(tags))


def _run(args):
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=False)
        return result.stdout[:LIMIT].decode('utf-8', 'replace') if result.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''

def _office(path):
    parts = []
    total = 0
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist()[:2000]:
                name = info.filename
                if info.file_size > 2_000_000 or not (name in ('word/document.xml', 'xl/sharedStrings.xml', 'content.xml') or re.fullmatch(r'ppt/slides/slide\d+\.xml', name)):
                    continue
                total += info.file_size
                if total > 8_000_000:
                    break
                root = ET.fromstring(z.read(info))
                parts.extend(x.text for x in root.iter() if x.text and (x.tag.endswith('}t') or name == 'content.xml'))
                if sum(map(len, parts)) >= LIMIT:
                    break
    except (OSError, zipfile.BadZipFile, ET.ParseError, RuntimeError, ValueError):
        pass
    return ' '.join(parts)[:LIMIT]

BY_EXT = {ext: k for k, extensions in EXTENSIONS.items() for ext in extensions.split()}


def quick_tags(path):
    kind = BY_EXT.get(path.suffix.lower(), 'other')
    return {'kind': kind, 'tags': [NAMES[kind], *content_tags(path, '')]}


def analyze(path: Path, *, image_cache=None, digest=None) -> dict:
    path = Path(path)
    suffix = path.suffix.lower()
    kind = BY_EXT.get(suffix, 'other')
    tags = [NAMES[kind]]
    text = ''
    evidence = ''
    summary = NAMES[kind] + '：' + path.name
    try:
        if kind == 'code' or suffix in ('.txt', '.md', '.csv', '.rtf'):
            with path.open('rb') as f:
                text = f.read(LIMIT).decode('utf-8', 'replace')
            if kind == 'code':
                tags.append(suffix.lstrip('.').upper())
        elif suffix in ('.docx', '.pptx', '.xlsx', '.odt'):
            text = _office(path)
        elif suffix == '.pdf' and shutil.which('pdftotext'):
            text = _run(['pdftotext', '-f', '1', '-l', '20', str(path), '-'])
        elif kind == 'image':
            try:
                from PIL import Image
                with Image.open(path) as im:
                    summary += '，%s×%s' % im.size
                    metadata = ' '.join(str(v)[:3000] for v in im.info.values() if isinstance(v, (str, bytes)))[:20000]
                    for pattern, label in AI_PATTERNS:
                        m = re.search(pattern, metadata)
                        if m:
                            evidence = label + '：' + m.group(0)
                            break
            except (ImportError, OSError, ValueError):
                pass
            # Cache content only. Name-based evidence and topics remain per file.
            if image_cache is not None and digest and digest in image_cache:
                text, visual = image_cache[digest]
            else:
                text, visual = _recognize(path)
                if image_cache is not None and digest and (text or visual):
                    if len(image_cache) >= 8192:
                        image_cache.pop(next(iter(image_cache)))
                    image_cache[digest] = (text, visual)
            tags.extend(visual)
    except (OSError, ValueError):
        pass
    if not evidence:
        for pattern, label in AI_PATTERNS:
            match = re.search(pattern, path.name)
            if match:
                evidence = '文件名' + label + '：' + match.group(0) + '（仅供参考）'
                break
    tags = list(dict.fromkeys(tags + content_tags(path, text)))
    if text.strip() and kind in ('code', 'document'):
        snippet = ' '.join(text.split())[:100]
        summary += '；' + snippet
    return {'kind': kind, 'tags': tags, 'ai': evidence, 'summary': summary, 'text': text[:LIMIT]}


_session = threading.local()


@contextmanager
def image_session():
    binary = Path(__file__).with_name('AtlasVision')
    _session.enabled = sys.platform == 'darwin' and binary.is_file()
    try:
        yield
    finally:
        _session.enabled = False
        _close_vision()


def _close_vision():
    proc = getattr(_session, 'proc', None)
    if proc is not None:
        _session.proc = None
        proc.stdin.close()
        try:
            proc.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def _vision(command, path):
    if getattr(_session, 'enabled', False) and len(command) == 1:
        try:
            if getattr(_session, 'proc', None) is None:
                _session.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                 stderr=subprocess.DEVNULL)
            proc = _session.proc
            proc.stdin.write((json.dumps(str(path)) + '\n').encode())
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 15)[0]:
                _close_vision()
                return {}
            data = proc.stdout.readline()
            if data:
                return json.loads(data)
        except (OSError, ValueError):
            pass
        _close_vision()
        _session.enabled = False  # Older helpers only support one file per process.
    return json.loads(_run(command + [str(path)]))


def _recognize(path):
    text, tags = '', []
    helper = Path(__file__).with_name('Vision.swift')
    binary = helper.with_name('AtlasVision')
    if sys.platform == 'darwin' and ((binary.is_file() and binary.stat().st_mode & 0o111) or (helper.exists() and shutil.which('swift'))):
        command = [str(binary)] if binary.is_file() and binary.stat().st_mode & 0o111 else ['swift', str(helper)]
        try:
            vision = _vision(command, path)
            text = vision.get('text', '')[:LIMIT]
            for label in vision.get('labels', []):
                for word, chinese in VISUAL.items():
                    if re.search(r'(?i)\b' + word + r'\b', label) and chinese not in tags:
                        tags.append(chinese)
            if vision.get('labels'):
                text += '\n' + ' '.join(vision['labels'])
            if vision.get('text', '').strip():
                tags.append('含文字')
        except (ValueError, TypeError, AttributeError):
            pass
    elif shutil.which('tesseract'):
        langs = _run(['tesseract', '--list-langs']).splitlines()
        selected = [lang for lang in ('chi_sim', 'eng') if lang in langs]
        text = _run(['tesseract', str(path), 'stdout'] + (['-l', '+'.join(selected)] if selected else []))
        if text.strip():
            tags.append('含文字')
    return text, tags
