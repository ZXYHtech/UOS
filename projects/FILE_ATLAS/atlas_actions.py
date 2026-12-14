"""Local, file-only actions. Receipts and exports are self-contained on disk."""
import ctypes
import hashlib
import json
import math
import os
import re
import stat
import sys
import time
import unicodedata
import uuid
import zipfile
from contextlib import contextmanager, ExitStack
from pathlib import Path

TRASH = '.atlas-trash'
RECORD = 'receipt.json'
PAYLOAD = 'file'
MARKER = '.atlas-output'
HASH = re.compile('[a-f0-9]{64}')
DEVICES = re.compile(r'CON|AUX|NUL|PRN|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]', re.I)
ANCHORED = os.name == 'posix'


def _absolute(value):
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts or path.as_posix().startswith('//'):
        raise ValueError('请输入绝对路径')
    # macOS exposes the system temporary directories through these aliases.
    if sys.platform == 'darwin' and path.parts[1:2] in (('tmp',), ('var',)):
        path = Path('/private', *path.parts[1:])
    return path


def _name(value):
    if (not isinstance(value, str) or not value or value.rstrip(' .') != value
            or re.search(r'[\x00-\x1f<>:"/\\|?*]', value)
            or value.casefold().startswith('.atlas-')
            or DEVICES.fullmatch(value.split('.')[0].rstrip())):
        raise ValueError('文件名不可安全使用 ' + repr(value))
    return value


def _outside(path):
    if any(p.casefold().startswith('.atlas-') for p in path.parts):
        raise ValueError('不能操作内部目录 ' + str(path))


def _regular(info):
    return stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 1024


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class Folder:
    """Anchor operations to a directory descriptor where supported."""
    def __init__(self, path, fd):
        self.path = path
        self.fd = fd

    def at(self, name):
        return name if ANCHORED else self.path / name

    def info(self, name):
        return os.stat(self.at(name), dir_fd=self.fd, follow_symlinks=False)

    def mkdir(self, name, exist_ok=False):
        try:
            os.mkdir(self.at(name), mode=0o700, dir_fd=self.fd)
        except FileExistsError:
            if not exist_ok:
                raise

    @contextmanager
    def file(self, name, mode='rb'):
        def opener(p, flags):
            flags |= getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
            return os.open(p, flags, 0o600, dir_fd=self.fd)
        before = self.info(name) if mode == 'rb' else None
        if before is not None and not _regular(before):
            raise ValueError('只接受普通文件 ' + str(self.path / name))
        with open(self.at(name), mode, opener=opener) as f:
            opened = os.fstat(f.fileno())
            if not _regular(opened) or before is not None and _stamp(opened) != _stamp(before):
                raise ValueError('文件已改变 ' + name)
            yield f
            current = self.info(name)
            if not _regular(current) or not os.path.samestat(opened, current):
                raise ValueError('文件路径已改变 ' + name)


@contextmanager
def _folder(path):
    fd = None
    current = Path(path.anchor)
    try:
        for part in path.parts:
            if ANCHORED:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=fd)
                if fd is not None:
                    os.close(fd)
                fd = child
            else:
                current /= part
                info = current.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024:
                    raise ValueError('目录无效或含有链接 ' + str(current))
        yield Folder(path, fd)
    finally:
        if fd is not None:
            os.close(fd)


def _hash(stream, sink=None):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(block)
        if sink is not None:
            sink.write(block)
    return digest.hexdigest()


def _verify(directory, name, item, sink=None, stamp=None):
    with directory.file(name) as src:
        info = os.fstat(src.fileno())
        before = _stamp(info)
        if (info.st_size != item['size'] or abs(info.st_mtime - item['mtime']) > 1e-6
                or stamp is not None and before != stamp
                or _hash(src, sink) != item['sha256']
                or before != _stamp(os.fstat(src.fileno()))
                or before != _stamp(directory.info(name))):
            raise ValueError('文件已变化，请重新扫描 ' + str(directory.path / name))
        return before


def _source(item, sink=None):
    path = _absolute(item['path'])
    with _folder(path.parent) as directory:
        return _verify(directory, path.name, item, sink, item.get('_stamp'))


