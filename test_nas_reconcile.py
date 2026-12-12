import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import nas
import nas_reconcile
import server


class NasRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.home=self.base/'alice';self.home.mkdir()
        self.nasroot=self.base/'nas';self.nasroot.mkdir();self.local=self.base/'workspace';self.local.mkdir()
        self.source=self.local/'run'/'checkpoint-10';self.source.mkdir(parents=True)
        (self.source/'weights.bin').write_bytes(b'12345678')
        (self.source/'optimizer.bin').write_bytes(b'optimizer')
        self.dest=self.nasroot/'alice'/'run'/'checkpoint-10';self.dest.parent.mkdir(parents=True)
        shutil.copytree(self.source,self.dest)
        self.records=[dict(path=str(self.source),group=str(self.source.parent),name=self.source.name,localStore='H800'),
                      dict(path=str(self.dest),group=str(self.dest.parent),name=self.dest.name,localStore='NAS')]
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        for obj,name,value in [(nas,'HOME',self.home),(nas,'NAS_ROOT',str(self.nasroot)),(nas,'JOBS',self.home/'jobs'),(nas,'LEGACY_JOBS',self.home/'unused'),(server,'H',self.home)]:
            self.stack.enter_context(patch.object(obj,name,value))
        self.stack.enter_context(patch.object(nas,'enabled',return_value=True))
        self.stack.enter_context(patch.object(server,'checkpoint_groups',return_value={self.source.parent:{self.source.name:17}}))
        self.stack.enter_context(patch.object(server,'checkpoint_read_safe',side_effect=lambda p:p.resolve(strict=True)))
        self.stack.enter_context(patch.object(server.discovery,'snapshot',return_value=dict(items=self.records)))
        self.stack.enter_context(patch.object(server.discovery,'personal_roots',return_value=[self.local,self.nasroot/'alice']))
        self.stack.enter_context(patch.object(server.discovery,'storage',side_effect=lambda p:'NAS' if self.nasroot in Path(p).parents else 'H800'))

    def test_mirror_checksum_registers_source_and_enables_cleanup_without_deleting(self):
        row=nas_reconcile.verify(self.source,self.dest)
        self.assertTrue(self.source.exists());self.assertTrue(row['verified'])
        self.assertEqual(nas.remote('checkpoints')[0]['source'],str(self.source))
        self.assertEqual(server.cleanup_preview()['items'][0]['destination'],str(self.dest))
        self.assertEqual(server.nas_batch_preview()['items'],[])
        # Proof becomes unusable after a target modification, even a same-length one.
        (self.dest/'weights.bin').write_bytes(b'87654321')
        self.assertEqual(nas_reconcile.verified_receipts(),[])
        self.assertEqual(server.cleanup_preview()['items'],[])

    def test_equal_size_corruption_or_missing_optimizer_is_not_verified(self):
        (self.dest/'weights.bin').write_bytes(b'87654321')
        with self.assertRaises(ValueError):nas_reconcile.verify(self.source,self.dest)
        (self.dest/'weights.bin').write_bytes(b'12345678');(self.dest/'optimizer.bin').unlink()
        with self.assertRaises(ValueError):nas_reconcile.verify(self.source,self.dest)
        self.assertEqual(nas_reconcile.verified_receipts(),[])

    def test_candidate_requires_mirror_relative_path_not_just_checkpoint_name(self):
        pairs=nas_reconcile.candidates(self.home,self.records)
        self.assertEqual(len(pairs),1)
        self.dest.rename(self.dest.parent/'checkpoint-20')
        other=self.nasroot/'alice'/'another-experiment'/self.source.name;other.mkdir(parents=True)
        self.assertEqual(nas_reconcile.candidates(self.home,self.records),[])

    def test_old_orion_jobs_never_count_as_current_datasets_backup(self):
        job=dict(id='old',source=str(self.source),destination='/mnt/orion/data/public/alice/checkpoints/run/checkpoint-10/v/checkpoint-10',action='upload',state='完成',started=1,bytes=17)
        with patch.object(nas,'job_list',return_value=[job]):
            copies=nas.legacy_copies();self.assertEqual(copies[0]['store'],'NAS-Orion')
            self.assertFalse(copies[0]['verified']);self.assertTrue(copies[0]['previouslyVerified'])
            self.assertFalse(nas.stores()['NAS-Orion']['available'])
            self.assertEqual(len(server.nas_batch_preview()['items']),1)
            self.assertEqual(server.cleanup_preview()['items'],[])

    def test_full_backup_worker_preserves_optimizer_then_preview_skips_existing_copy(self):
        item=server.nas_batch_preview()['items'][0]
        meta=dict(path=item['path'],resolved=item['resolved'],group=str(self.source.parent),name=self.source.name,kind='checkpoint',uploadIdentity=item['identity'])
        nas.JOBS.mkdir();job=dict(id='test',source=str(self.source),meta=meta,action='upload',started=1,state='待传输')
        nas.write_job(job);nas.worker('test')
        done=json.loads((nas.JOBS/'test.json').read_text());self.assertEqual(done['state'],'完成',done)
        self.assertEqual((Path(done['destination'])/'optimizer.bin').read_bytes(),b'optimizer')
        self.assertEqual(server.nas_batch_preview()['items'],[])
        self.assertTrue(self.source.exists())

    def test_submit_binds_selection_and_destination_and_does_not_add_new_items(self):
        item=server.nas_batch_preview()['items'][0]
        with patch.object(nas,'enqueue_nas_batch',return_value=dict(jobs=[{'id':'q'}],skipped=[])) as enqueue:
            result=server.nas_batch_submit(dict(items=[item,item]))
            self.assertEqual(len(enqueue.call_args.args[0]),1)
            self.assertEqual(enqueue.call_args.args[1],'upload')
            self.assertEqual(len(result['jobs']),1)
        with self.assertRaises(ValueError):server.nas_batch_submit(dict(items=[item],destination='NAS-Orion'))
        (self.source/'new').write_bytes(b'changed')
        with patch.object(nas,'enqueue_nas_batch') as enqueue:
            self.assertEqual(len(server.nas_batch_submit(dict(items=[item]))['skipped']),1)
            enqueue.assert_not_called()

    def test_verification_submit_uses_server_discovered_destination(self):
        item=server.nas_batch_preview('verify')['items'][0];item['destination']='/etc'
        with patch.object(nas,'enqueue_nas_batch',return_value=dict(jobs=[],skipped=[])) as enqueue:
            server.nas_batch_submit(dict(mode='verify',items=[item]))
            self.assertEqual(enqueue.call_args.args[1],'verify-nas')
            self.assertEqual(enqueue.call_args.args[0][0]['destination'],str(self.dest))


if __name__=='__main__':unittest.main()
