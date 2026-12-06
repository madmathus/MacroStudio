import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import updater as u

INFO = {'version':'4.0.0','repository':'madmathus/MacroStudio'}

def release(tag='v4.0.1'):
    return {'tag_name':tag, 'draft':False, 'prerelease':False, 'body':'New version',
            'assets':[{'name':n,'state':'uploaded','browser_download_url':f'https://github.com/madmathus/MacroStudio/releases/download/{tag}/'+n.replace(' ','%20')} for n in [u.ASSET,'SHA256SUMS.txt']]}

class Response:
    def __init__(self, data): self.data=data; self.url='https://release-assets.githubusercontent.com/asset'
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def read(self,n):
        part,self.data=self.data[:n],self.data[n:]
        return part

class ReleaseTests(unittest.TestCase):
    def test_newer_release(self):
        self.assertEqual(u.release_candidate(release(),INFO)['tag'],'v4.0.1')
    def test_equal_and_older_versions(self):
        for tag in ['v4.0.0','v3.9.9']:
            self.assertIsNone(u.release_candidate(release(tag),INFO))
    def test_numeric_order(self):
        self.assertGreater(u.version_tuple('4.0.10'),u.version_tuple('4.0.9'))
    def test_invalid_version(self):
        for version in ['4.0','4.0.1-beta',None,'v4.1.0/evil']:
            with self.assertRaises(ValueError): u.version_tuple(version)
    def test_prerelease_and_draft_ignored(self):
        for flag in ['draft','prerelease']:
            data=release(); data[flag]=True
            self.assertIsNone(u.release_candidate(data,INFO))
    def test_foreign_asset_rejected(self):
        data=release(); data['assets'][0]['browser_download_url']='https://example.com/evil.exe'
        with self.assertRaises(ValueError): u.release_candidate(data,INFO)
    def test_incomplete_release_rejected(self):
        data=release(); data['assets'].pop()
        with self.assertRaises(ValueError): u.release_candidate(data,INFO)
    def test_checksum(self):
        digest='a'*64
        self.assertEqual(u.expected_digest(digest+'  MacroStudio.exe\n'),digest)
        with self.assertRaises(ValueError): u.expected_digest(digest+'  Wrong.exe')
    def test_no_public_release(self):
        with patch.object(u,'read_url',side_effect=HTTPError('url',404,'Not found',{},None)):
            with self.assertRaisesRegex(ValueError,'No public release'): u.latest_release(INFO)
    def test_metadata_size_limit(self):
        with patch.object(u,'urlopen',return_value=Response(b'x'*100)):
            with self.assertRaises(ValueError): u.read_url('https://api.github.com/test',20)
    def test_http_rejected(self):
        with self.assertRaises(ValueError): u.read_url('http://github.com/test',20)

class InstallTests(unittest.TestCase):
    def test_replacement_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'stage').mkdir(); (root/'app').mkdir()
            staged=root/'stage'/u.ASSET; target=root/'app'/u.ASSET
            staged.write_bytes(b'MZ-new-version'); target.write_bytes(b'MZ-old-version')
            u.replace_executable(staged,target,u.file_digest(staged))
            self.assertEqual(target.read_bytes(),b'MZ-new-version')
            self.assertEqual(target.with_name(u.ASSET+'.previous').read_bytes(),b'MZ-old-version')
    def test_bad_hash_keeps_old_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'stage').mkdir(); (root/'app').mkdir()
            staged=root/'stage'/u.ASSET; target=root/'app'/u.ASSET
            staged.write_bytes(b'MZ-new'); target.write_bytes(b'MZ-old')
            with self.assertRaises(ValueError): u.replace_executable(staged,target,'0'*64)
            self.assertEqual(target.read_bytes(),b'MZ-old')
    def test_failed_replace_keeps_old_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'stage').mkdir(); (root/'app').mkdir()
            staged=root/'stage'/u.ASSET; target=root/'app'/u.ASSET
            staged.write_bytes(b'MZ-new'); target.write_bytes(b'MZ-old')
            with patch.object(u.os,'replace',side_effect=PermissionError('locked')):
                with self.assertRaises(PermissionError): u.replace_executable(staged,target,u.file_digest(staged))
            self.assertEqual(target.read_bytes(),b'MZ-old')
            self.assertFalse(target.with_name(u.ASSET+'.new').exists())
    def test_verified_download(self):
        data=b'MZ'+b'good-executable'*100
        checksum=hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(u,'read_url',return_value=(checksum+'  '+u.ASSET).encode()), patch.object(u,'urlopen',return_value=Response(data)):
            path,digest=u.download_release(u.release_candidate(release(),INFO),tmp)
            self.assertEqual(path.read_bytes(),data)
            self.assertEqual(digest,checksum)
    def test_corrupt_download_removed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(u,'read_url',return_value=('0'*64+'  '+u.ASSET).encode()), patch.object(u,'urlopen',return_value=Response(b'MZ-corrupt')):
            with self.assertRaises(ValueError): u.download_release(u.release_candidate(release(),INFO),tmp)
            self.assertFalse((Path(tmp)/u.ASSET).exists())
    def test_html_download_rejected(self):
        data=b'<html>error</html>'; checksum=hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(u,'read_url',return_value=(checksum+'  '+u.ASSET).encode()), patch.object(u,'urlopen',return_value=Response(data)):
            with self.assertRaises(ValueError): u.download_release(u.release_candidate(release(),INFO),tmp)
    def test_oversize_download(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(u,'MAX_EXE',10), patch.object(u,'read_url',return_value=('0'*64+'  '+u.ASSET).encode()), patch.object(u,'urlopen',return_value=Response(b'MZ'+b'x'*20)):
            with self.assertRaises(ValueError): u.download_release(u.release_candidate(release(),INFO),tmp)
            self.assertFalse((Path(tmp)/u.ASSET).exists())

class QueueTests(unittest.TestCase):
    def test_no_update_dialog_during_playback(self):
        import queue
        from types import SimpleNamespace
        from unittest.mock import Mock
        app=SimpleNamespace(running=True, update_message=Mock())
        worker=u.Updater.__new__(u.Updater)
        worker.app=app; worker.root=Mock(); worker.closed=False; worker.busy=True
        worker.events=queue.Queue(); worker.events.put(('error','offline',True))
        with patch.object(u.messagebox,'showerror') as dialog:
            worker.poll()
            self.assertEqual(worker.events.qsize(),1)
            dialog.assert_not_called()
            app.running=False
            worker.poll()
            self.assertTrue(worker.events.empty())
            self.assertFalse(worker.busy)
            dialog.assert_not_called()
    def test_closed_updater_stops_polling(self):
        from unittest.mock import Mock
        worker=u.Updater.__new__(u.Updater); worker.closed=True; worker.root=Mock()
        worker.poll()
        worker.root.after.assert_not_called()