def _check(item):
    if (not isinstance(item, dict) or not isinstance(item.get('path'), str)
            or not isinstance(item.get('sha256'), str)
            or not HASH.fullmatch(item['sha256']) or type(item.get('size')) is not int
            or item['size'] < 0 or not isinstance(item.get('mtime'), (float, int))
            or not math.isfinite(item['mtime']) or item.get('kind') == 'folder'):
        raise ValueError('缺少文件校验信息，请重新扫描')
    path = _absolute(item['path'])
    _outside(path)
    _name(path.name)
    return path


def _plan(action, items):
    used = set()
    for item in items:
        source = Path(item['path'])
        folder = Path()
        if action == 'organize':
            month = time.strftime('%Y-%m', time.localtime(item['mtime']))
            folder = Path(_name(item.get('kind')), month)
        name = source.name
        i = 1
        while True:
            relative = folder / name
            key = unicodedata.normalize('NFC', str(relative)).casefold()
            if key not in used:
                used.add(key)
                break
            i += 1
            name = f'{source.stem} ({i}){source.suffix}'
        yield relative, item


def _sync(stream):
    stream.flush()
    os.fsync(stream.fileno())


def _copies(output, plan):
    paths = []
    for relative, item in plan:
        with ExitStack() as stack:
            directory = output
            for part in relative.parent.parts:
                directory.mkdir(part, exist_ok=True)
                directory = stack.enter_context(_folder(directory.path / part))
            with directory.file(relative.name, 'x+b') as dest:
                stamp = _source(item, dest)
                _sync(dest)
                dest.seek(0)
                if _hash(dest) != item['sha256']:
                    raise ValueError('副本校验失败 ' + str(relative))
                if os.utime in os.supports_fd:
                    os.utime(dest.fileno(), ns=(stamp[3], stamp[3]))
            paths.append(str(directory.path / relative.name))
    return paths


def _archive(output, plan):
    with output.file('files.zip', 'x+b') as dest:
        with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as archive:
            for relative, item in plan:
                with archive.open(relative.name, 'w', force_zip64=True) as member:
                    _source(item, member)
        _sync(dest)
        with zipfile.ZipFile(dest) as archive:
            for relative, item in plan:
                with archive.open(relative.name) as member:
                    if _hash(member) != item['sha256']:
                        raise ValueError('压缩校验失败 ' + relative.name)
    return [str(output.path / 'files.zip')]


def _export(action, items, destination):
    base = _absolute(destination)
    _outside(base)
    plan = list(_plan(action, items))
    subdir = 'Atlas-' + action + '-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
    with _folder(base) as directory:
        directory.mkdir(subdir)
    path = base / subdir
    try:
        with _folder(path) as output, output.file(MARKER, 'xb') as log:
            manifest = [dict(source=i['path'], output=str(p), sha256=i['sha256'],
                             mtime=i['mtime']) for p, i in plan]
            log.write(json.dumps(manifest, ensure_ascii=False).encode('utf8') + b'\n')
            paths = _archive(output, plan) if action == 'zip' else _copies(output, plan)
            log.write(b'"verified"\n')
            _sync(log)
    except Exception as exc:
        raise ValueError(f'输出未完成，原件保留。请检查 {path}（{exc}）') from exc
    return dict(message=f'已输出并校验 {len(items)} 个文件至 {path}', paths=paths)


def _private(directory):
    if ANCHORED:
        info = os.fstat(directory.fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('回收站目录权限不安全 ' + str(directory.path))


def _rename(src, old, dst, new):
    """Atomic no-clobber move. Plain POSIX rename would silently overwrite."""
    if os.name == 'nt':
        os.rename(src.at(old), dst.at(new))
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        rename = getattr(libc, 'renameatx_np', None)
        flag = 4  # RENAME_EXCL
    else:
        rename = getattr(libc, 'renameat2', None)
        flag = 1  # RENAME_NOREPLACE
    if rename is None:
        raise ValueError('当前系统不支持安全移动文件')
    if rename(src.fd, os.fsencode(old), dst.fd, os.fsencode(new), flag) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(dst.path / new))


def _relocate(src, old, dst, new, item):
    before = _verify(src, old, item, stamp=item.get('_stamp'))
    _rename(src, old, dst, new)
    try:
        _verify(dst, new, item, stamp=before)
    except (ValueError, OSError):
        # If the name changed immediately before the rename, return what we
        # just moved. Never overwrite a newly occupied source location.
        try:
            _rename(dst, new, src, old)
        except (ValueError, OSError) as exc:
            raise ValueError(f'移动时文件发生变化，请手动检查 {dst.path / new}') from exc
        raise


