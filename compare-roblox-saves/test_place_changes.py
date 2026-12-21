"""Offline tests for the single-file utility. All saves are disposable fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import stat
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import place_changes as pc


def script(name='Round',code='return 1',props='',kind='Script',ref='10'):
    return (f'<Item class="{kind}" referent="{ref}"><Properties><string name="Name">{escape(name)}</string>'
            f'<ProtectedString name="Source"><![CDATA[{code}]]></ProtectedString>{props}</Properties></Item>')


def tree(body):
    return f'<roblox version="4">{body}</roblox>'


class Place(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.a=self.root/'a save.rbxlx'
        self.b=self.root/'b save.rbxlx'

    def saves(self,a,b):
        self.a.write_bytes(tree(a).encode())
        self.b.write_bytes(tree(b).encode())
        return pc.compare([self.a,self.b])

    def test_line_numbers_and_no_code(self):
        report=self.saves(script(code='x\ny\nz'),script(code='x\nsecret line\nz'))
        self.assertEqual(report['changes'][0]['ranges'],[{'left':[2,2],'right':[2,2]}])
        self.assertNotIn('secret line',json.dumps(report))

    def test_identity_ignores_reorder_xml_ids_and_newlines(self):
        a=script(code='x\r\ny')+script('Other')
        b=script('Other',ref='2')+script(code='x\ny',ref='1')
        self.assertEqual(self.saves(a,b)['changes'],[])

    def test_switch_only_and_runcontext(self):
        r=self.saves(script(),script(props='<bool name="Disabled">true</bool><token name="RunContext">2</token>'))
        self.assertEqual(r['changes'][0]['change'],'settings')
        self.assertEqual(r['changes'][0]['settings']['right'],{'class':'Script','enabled':False,'runContext':'2'})

    def test_class_change(self):
        r=self.saves(script(),script(kind='ModuleScript'))
        self.assertEqual(r['changes'][0]['change'],'settings')

    def test_duplicate_names_keep_multiplicity(self):
        a,b=script(),script(code='x')
        self.assertEqual(self.saves(a+b,b+a)['changes'],[])
        row=self.saves(a+b,b+b)['changes'][0]
        self.assertIn('duplicate',row['change'])
        self.assertNotIn('ranges',row)

    def test_virtual_path_collision_and_parent_after_child(self):
        nested='<Item class="Folder">'+script('B')+'<Properties><string name="Name">A</string></Properties></Item>'
        changes=self.saves(nested,script('A/B'))['changes']
        self.assertEqual({(r['path'],r['change']) for r in changes},{('A/B','removed'),('A%2FB','added')})

    def test_no_content_in_json_and_no_file_changes(self):
        self.saves(script('مرحبا & Hi','NO_OUTPUT'),script('مرحبا & Hi','do not execute'))
        before={p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.iterdir()}
        report=json.loads(subprocess.check_output([sys.executable,'-I','-B',pc.__file__,'--json'],cwd=self.root))
        self.assertEqual(report['changes'][0]['path'],'مرحبا & Hi')
        self.assertNotIn('NO_OUTPUT',str(report))
        self.assertEqual(before,{p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.iterdir()})

    def test_no_guess_on_three_or_duplicate_saves(self):
        self.saves(script(),script())
        os.utime(self.a,(100,100))
        self.assertEqual(pc.pair([self.root]),[self.a,self.b])
        (self.root/'third.rbxmx').write_text(tree(''))
        with self.assertRaises(ValueError):pc.pair([self.root])
        with self.assertRaises(ValueError):pc.pair([self.a,self.a])

    def test_binary_file(self):
        p=self.root/'binary.rbxl'
        p.write_bytes(b'not xml')
        with self.assertRaisesRegex(ValueError,'Binary'):pc.read_place(p)

    def test_missing_source_is_not_a_clean_diff(self):
        with self.assertRaisesRegex(ValueError,'Source'):
            self.saves(script(),'<Item class="ModuleScript"><Properties/></Item>')

    def test_xml_declaration_and_dtd(self):
        self.a.write_text('<!DOCTYPE roblox><roblox/>')
        with self.assertRaisesRegex(ValueError,'document type'):pc.read_place(self.a)

    def test_scene_changes_only(self):
        a='<Item class="Part"><Properties><float name="Transparency">0</float></Properties></Item>'
        self.assertEqual(self.saves(a,a.replace('>0<','>1<'))['changes'],[])



    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, '-I', '-B', pc.__file__, *args],
                                cwd=self.root, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr[:200])
        output = result.stdout + result.stderr
        for forbidden in (b'PRIVATE_MARKER', b'Traceback', str(self.root).encode()):
            self.assertNotIn(forbidden, output)
        self.assertFalse(result.stderr if ok else result.stdout)
        return output.decode()

    def test_no_names_and_explicit_order(self):
        self.saves(script(code='one\nPRIVATE_MARKER'), script(code='one\nthree'))
        self.b = self.b.rename(self.root / 'later 你好.RBXMX')
        for p in (self.a, self.b):
            os.utime(p, (100, 100))
        result = json.loads(self.cli('--json'))
        self.assertEqual(result['files'], [self.a.name, self.b.name])
        self.assertIn('modification time', result['order'])
        self.assertIn('Script lines 2 -> 2', self.cli())
        result = json.loads(self.cli('--json', '--', self.b.name, self.a.name))
        self.assertEqual(result['files'], [self.b.name, self.a.name])
        self.assertIn('Explicit', result['order'])
        os.utime(self.a, (200, 200))
        self.assertEqual(json.loads(self.cli('--json'))['files'][0], self.b.name)

    def test_discovery_stays_in_one_folder_and_refuses_ambiguity(self):
        self.cli(ok=False)
        self.saves(script(), script())
        nested = self.root / 'nested'
        nested.mkdir()
        (nested / 'hidden.rbxlx').write_bytes(b'PRIVATE_MARKER')
        self.assertEqual(json.loads(self.cli('--json'))['changes'], [])
        self.cli('nested/hidden.rbxlx', self.a.name, ok=False)
        self.cli('../PRIVATE_MARKER.rbxlx', self.a.name, ok=False)
        self.cli(self.a.name, self.a.name, ok=False)
        self.cli('--PRIVATE_MARKER', ok=False)
        self.cli('//example.invalid/PRIVATE_MARKER', ok=False)
        (self.root / 'third.rbxmx').write_bytes(self.a.read_bytes())
        self.cli(ok=False)
        self.cli('--', self.a.name, self.b.name)

    def test_binary_and_malformed_files_have_no_partial_report(self):
        self.saves(script(), script())
        other = self.root / 'extra.rbxm'
        other.write_bytes(b'PRIVATE_MARKER')
        self.assertIn('Binary', self.cli(ok=False))
        other.unlink()
        for data in (b'', b'<roblox!\x89\xff\r\n\x1a\n\x00PRIVATE_MARKER',
                     b'<roblox version="4">PRIVATE_MARKER</roblox>', b'<roblox version="3"/>',
                     b'<roblox version="4"><other/></roblox>', b'<roblox version="4"><Item>',
                     b'<other/>', b'<roblox version="4">\xff</roblox>',
                     b'<?xml version="1.0" encoding="PRIVATE_MARKER"?><roblox version="4"/>'):
            self.b.write_bytes(data)
            self.cli('--json', ok=False)

    def test_forbid_external_and_internal_entities(self):
        self.saves(script(), script())
        sentinel = self.root / 'PRIVATE_MARKER.txt'
        sentinel.write_bytes(b'PRIVATE_MARKER')
        for declaration in ('<!DOCTYPE roblox SYSTEM "' + sentinel.as_uri() + '">',
                            '<!DOCTYPE roblox [<!ENTITY x "PRIVATE_MARKER">]>',
                            '<!DOCTYPE roblox [<!ENTITY x SYSTEM "' + sentinel.as_uri() + '">]>'):
            self.b.write_bytes((declaration + tree('<External>&x;</External>')).encode())
            self.assertIn('document type', self.cli(ok=False))

    def test_size_depth_and_range_limits(self):
        self.saves(script(), script())
        with self.b.open('wb') as f:
            f.truncate(pc.MAX_BYTES + 1)
        self.assertIn('32 MiB', self.cli(ok=False))
        self.b.write_bytes(tree(script(code='a' * (2 * pc.MB + 1))).encode())
        self.assertIn('Oversized', self.cli(ok=False))
        self.b.write_bytes(tree('<Item class="Folder">' * 140 + '</Item>' * 140).encode())
        self.cli(ok=False)
        row, = self.saves(script(code='a\n' * 3000), script(code='b\n' * 3000))['changes']
        self.assertEqual(row['change'], 'source')
        self.assertIsNone(row['ranges'])
        self.assertIn('omitted', self.cli())

    def test_linked_folder_and_hardlink_refused(self):
        self.saves(script(), script())
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp).resolve()
            target = other / 'outside'
            target.mkdir()
            for p in (self.a, self.b):
                (target / p.name).write_bytes(p.read_bytes())
            alias = self.root / 'alias'
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(other), str(alias))
            else:
                alias.symlink_to(other, target_is_directory=True)
            try:
                self.cli('alias/outside', ok=False)
                self.cli('alias', ok=False)
                self.cli()
            finally:
                alias.rmdir() if os.name == 'nt' else alias.unlink()
            self.b.unlink()
            self.b.hardlink_to(target / self.a.name)
            self.cli(ok=False)
            self.b.unlink()

    def test_symlink_metadata_refused_before_open(self):
        self.saves(script(), script())
        original = Path.lstat

        def linked(path):
            if path == self.b:
                return os.stat_result((stat.S_IFLNK,) + (0,) * 9)
            return original(path)

        with patch.object(Path, 'lstat', linked), patch.object(os, 'open', side_effect=AssertionError):
            with self.assertRaisesRegex(pc.SaveError, 'Links'):
                pc.read_place(self.b)

    def test_bounded_work_and_directory_scan(self):
        self.saves(script(), script())
        with patch.object(pc, 'MAX_ENTRIES', 1):
            with self.assertRaisesRegex(pc.SaveError, 'directory entries'):
                pc.pair([self.root])
        with patch.object(pc, 'MAX_SCRIPTS', 1):
            with self.assertRaisesRegex(pc.SaveError, 'Too many scripts'):
                self.saves(script() + script('Extra'), script())
        with patch.object(pc, 'DIFF_BUDGET', 1):
            report = self.saves(script() + script('Extra'),
                                script(code='b') + script('Extra', 'b'))
            self.assertEqual([r['ranges'] is None for r in report['changes']], [False, True])

    def test_detect_change_to_first_save_while_reading_second(self):
        self.saves(script(), script())
        read = pc.read_place

        def changing(path):
            if path == self.b:
                self.a.write_bytes(tree(script(code='changed while reading')).encode())
            return read(path)

        with patch.object(pc, 'read_place', changing):
            with self.assertRaisesRegex(pc.SaveError, 'changed during comparison'):
                pc.compare([self.a, self.b])

    def test_file_link_refused(self):
        self.saves(script(), script())
        self.b.unlink()
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / 'outside.rbxlx'
            outside.write_bytes(self.a.read_bytes())
            try:
                self.b.symlink_to(outside)
            except OSError as err:
                if getattr(err, 'winerror', None) == 1314:
                    self.skipTest('File symlink creation unavailable on this Windows host')
                raise
            self.cli(ok=False)

    def test_source_is_data_and_settings_cannot_emit_arbitrary_text(self):
        payload = "open('unexpected','w').write('PRIVATE_MARKER')"
        self.saves(script(code=payload), script(code='PRIVATE_MARKER'))
        self.cli('--json')
        self.cli()
        self.assertFalse((self.root / 'unexpected').exists())
        for prop in ('<token name="RunContext">PRIVATE_MARKER</token>',
                     '<string name="Enabled">true</string>',
                     '<bool name="Enabled">true</bool><bool name="Disabled">true</bool>',
                     '<string name="Source">PRIVATE_MARKER</string>'):
            self.b.write_bytes(tree(script(props=prop)).encode())
            self.cli(ok=False)

    def test_unicode_line_offsets_and_combined_change(self):
        r = self.saves(script('灯', 'a\u2028b\nleft'), script('灯', 'a\u2028b\nright',
                       '<bool name="Enabled">false</bool>', kind='LocalScript'))
        row, = r['changes']
        self.assertEqual(row['change'], 'source + settings')
        self.assertEqual(row['ranges'], [{'left':[2,2], 'right':[2,2]}])
        self.assertEqual(row['settings']['right']['enabled'], False)

    def test_duplicate_group_and_removal(self):
        a = script('Same', 'a') + script('Same', 'b')
        self.assertEqual(self.saves(a, script('Same', 'b') + script('Same', 'a'))['changes'], [])
        row, = self.saves(a, script('Same', 'b'))['changes']
        self.assertEqual(row['change'], 'duplicate path, group changed')
        self.assertEqual([len(row[k]) for k in ('left_xml','right_xml')], [2,1])
        self.assertNotIn('ranges', row)


if __name__=='__main__':
    unittest.main()
