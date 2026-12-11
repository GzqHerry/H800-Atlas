"""Linux transport regressions: complete archives and UID-bound remote grants."""
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

import grus
import nas
import tianji
import server


class FullArchiveTests(unittest.TestCase):
    def test_every_artifact_shape_is_copied_completely(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); root=base/'nas'; root.mkdir()
            jobs=base/'jobs'; jobs.mkdir()
            for name,kind in [('global_step_1940','dcp'),('checkpoint-3','megatron'),('1000','orbax'),
                              ('step-000000000002','directory'),('policy_best.pt','file'),('dp_ep050.pt','file')]:
                with self.subTest(name=name):
                    path=base/'alice-run'/name
                    path.parent.mkdir(exist_ok=True)
                    if kind=='file':path.write_bytes(b'complete single checkpoint\x00'+name.encode())
                    else:
                        path.mkdir(); (path/'actor').mkdir()
                        (path/'actor'/'.metadata').write_text('metadata')
                        (path/'actor'/'shard.distcp').write_bytes(b'all optimizer and model shards')
                        (path/'training_config.yaml').write_text('epochs: 9')
                    jid='a'*32
                    meta=dict(path=str(path),resolved=str(path),name=name,group=str(path.parent),kind='checkpoint')
                    (jobs/(jid+'.json')).write_text(json.dumps(dict(id=jid,source=str(path),meta=meta,action='upload')))
                    with patch.object(nas,'JOBS',jobs),patch.object(nas,'NAS_ROOT',str(root)),patch.object(nas,'enabled',return_value=True),patch.object(nas,'HOME',Path('/home/alice')):
                        nas.worker(jid)
                        result=json.loads((jobs/(jid+'.json')).read_text())
                        self.assertEqual(result['state'],'完成',result)
                        copy=next(r for r in nas.remote('checkpoints') if r['source']==str(path))
                        self.assertTrue(copy['verified'])
                        dest=Path(copy['destination'])
                        if kind=='file':self.assertEqual(dest.read_bytes(),path.read_bytes())
                        else:
                            originals={str(p.relative_to(path)):p.read_bytes() for p in path.rglob('*') if p.is_file()}
                            archived={str(p.relative_to(dest)):p.read_bytes() for p in dest.rglob('*') if p.is_file()}
                            self.assertEqual(archived,originals)

    def test_source_links_and_special_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); root=p/'run';root.mkdir()
            (root/'external').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError):nas.source_signature(root)
            (root/'external').unlink();os.mkfifo(root/'fifo')
            with self.assertRaises(ValueError):nas.source_signature(root)


class DestinationTests(unittest.TestCase):
    def test_read_permission_failure_is_not_reported_as_unsupported_format(self):
        with patch.object(grus,'inference_files',side_effect=PermissionError):
            for target in grus.TARGETS:
                cap=grus.capability(Path('/workspace/other/model'),target)
                self.assertFalse(cap['allowed']);self.assertIn('无权读取',cap['reason'])

    def test_api_allows_native_uploads_without_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'global_step_1940';p.mkdir();(p/'.metadata').write_text('{}')
            scan=dict(items=[dict(path=str(p),format='pytorch-dcp')])
            with patch.object(server,'checkpoint_groups',return_value={p.parent:{p.name:None}}),patch.object(server,'checkpoint_read_safe',return_value=p),patch.object(server.discovery,'snapshot',return_value=scan),patch.object(nas,'enabled',return_value=True),patch.object(nas,'enqueue',return_value={'id':'queued'}) as enqueue:
                code,value=server.route('POST','/api/upload',dict(path=str(p),destination='NAS'))
                self.assertEqual(code,202,value);self.assertEqual(enqueue.call_args.args[1],'upload')
                for target in grus.TARGETS:
                    code,value=server.route('POST','/api/upload',dict(path=str(p),destination=target,transferGrant='a'*32,gatewayRelay=True))
                    self.assertEqual(code,202,value);self.assertEqual(enqueue.call_args.args[0]['payloadMode'],'archive')
                self.assertEqual(enqueue.call_count,4)

    def test_remote_only_named_checkpoints_are_not_collapsed(self):
        copies=[dict(destination='/home/agilex/ckpts/task/'+name,bytes=1,updated=1) for name in ('best','last')]
        rows={};server.merge_checkpoint_locations(rows,[],[],[],copies)
        self.assertEqual(len(rows),2)

    def test_inference_requirements_are_independent_of_directory_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'final-export';p.mkdir()
            (p/'config.json').write_text('{}')
            (p/'model.safetensors.index.json').write_text(json.dumps({'weight_map':{'a':'part1.safetensors','b':'part2.safetensors'}}))
            (p/'part1.safetensors').write_bytes(b'a');(p/'part2.safetensors').write_bytes(b'b')
            for target in grus.TARGETS:self.assertTrue(grus.capability(p,target)['allowed'])
            (p/'part2.safetensors').unlink()
            for target in grus.TARGETS:self.assertEqual(grus.capability(p,target)['payload'],'archive')

    def test_identity_includes_user_and_full_training_path(self):
        a=Path('/workspace/shared/run/checkpoint-10')
        self.assertNotEqual(grus.source_keys(a,'alice'),grus.source_keys(a,'bob'))
        self.assertNotEqual(grus.deployment_task(a,'alice'),grus.deployment_task(a,'bob'))
        self.assertNotEqual(grus.deployment_task(a,'alice'),grus.deployment_task(Path('/data/shared/run/checkpoint-10'),'alice'))

    def test_broker_uses_target_bound_grants_and_read_only_descriptors(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); source=p/'final-model';source.mkdir()
            (source/'config.json').write_text('{}');(source/'model.safetensors').write_bytes(b'model')
            for target in grus.TARGETS:
                jid='a'*32
                grant=p/jid;grant.write_text(json.dumps([os.getuid(),str(source),target,None]))
                left,right=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                seen=[];errors=[]
                def fake_upload(view,job,update,transfer,target_name,**kwargs):
                    seen.append((target_name,kwargs['source_uid'],job['source']))
                    self.assertEqual((view/'model.safetensors').read_bytes(),b'model')
                    update('完成',verified=True)
                def receive():
                    try:tianji.receive(right,lambda state,**fields:right.sendall(json.dumps([state,fields]).encode()))
                    except Exception as error:errors.append(error)
                    finally:right.close()
                import array
                with patch.object(tianji,'grant_dir',return_value=p),patch.object(grus,'upload',side_effect=fake_upload):
                    thread=threading.Thread(target=receive);thread.start()
                    left.sendall(json.dumps([jid,2]).encode())
                    for name in ('config.json','model.safetensors'):
                        fd=os.open(source/name,os.O_RDONLY)
                        try:left.sendmsg([name.encode()],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
                        finally:os.close(fd)
                    left.shutdown(socket.SHUT_WR)
                    while left.recv(8192):pass
                    thread.join(5);left.close()
                self.assertFalse(errors,errors)
                self.assertEqual(seen,[(target,os.getuid(),str(source))])
                self.assertFalse(grant.exists())

    def test_another_uid_cannot_consume_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);jid='b'*32;grant=p/jid
            grant.write_text(json.dumps([os.getuid()+1,'/workspace/alice/run/checkpoint-10','AGX',None]))
            left,right=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
            try:
                left.sendall(json.dumps([jid,1]).encode())
                with patch.object(tianji,'grant_dir',return_value=p),self.assertRaises(PermissionError):tianji.receive(right,lambda *a,**k:None)
                self.assertTrue(grant.exists())
            finally:left.close();right.close()


if __name__=='__main__':unittest.main()
