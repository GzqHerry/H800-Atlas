import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import nas
import nas_orion
import server
import test_nas_reconcile as recovery


class OrionTests(unittest.TestCase):
    def setUp(self):
        recovery.NasRecoveryTests.setUp(self)
        self.orion=self.base/'orion';self.orion.mkdir()
        self.stack.enter_context(patch.object(nas_orion,'ROOT',str(self.orion)))
        self.stack.enter_context(patch.object(nas_orion,'status',return_value=dict(available=True,writable=True,note='')))
        def execute(script,params,timeout=45):
            return json.loads(subprocess.check_output([sys.executable,'-B','-c',script],input=json.dumps(params),text=True))
        self.stack.enter_context(patch.object(nas_orion,'execute',side_effect=execute))
        self.stack.enter_context(patch.object(nas_orion,'endpoints',side_effect=lambda src,dst:[str(src)+('/' if Path(src).is_dir() else ''),str(dst)+('/' if Path(src).is_dir() else '')]))

    def test_orion_full_backup_source_binding_and_invalidation(self):
        meta=dict(path=str(self.source),resolved=str(self.source),name=self.source.name,group=str(self.source.parent),kind='checkpoint',nasStore='NAS-Orion')
        nas.JOBS.mkdir();nas.write_job(dict(id='orion',source=str(self.source),meta=meta,action='upload',state='待传输',started=1))
        nas.worker('orion');done=json.loads((nas.JOBS/'orion.json').read_text())
        self.assertEqual(done['state'],'完成',done)
        self.assertTrue((Path(done['destination'])/'optimizer.bin').is_file())
        self.assertEqual(nas.remote('checkpoints'),[])
        copies=nas.remote('checkpoints',store='NAS-Orion')
        self.assertEqual(len(copies),1);self.assertTrue(copies[0]['verified'])
        self.assertEqual(server.cleanup_preview()['items'][0]['store'],'NAS-Orion')
        self.assertEqual(server.nas_batch_preview('upload','NAS-Orion')['items'],[])
        self.assertEqual(len(server.nas_batch_preview('upload','NAS')['items']),1)
        (Path(done['destination'])/'optimizer.bin').write_bytes(b'corrupted')
        self.assertFalse(nas.remote('checkpoints',store='NAS-Orion')[0]['verified'])
        self.assertEqual(server.cleanup_preview()['items'],[])

    def test_historical_manifest_alone_is_not_current_content_proof(self):
        dest=self.orion/'alice'/'checkpoints'/'run-0123456789ab'/'checkpoint-10'/('a'*24)/'checkpoint-10'
        dest.parent.mkdir(parents=True);shutil.copytree(self.source,dest)
        (dest.parent/'.atlas-checkpoint.json').write_text(json.dumps(dict(kind='checkpoint',source=str(self.source),path=str(self.source),bytes=17)))
        job=dict(id='old',action='upload',state='完成',source=str(self.source),destination=str(dest),started=1,bytes=17)
        with patch.object(nas,'legacy_copies',return_value=[dict(source=str(self.source),destination=str(dest),bytes=17,updated=1)]):
            copy=nas_orion.remote('checkpoints')[0];self.assertFalse(copy['verified'])
            nas_orion.verify(self.source,dest)
            self.assertTrue(nas_orion.remote('checkpoints')[0]['verified'])
            self.assertEqual(server.cleanup_preview()['items'][0]['path'],str(self.source))
            # A changed archive-side manifest cannot transfer proof to another source.
            other=self.local/'other'/'checkpoint-10'
            (dest.parent/'.atlas-checkpoint.json').write_text(json.dumps(dict(kind='checkpoint',source=str(other),path=str(other),bytes=17)))
            copies=nas_orion.remote('checkpoints')
            self.assertEqual(len(copies),1);self.assertEqual(copies[0]['source'],str(self.source))

    def test_invalid_remote_paths_and_sibling_links_are_rejected(self):
        for p in ['/etc',str(self.orion/'..'/'escape')]:
            with self.assertRaises(ValueError):nas_orion.destination_path(p)
        dest=self.orion/'copy';dest.symlink_to(self.source,target_is_directory=True)
        with self.assertRaises(ValueError):nas_orion.verify(self.source,dest)

    def test_cleanup_rechecks_orion_content_and_only_deletes_local_fixture(self):
        dest=self.orion/'checkpoint-10';shutil.copytree(self.source,dest)
        proof=nas_orion.verify(self.source,dest)
        job=dict(id='cleanup',source=str(self.source),meta=dict(resolved=str(self.source),cleanupIdentity=nas.cleanup_identity(self.source)))
        with patch.object(nas,'copies',return_value=[proof]):
            (dest/'optimizer.bin').write_bytes(b'corrupted')
            with self.assertRaises(ValueError):nas.remove_verified_copy(self.source,job,lambda *a,**k:None)
            self.assertTrue(self.source.exists())
            (dest/'optimizer.bin').write_bytes(b'optimizer')
            nas.remove_verified_copy(self.source,job,lambda *a,**k:None)
            self.assertFalse(self.source.exists());self.assertTrue((dest/'weights.bin').is_file())

    def test_single_file_backup_and_server_owned_target(self):
        self.source=self.local/'run'/'step-20.pt';self.source.write_bytes(b'single file')
        meta=dict(path=str(self.source),resolved=str(self.source),name=self.source.name,group=str(self.source.parent),kind='checkpoint',nasStore='NAS-Orion')
        nas.JOBS.mkdir();nas.write_job(dict(id='single',source=str(self.source),meta=meta,action='upload',state='待传输',started=1))
        nas.worker('single');done=json.loads((nas.JOBS/'single.json').read_text())
        self.assertEqual(done['state'],'完成',done)
        self.assertEqual(Path(done['destination']).read_bytes(),b'single file')
        self.assertTrue(nas.remote('checkpoints',store='NAS-Orion')[0]['verified'])


if __name__=='__main__':
    import unittest
    unittest.main()
