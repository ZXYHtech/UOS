import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import atlas_actions as actions


class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def item(self, relative, content=b'first'):
        p = self.root / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        return dict(id=1, path=str(p), kind='document', size=len(content),
                    mtime=p.stat().st_mtime, sha256=hashlib.sha256(content).hexdigest())

    def test_exports(self):
        items = [self.item('a/文档.txt'), self.item('b/文档.txt', b'other')]
        for action in ('organize', 'backup', 'zip', 'backup'):
            with self.subTest(action=action):
                paths = [Path(p) for p in actions.execute(action, items, str(self.root))['paths']]
                if action == 'zip':
                    with ZipFile(paths[0]) as archive:
                        content = [archive.read(n) for n in archive.namelist()]
                else:
                    content = [p.read_bytes() for p in paths]
                self.assertEqual(content, [b'first', b'other'])
                if action == 'organize':
                    self.assertEqual(paths[0].parent.parent.name, 'document')
                    self.assertRegex(paths[0].parent.name, r'^\d{4}-\d\d$')
        self.assertEqual(len(list(self.root.glob('*/.atlas-output'))), 4)
        self.assertEqual([Path(i['path']).read_bytes() for i in items], [b'first', b'other'])

    def test_dedupe_restore_conflict(self):
        items = [self.item('a'), self.item('b'), self.item('c', b'other')]
        for invalid in (items, items[:1], items[:1] * 2):
            with self.assertRaises(ValueError):
                actions.execute('dedupe', invalid)
        actions.execute('dedupe', items[:2])
        self.assertEqual((self.root / 'a').read_bytes(), b'first')
        self.assertFalse((self.root / 'b').exists())
        self.assertEqual((self.root / 'c').read_bytes(), b'other')
        entry, = actions.trashed([str(self.root)] * 2)
        self.assertEqual(entry['path'], items[1]['path'])
        self.item('b', b'new')
        with self.assertRaises(FileExistsError):
            actions.restore(entry['receipt'])
        self.assertEqual((self.root / 'b').read_bytes(), b'new')
        (self.root / 'b').rename(self.root / 'new')
        self.assertEqual(actions.restore(entry['receipt']), items[1]['path'])
        self.assertEqual((self.root / 'b').read_bytes(), b'first')
        self.assertEqual(actions.trashed([str(self.root)]), [])

    def test_changed_file_same_size_and_timestamp(self):
        item = self.item('a')
        path = self.root / 'a'
        stamp = path.stat().st_mtime_ns
        path.write_bytes(b'other')
        os.utime(path, ns=(stamp, stamp))
        with self.assertRaises(ValueError):
            actions.execute('trash', [item])
        self.assertEqual(path.read_bytes(), b'other')

    @unittest.skipUnless(os.name == 'posix' and os.geteuid() != 0,
                         'Requires unprivileged POSIX account')
    def test_read_only_export_parent(self):
        item = self.item('a')
        dest = self.root / 'output'
        dest.mkdir(mode=0o500)
        try:
            with self.assertRaises(PermissionError):
                actions.execute('zip', [item], str(dest))
            self.assertFalse(list(dest.iterdir()))
            self.assertEqual(Path(item['path']).read_bytes(), b'first')
        finally:
            dest.chmod(0o700)

    def test_restore_rejects_modified_payload_and_receipt(self):
        moved, = actions.execute('trash', [self.item('a')])['paths']
        entry, = actions.trashed([str(self.root)])
        Path(moved).write_bytes(b'other')
        with self.assertRaises(ValueError):
            actions.restore(entry['receipt'])
        Path(entry['receipt']).write_text('{}')
        with self.assertRaises(ValueError):
            actions.restore(entry['receipt'])
        self.assertEqual(Path(moved).read_bytes(), b'other')
        self.assertFalse((self.root / 'a').exists())

    def test_rollback_when_keeper_changes(self):
        items = [self.item('a'), self.item('b')]
        move = actions._move

        def changed(item):
            result = move(item)
            (self.root / 'a').write_bytes(b'new')
            return result

        with patch.object(actions, '_move', side_effect=changed), self.assertRaises(ValueError):
            actions.execute('dedupe', items)
        self.assertEqual((self.root / 'b').read_bytes(), b'first')
        self.assertEqual(actions.trashed([str(self.root)]), [])

    def test_move_race_preserves_changed_source(self):
        items = [self.item('first'), self.item('second')]
        rename = actions._rename

        def changed(src, old, dst, new):
            if old == 'second':
                (src.path / old).write_bytes(b'changed')
            rename(src, old, dst, new)

        with patch.object(actions, '_rename', side_effect=changed), self.assertRaises(ValueError):
            actions.execute('trash', items)
        self.assertEqual((self.root / 'first').read_bytes(), b'first')
        self.assertEqual((self.root / 'second').read_bytes(), b'changed')
        self.assertEqual(actions.trashed([str(self.root)]), [])

    def test_receipt_cannot_be_transplanted(self):
        actions.execute('trash', [self.item('subdir/doc')])
        entry, = actions.trashed([str(self.root / 'subdir')])
        original = Path(entry['receipt'])
        (self.root / 'subdir/.atlas-trash').rename(self.root / '.atlas-trash')
        receipt = self.root / original.relative_to(self.root / 'subdir')
        with self.assertRaises(ValueError):
            actions.restore(str(receipt))
        self.assertFalse((self.root / 'subdir/doc').exists())
        self.assertTrue(receipt.is_file())
        self.assertEqual(actions.trashed([str(self.root)]), [])

    def test_symlink_source_destination_and_trash(self):
        item = self.item('folder/file')
        link = self.root / 'link'
        try:
            link.symlink_to(self.root / 'folder', target_is_directory=True)
        except OSError:
            self.skipTest('Symbolic links unavailable')
        with self.assertRaises((ValueError, OSError)):
            actions.execute('trash', [dict(item, path=str(link / 'file'))])
        with self.assertRaises((ValueError, OSError)):
            actions.execute('backup', [item], str(link))
        (self.root / '.atlas-trash').symlink_to(link, target_is_directory=True)
        with self.assertRaises((ValueError, OSError)):
            actions.execute('trash', [self.item('a')])
        (self.root / 'alias').symlink_to(self.root / 'folder/file')
        with self.assertRaises((ValueError, OSError)):
            actions.execute('trash', [dict(item, path=str(self.root / 'alias'))])
        self.assertEqual([p.name for p in link.iterdir()], ['file'])


if __name__ == '__main__':
    unittest.main()