def _move(item):
    path = _absolute(item['path'])
    info = {key: item[key] for key in ('path', 'sha256', 'size', 'mtime')}
    info.update(time=time.time(), nonce=uuid.uuid4().hex)
    record = json.dumps(info).encode('ascii')
    token = hashlib.sha256(record).hexdigest()
    with _folder(path.parent) as parent:
        parent.mkdir(TRASH, exist_ok=True)
        with _folder(parent.path / TRASH) as trash:
            _private(trash)
            trash.mkdir(token)
            with _folder(trash.path / token) as box:
                with box.file(RECORD, 'xb') as f:
                    f.write(record)
                    _sync(f)
                _relocate(parent, path.name, box, PAYLOAD, item)
                return box.path / RECORD


def _read_record(box):
    _private(box)
    with box.file(RECORD) as f:
        raw = f.read(1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != box.path.name:
        raise ValueError('恢复记录校验失败')
    item = json.loads(raw)
    if (_check(item).parent != box.path.parent.parent
            or not math.isfinite(item['time']) or not _regular(box.info(PAYLOAD))):
        raise ValueError('恢复记录与文件不匹配')
    return item


def trashed(parents: list[str]) -> list[dict]:
    """List valid receipts in immediate parents. Payloads are hashed on restore."""
    entries = {}
    for value in parents:
        try:
            path = _absolute(value)
            with _folder(path / TRASH) as trash:
                _private(trash)
                for token in os.listdir(trash.fd if ANCHORED else trash.path):
                    if not HASH.fullmatch(token):
                        continue
                    try:
                        with _folder(trash.path / token) as box:
                            item = _read_record(box)
                            receipt = str(box.path / RECORD)
                            entries[receipt] = dict(path=item['path'], receipt=receipt, time=item['time'])
                    except (ValueError, OSError, KeyError, TypeError, OverflowError):
                        continue
        except (OSError, ValueError):
            continue
    return sorted(entries.values(), key=lambda row: row['time'], reverse=True)


def restore(receipt: str) -> str:
    path = _absolute(receipt)
    if (path.name != RECORD or path.parent.parent.name != TRASH
            or not HASH.fullmatch(path.parent.name)):
        raise ValueError('非法恢复路径')
    with _folder(path.parent.parent) as trash, _folder(path.parent) as box:
        _private(trash)
        item = _read_record(box)
        original = _absolute(item['path'])
        with _folder(original.parent) as parent:
            _relocate(box, PAYLOAD, parent, original.name, item)
        os.unlink(box.at(RECORD), dir_fd=box.fd)
        os.rmdir(trash.at(box.path.name), dir_fd=trash.fd)
        return item['path']


def execute(action: str, items: list[dict], destination: str = '') -> dict:
    if action not in ('organize', 'backup', 'zip', 'trash', 'dedupe') or not items:
        raise ValueError('请指定操作并选择文件')
    items = [dict(item) for item in items]
    seen = set()
    for item in items:
        _check(item)
        item['_stamp'] = _source(item)
        identity = item['_stamp'][:2]
        if identity in seen:
            raise ValueError('选中了同一文件或它的硬链接')
        seen.add(identity)
    if action in ('organize', 'backup', 'zip'):
        return _export(action, items, destination)
    keeper = None
    if action == 'dedupe':
        if len(items) < 2 or len({item['sha256'] for item in items}) != 1:
            raise ValueError('去重需选择至少两份内容完全相同的文件')
        keeper = items.pop(0)
    receipts = []
    try:
        for item in items:
            receipts.append(_move(item))
        if keeper:
            _source(keeper)
    except Exception as exc:
        failures = []
        for receipt in reversed(receipts):
            try:
                restore(str(receipt))
            except Exception:
                failures.append(str(receipt))
        if failures:
            raise ValueError(f'{exc}。未能自动恢复，请查看 {", ".join(failures)}') from exc
        raise
    message = f'已移入回收站 {len(receipts)} 个文件'
    if keeper:
        message += '，保留 ' + keeper['path']
    return dict(message=message, paths=[str(p.parent / PAYLOAD) for p in receipts])
