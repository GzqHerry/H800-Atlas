"""Run on Linux: mounted NAS transport, isolation and storage volume regression tests."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nas
import server
import storage_usage


class MountedNasTests(unittest.TestCase):
    def test_volume_paths_do_not_follow_personal_data_link(self):
        self.assertEqual(server.MOUNTS['data'], Path('/data'))
        self.assertEqual(server.MOUNTS['nas'], Path('/nfs/datasets'))
        self.assertEqual(list(server.MOUNTS), ['home', 'workspace', 'data', 'nas'])
        self.assertEqual(storage_usage.mount_root('nas'), Path('/nfs/datasets'))

    def test_missing_mount_is_not_enabled(self):
        with patch.object(Path, 'is_mount', return_value=False):
            self.assertFalse(nas.enabled())
            self.assertFalse(nas.catalog()['enabled'])
            self.assertEqual(nas.catalog()['root'], '/nfs/datasets')

    def test_upload_publish_checksum_and_user_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'nas';root.mkdir()
            source=Path(tmp)/'training'/'checkpoint-42';source.mkdir(parents=True)
            (source/'weights.bin').write_bytes(b'complete checkpoint fixture')
            (source/'trainer_state.json').write_text(json.dumps(dict(global_step=42,epoch=2)))
            key='training-0123456789ab'
            version,size=nas.source_signature(source)
            args=dict(key=key,version=version,checkpoint=source.name)
            with patch.object(nas,'NAS_ROOT',str(root)), patch.object(nas,'enabled',return_value=True), patch.object(nas,'HOME',Path('/home/alice')):
                target=nas.remote('prepare',**args)
                self.assertIn('atlas-checkpoints-alice',target['stage'])
                self.assertEqual(nas.remote('checkpoints'),[])
                shutil.copytree(source,target['stage'],dirs_exist_ok=True)
                nas.remote('publish',meta=dict(kind='checkpoint',path=str(source),source=str(source),bytes=size),**args)
                copies=nas.remote('checkpoints')
                self.assertEqual(len(copies),1)
                self.assertEqual(copies[0]['source'],str(source))
                self.assertTrue(copies[0]['verified'])
                dest=nas.destination_path(target['final'])
                cmd=['rsync','-rl','--checksum','--dry-run','--delete','-ii','--outbuf=L','--out-format=%i|%l',str(source)+'/',dest+'/']
                self.assertTrue(nas.compare_cleanup_copy(cmd,size,lambda *a,**kw:None))
                (Path(dest)/'weights.bin').write_bytes(b'corrupt')
                self.assertFalse(nas.compare_cleanup_copy(cmd,size,lambda *a,**kw:None))
                with self.assertRaises(ValueError):nas.destination_path(str(source))
                link=root/'escaped';link.symlink_to(source,target_is_directory=True)
                with self.assertRaises(ValueError):nas.destination_path(str(link))
                with patch.object(nas,'HOME',Path('/home/bob')):
                    other=nas.remote('prepare',**args)
                    self.assertIn('atlas-checkpoints-bob',other['stage'])
                    self.assertNotEqual(other['final'],target['final'])


if __name__=='__main__':unittest.main()
