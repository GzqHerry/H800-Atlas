"""Bulk cleanup authorization and real checksum-before-delete regressions (Linux)."""
import os
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import nas
import nas_orion
import server


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.backup=self.root/'nas';self.backup.mkdir()
        self.source=self.root/'run'/'checkpoint-10';self.source.mkdir(parents=True)
        (self.source/'weights.bin').write_bytes(b'original weights')
        (self.source/'optimizer').mkdir()
        (self.source/'optimizer'/'state.bin').write_bytes(b'optimizer')
        self.dest=self.backup/self.source.name
        shutil.copytree(self.source,self.dest)
        self.copies=[dict(source=str(self.source),destination=str(self.dest),verified=True,updated=1,bytes=25)]
        self.groups={self.source.parent:{self.source.name:25}}
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(nas_orion,'remote',return_value=[]))
        for obj,name,value in [(nas,'enabled',True),(nas,'remote',self.copies),(nas,'job_list',[]),
                               (server,'checkpoint_groups',self.groups)]:
            self.stack.enter_context(patch.object(obj,name,return_value=value))
        self.stack.enter_context(patch.object(nas,'NAS_ROOT',str(self.backup)))
        self.stack.enter_context(patch.object(server,'checkpoint_read_safe',side_effect=lambda p:p.resolve(strict=True)))
        self.stack.enter_context(patch.object(server.discovery,'storage',side_effect=lambda p:'NAS' if self.backup in p.parents else 'H800'))

    def job(self,path=None):
        path=path or self.source
        return dict(id='abc123',source=str(path),meta=dict(resolved=str(path),cleanupIdentity=nas.cleanup_identity(path)))

    def remove(self,path=None,job=None,update=None):
        path=path or self.source
        nas.remove_verified_copy(path,job or self.job(path),update or (lambda *a,**kw:None))

    def test_preview_requires_verified_source_registered_owner_and_no_active_transfer(self):
        self.assertEqual(len(server.cleanup_preview()['items']),1)
        with patch.object(nas,'remote',return_value=[dict(self.copies[0],verified=False)]):
            self.assertEqual(server.cleanup_preview()['items'],[])
        with patch.object(nas,'remote',return_value=[dict(self.copies[0],source='/another/experiment/checkpoint-10')]):
            self.assertEqual(server.cleanup_preview()['items'],[])
        with patch.object(server,'checkpoint_groups',return_value={}):
            self.assertEqual(server.cleanup_preview()['items'],[])
        with patch.object(server.os,'getuid',return_value=os.getuid()+1):
            self.assertEqual(len(server.cleanup_preview()['skipped']),1)
        with patch.object(nas,'job_list',return_value=[dict(source=str(self.source),state='传输中')]):
            self.assertEqual(len(server.cleanup_preview()['skipped']),1)

    def test_preview_excludes_nas_symlinks_and_nested_artifacts(self):
        self.groups[self.dest.parent]={self.dest.name:25}
        self.copies.append(dict(self.copies[0],source=str(self.dest)))
        link=self.source.parent/'linked';link.symlink_to(self.source,target_is_directory=True)
        self.groups[self.source.parent][link.name]=25
        self.copies.append(dict(self.copies[0],source=str(link)))
        result=server.cleanup_preview()
        self.assertEqual([c['path'] for c in result['items']],[str(self.source)])
        self.assertEqual(len(result['skipped']),1)
        child=self.source/'optimizer'
        self.groups[self.source]={child.name:9}
        self.copies.append(dict(self.copies[0],source=str(child)))
        self.assertEqual(server.cleanup_preview()['items'],[])

    def test_batch_uses_only_reviewed_unchanged_candidates_and_deduplicates(self):
        item=server.cleanup_preview()['items'][0]
        other=self.source.parent/'checkpoint-20';shutil.copytree(self.source,other)
        self.groups[other.parent][other.name]=25
        self.copies.append(dict(self.copies[0],source=str(other)))
        with patch.object(nas,'enqueue_cleanup_batch',return_value=dict(jobs=[dict(id='queued')],skipped=[])) as enqueue:
            result=server.cleanup_submit(dict(items=[item,item,dict(item,path='/etc/passwd')]))
            self.assertEqual(len(result['jobs']),1)
            self.assertEqual(len(result['skipped']),1)
            self.assertEqual(enqueue.call_count,1)
            self.assertEqual(enqueue.call_args.args[0][0]['path'],str(self.source))
        (self.source/'new-file').write_bytes(b'new')
        with patch.object(nas,'enqueue_cleanup_batch') as enqueue:
            self.assertEqual(len(server.cleanup_submit(dict(items=[item]))['skipped']),1)
            enqueue.assert_not_called()

    def test_batch_reports_conflicting_upload_and_validates_input(self):
        item=server.cleanup_preview()['items'][0]
        with patch.object(nas,'enqueue_cleanup_batch',return_value=dict(jobs=[],skipped=[dict(path=item['path'],reason='busy')])):
            result=server.cleanup_submit(dict(items=[item]))
            self.assertEqual(result['jobs'],[])
            self.assertEqual(result['skipped'][0]['reason'],'busy')
        for items in (None,[],[{}],[item]*1001):
            with self.assertRaises(ValueError):server.cleanup_submit(dict(items=items))

    def test_batch_launches_one_worker_and_does_not_duplicate_active_sources(self):
        jobs=self.root/'jobs'
        metas=[dict(path='/run/checkpoint-'+str(i),resolved='/run/checkpoint-'+str(i)) for i in range(4)]
        active=dict(id='existing',source=metas[0]['path'],action='upload',state='传输中')
        with patch.object(nas,'JOBS',jobs),patch.object(nas,'job_list',return_value=[active]),patch.object(nas.subprocess,'Popen') as popen:
            popen.return_value.pid=12345
            result=nas.enqueue_cleanup_batch(metas+metas[1:2])
            self.assertEqual(popen.call_count,1)
            self.assertIn('--remove-batch',popen.call_args.args[0])
            self.assertEqual(len(list(jobs.glob('*.json'))),3)
            self.assertEqual(len(result['skipped']),1)
            self.assertEqual(len({j['id'] for j in result['jobs']}),3)

    def test_complete_directory_deleted_only_after_real_checksum(self):
        updates=[]
        self.remove(update=lambda state,**kw:updates.append(state))
        self.assertFalse(self.source.exists())
        self.assertEqual((self.dest/'weights.bin').read_bytes(),b'original weights')
        self.assertEqual((self.dest/'optimizer'/'state.bin').read_bytes(),b'optimizer')
        self.assertIn('重新校验',updates);self.assertEqual(updates[-1],'完成')

    def test_single_file_supported_and_corruption_preserves_source(self):
        file=self.source.parent/'policy.pt';file.write_bytes(b'12345678')
        dest=self.backup/file.name;dest.write_bytes(b'87654321')
        copies=[dict(source=str(file),destination=str(dest),verified=True,updated=1,bytes=8)]
        with patch.object(nas,'remote',return_value=copies):
            with self.assertRaises(ValueError):self.remove(file)
            self.assertEqual(file.read_bytes(),b'12345678')
            dest.write_bytes(file.read_bytes())
            self.remove(file)
        self.assertFalse(file.exists());self.assertEqual(dest.read_bytes(),b'12345678')

    def test_corrupt_or_missing_backup_never_deletes_directory(self):
        (self.dest/'weights.bin').write_bytes(b'CORRUPT! weights')
        with self.assertRaises(ValueError):self.remove()
        self.assertTrue(self.source.is_dir())
        with patch.object(nas,'remote',return_value=[]):
            with self.assertRaises(ValueError):self.remove()
        self.assertTrue(self.source.is_dir())

    def test_changes_after_confirmation_or_during_checksum_preserved(self):
        job=self.job();(self.source/'new').write_bytes(b'new')
        with self.assertRaises(ValueError):self.remove(job=job)
        (self.source/'new').unlink()
        def changed(cmd,size,update):
            (self.source/'weights.bin').write_bytes(b'changed during checksum')
            return True
        with patch.object(nas,'compare_cleanup_copy',side_effect=changed):
            with self.assertRaises(ValueError):self.remove()
        self.assertTrue(self.source.exists())

    def test_external_links_and_wrong_owner_never_deleted(self):
        (self.source/'outside').symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):self.remove()
        self.assertTrue(self.source.exists())
        with patch.object(nas.os,'getuid',return_value=os.getuid()+1):
            with self.assertRaises(ValueError):self.remove()
        self.assertTrue(self.source.exists())


if __name__=='__main__':unittest.main()
