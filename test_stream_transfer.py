"""Exercise the actual source/relay/receiver processes without a shared filesystem transport."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import grus
import grus_catalog
import transfer_relay
import tianji
import nas


class StreamTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.home=self.root/'alice';self.home.mkdir()
        self.jobs=self.home/'.local/share/h800-atlas/uploads';self.jobs.mkdir(parents=True)
        self.target=self.root/'remote';self.target.mkdir()
        self.locks=self.root/'locks';self.locks.mkdir()
        self.source=self.root/'training'/'global_step_1940';self.source.mkdir(parents=True)
        (self.source/'actor').mkdir();(self.source/'actor'/'.metadata').write_bytes(b'dcp metadata')
        (self.source/'actor'/'rank0.distcp').write_bytes(bytes(range(256))*10000)
        (self.source/'optimizer').mkdir();(self.source/'optimizer'/'rank0.pt').write_bytes(b'optimizer-state')
        (self.source/'empty').mkdir()
        self.release=Path(__file__).parent.resolve()

    def tearDown(self):self.temp.cleanup()

    def transfer(self,source=None,jid='d'*32,user='alice',mode='archive'):
        source=source or self.source
        meta=dict(gatewayRelay=True,payloadMode=mode,format='pytorch-dcp',resolved=str(source),path=str(source),name=source.name,group=str(source.parent),kind='checkpoint')
        job=dict(id=jid,source=str(source),meta=meta,state='待传输',action='upload-agx')
        (self.jobs/(jid+'.json')).write_text(json.dumps(job))
        cfg=dict(id=jid,source=str(source),meta=meta,user=user,node=socket.gethostname().lower(),target='AGX',ssh=[],release=str(self.release))
        source_code='import os,runpy,sys;os.environ["HOME"]='+repr(str(self.home))+';sys.argv=['+repr(str(self.release/'transfer_source.py'))+','+repr(jid)+'];runpy.run_path(sys.argv[0],run_name="__main__")'
        target_code='import sys,socket,transfer_receiver as r;r.TARGETS["AGX"]=(socket.gethostname().split(".")[0].lower(),'+repr(str(self.target))+');r.run(sys.stdin.buffer)'
        with patch.object(tianji,'grant_dir',return_value=self.locks):
            result=transfer_relay.run(cfg,source_command=[sys.executable,'-B','-u','-c',source_code],target_command=[sys.executable,'-B','-u','-c',target_code])
        return result,json.loads((self.jobs/(jid+'.json')).read_text())

    def test_complete_dcp_stream_and_source_bound_catalog(self):
        result,job=self.transfer()
        self.assertTrue(result['verified']);self.assertEqual(job['state'],'完成')
        dest=Path(result['destination'])
        self.assertTrue((dest/'empty').is_dir())
        for p in self.source.rglob('*'):
            if p.is_file():self.assertEqual(p.read_bytes(),(dest/p.relative_to(self.source)).read_bytes())
        row=grus_catalog.read_checkpoint(dest)
        self.assertEqual(row['payloadMode'],'archive');self.assertEqual(row['format'],'pytorch-dcp')
        self.assertEqual(row['sourceKey'],job['grusSource'])
        again,_=self.transfer(jid='e'*32)
        self.assertEqual(again['destination'],result['destination'])
        (dest/'actor'/'rank0.distcp').write_bytes(b'corrupted')
        self.assertIsNone(grus_catalog.read_checkpoint(dest))

    def test_single_file_is_preserved_as_a_file(self):
        path=self.root/'policy_best.pt';path.write_bytes(b'actual single-file payload')
        result,job=self.transfer(path)
        self.assertEqual(Path(result['destination']).read_bytes(),path.read_bytes())
        row=grus_catalog.read_checkpoint(Path(result['destination']).parent)
        self.assertEqual(row['artifactKind'],'file');self.assertEqual(row['destination'],result['destination'])

    def test_inference_payload_keeps_existing_projection(self):
        p=self.root/'checkpoint-10';p.mkdir()
        (p/'config.json').write_text('{}');(p/'model.safetensors').write_bytes(b'weight')
        (p/'optimizer.pt').write_bytes(b'not inference payload')
        result,_=self.transfer(p,mode='inference')
        self.assertFalse((Path(result['destination'])/'optimizer.pt').exists())

    def test_wrong_authenticated_identity_does_not_publish(self):
        with self.assertRaises(PermissionError):self.transfer(user='bob')
        self.assertEqual(list(self.target.iterdir()),[])

    def test_source_symlinks_fail_without_publishing(self):
        (self.source/'outside').symlink_to('/etc/passwd')
        with self.assertRaises(ConnectionError):self.transfer()
        self.assertEqual(list(self.target.iterdir()),[])

    def test_scratch_identity_includes_selected_node(self):
        path=Path('/scratch/alice/run/checkpoint-10')
        self.assertNotEqual(grus.source_keys(path,'alice','h800-node12'),grus.source_keys(path,'alice','h800-node13'))
        self.assertNotEqual(grus.deployment_task(path,'alice','h800-node12'),grus.deployment_task(path,'alice','h800-node13'))

    def test_receiver_rejects_path_traversal_before_creating_target(self):
        from transfer_receiver import relative
        for name in ('../outside','a/../../outside','/absolute','a//b','.atlas-transfer-source.json'):
            with self.assertRaises(ValueError):relative(name)

    def test_submitting_another_target_does_not_invalidate_queued_relay(self):
        meta=dict(gatewayRelay=True,path=str(self.source),resolved=str(self.source),name=self.source.name,group=str(self.source.parent))
        with patch.object(nas,'JOBS',self.jobs),patch.object(nas,'LEGACY_JOBS',self.root/'unused'):
            first=nas.enqueue(meta,'upload-grus','a'*32)
            nas.enqueue(meta,'upload-tianji','b'*32)
            stored=json.loads((self.jobs/(first['id']+'.json')).read_text())
            self.assertEqual(stored['state'],'待传输');self.assertNotIn('error',stored)

    def test_launch_preserves_each_selected_node_and_authenticated_channel(self):
        folder=self.root/'relay-records';folder.mkdir()
        for number in range(11,17):
            worker=SimpleNamespace(user='alice',node='h800-node'+str(number),directory=self.root/'session',base=['ssh','-oControlPath=/private/session/ssh','alice@h800-node'+str(number)])
            jid=('%032x'%number)
            job=dict(id=jid,source=str(self.source),meta={'gatewayRelay':True},action='upload-agx')
            with patch.object(transfer_relay,'records',return_value=folder),patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
                transfer_relay.launch(worker,job,self.release)
                cfg=json.loads((folder/(jid+'.json')).read_text())
                self.assertEqual(cfg['node'],worker.node);self.assertEqual(cfg['ssh'],worker.base)
                self.assertEqual(cfg['target'],'AGX');self.assertNotIn('password',cfg)
                self.assertIn('systemd-run',run.call_args.args[0])

    def test_logout_keeps_active_transfer_channel_and_revokes_browser_session(self):
        os.environ.setdefault('XDG_RUNTIME_DIR',str(self.root))
        import gateway,threading
        session=self.root/'session';session.mkdir();(session/'session.json').write_text('{}')
        worker=SimpleNamespace(lock=threading.Lock(),directory=session,stop_child=lambda:None,base=['ssh','host'])
        with patch.object(transfer_relay,'active',return_value=True),patch.object(subprocess,'run') as run:
            gateway.Worker.close(worker)
            run.assert_not_called()
        self.assertFalse((session/'session.json').exists());self.assertTrue(session.exists())

    def test_exited_relay_is_visible_as_failed_without_cross_user_status_access(self):
        folder=self.root/'status';folder.mkdir();jid='f'*32
        (folder/(jid+'.json')).write_text(json.dumps(dict(id=jid,user='alice',state='running',started=0)))
        with patch.object(transfer_relay,'records',return_value=folder),patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='inactive\n')):
            self.assertIsNone(transfer_relay.status(jid,'bob'))
            self.assertIsNone(transfer_relay.status('../other','alice'))
            self.assertEqual(transfer_relay.status(jid,'alice')['state'],'failed')
            self.assertEqual(transfer_relay.failed_jobs('alice'),[jid])


if __name__=='__main__':unittest.main()
