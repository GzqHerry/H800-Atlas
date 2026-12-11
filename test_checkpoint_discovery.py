"""Linux regressions built from the December all-user discovery audit layouts."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkpoint_discovery as d
import monitor
import server
import charts


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='atlas-catalog-')
        self.root = Path(self.tmp.name)
        self.home = self.root/'home'/'alice'
        self.home.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, value=b'fixture tensor payload'):
        p = self.root/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(json.dumps(value).encode() if isinstance(value, dict) else value)
        return p

    def hf(self, name, step=10):
        self.put(name+'/model.safetensors')
        self.put(name+'/trainer_state.json', dict(global_step=step,epoch=2,num_train_epochs=6,
                                                log_history=[dict(step=step,loss=.2,learning_rate=.0001)]))
        return self.root/name

    def run_scan(self, seeds, registered=(), state=None, **kwargs):
        state = state or d.empty_state()
        d.scan_chunk(state, list(map(str,seeds)), registered, seconds=10, **kwargs)
        return state

    def test_plural_outputs_and_nested_job_runs(self):
        a=self.hf('workspace/alice/Enactive/outputs/experiment/checkpoint-10')
        b=self.hf('workspace/alice/another/experiments/task/runs/job-42/train/checkpoint-10')
        state=self.run_scan([self.root/'workspace'/'alice'])
        self.assertEqual(set(state['rows']),{str(a),str(b)})
        self.assertNotEqual(state['rows'][str(a)]['group'],state['rows'][str(b)]['group'])

    def test_uid_aliases_are_discovered_without_username_mapping(self):
        alias=self.root/'workspace'/'unrelated-short-name';alias.mkdir(parents=True)
        roots=d.personal_roots(self.home,[alias.parent])
        self.assertIn(str(alias),roots)

    def test_symlink_alias_cycle_and_two_mount_paths_are_one_candidate(self):
        checkpoint=self.hf('nas/alice/experiment/checkpoint-10')
        alias=self.root/'workspace'/'alias';alias.parent.mkdir()
        alias.symlink_to(checkpoint.parent, target_is_directory=True)
        (checkpoint.parent/'cycle').symlink_to(checkpoint.parent,target_is_directory=True)
        state=self.run_scan([alias,checkpoint.parent])
        self.assertEqual(list(state['rows']),[str(checkpoint)])
        self.assertFalse(state['queue'])

    def test_rlinf_actor_dcp(self):
        p=self.put('runs/job-23558/train/checkpoints/global_step_1940/actor/dcp_checkpoint/.metadata').parents[2]
        self.put('runs/job-23558/train/checkpoints/global_step_1940/actor/dcp_checkpoint/__0_0.distcp')
        row=d.inspect(p)
        self.assertEqual(row['format'],'pytorch-dcp')
        state=self.run_scan([p.parent])
        self.assertEqual(len(state['rows']),1)
        self.assertEqual(row['step'],1940)

    def test_rlinf_actor_hf(self):
        self.put('runs/exp/checkpoints/global_step_200/actor/config.json',{})
        p=self.put('runs/exp/checkpoints/global_step_200/actor/model.safetensors').parents[1]
        self.assertEqual(d.inspect(p)['format'],'rlinf-actor')

    def test_megatron_wrapper_is_not_counted_twice(self):
        base='pipeline/runs/resume-22977/checkpoint-3'
        self.put(base+'/latest_checkpointed_iteration.txt',b'3')
        self.put(base+'/iter_0000003/.metadata')
        self.put(base+'/iter_0000003/__0_0.distcp')
        state=self.run_scan([self.root/'pipeline'])
        self.assertEqual(len(state['rows']),1)
        row=next(iter(state['rows'].values()))
        self.assertEqual(row['path'],str(self.root/base))
        self.assertEqual(row['step'],3)

    def test_hf_fsdp_subdirectory(self):
        base='Enactive/outputs/experiment/checkpoint-8370'
        self.put(base+'/trainer_state.json',dict(global_step=8370))
        self.put(base+'/pytorch_model_fsdp_0/.metadata')
        self.put(base+'/pytorch_model_fsdp_0/__0_0.distcp')
        row=d.inspect(self.root/base)
        self.assertEqual(row['format'],'pytorch-dcp')
        self.assertEqual(row['step'],8370)

    def test_native_epoch_series_without_trainer_state(self):
        base='benchmark/franka_osc_ckpts/dp/task'
        a=self.put(base+'/dp_ep050.pt')
        self.put(base+'/dp_ep100.pt')
        b=self.put(base+'/dp_ema.pt')
        self.assertEqual(d.inspect(a)['format'],'single-file')
        self.assertEqual(d.inspect(b)['format'],'single-file')

    def test_large_trainer_state_index_reads_header_only(self):
        p=self.hf('runs/experiment/checkpoint-10')
        self.put('runs/experiment/checkpoint-10/trainer_state.json',b'{"epoch":2,"global_step":10,"log_history":['+b' '*1100000+b']}')
        self.assertEqual(d.inspect(p)['step'],10)

    def test_final_model_and_saved_checkpoint_share_training_group(self):
        final=self.hf('runs/job-42/train')
        saved=self.hf('runs/job-42/train/checkpoint-10')
        records=[d.assign_identity(d.inspect(p),[]) for p in (final,saved)]
        self.assertEqual(records[0]['group'],records[1]['group'])
        self.assertEqual(len(self.merge(records)),1)

    def test_ema_shards_do_not_hide_native_fsdp_format(self):
        base='runs/exp/checkpoint-10'
        self.put(base+'/trainer_state.json',dict(global_step=10))
        self.put(base+'/parameter_ema-rank00000-of-00008.safetensors')
        self.put(base+'/pytorch_model_fsdp_0/.metadata')
        self.put(base+'/pytorch_model_fsdp_0/__0_0.distcp')
        self.assertEqual(d.inspect(self.root/base)['format'],'pytorch-dcp')

    def test_copied_effective_output_path_is_provenance(self):
        source=self.hf('runs/original/checkpoint-10')
        copied=self.hf('model-exports/job42/checkpoint-10')
        self.put('model-exports/job42/checkpoint-10/training_args.json',dict(output_dir=str(source.parent)))
        records=[d.assign_identity(d.inspect(p),[]) for p in (source,copied)]
        self.assertEqual(len(self.merge(records)),1)

    def test_unknown_backup_is_not_another_training_run(self):
        p=self.hf('model-backups/job42/checkpoint-10')
        self.assertEqual(d.inspect(p)['attribution'],'unconfirmed')

    def test_index_has_same_deduplication_as_resource_catalog(self):
        a=self.hf('runs/job-42/train')
        b=self.hf('runs/job-42/train/checkpoint-10')
        items=[d.assign_identity(d.inspect(p),[]) for p in (a,b)]
        with patch.object(d,'snapshot',return_value=dict(items=items)),patch.object(monitor,'inventory',return_value={}):
            groups=monitor.checkpoint_index(self.home)
            self.assertEqual(len(groups),1)
            self.assertEqual(groups[0]['count'],1)

    def test_step_padded_checkpoint(self):
        p=self.hf('runs/continuation/results/continued/checkpoints/step-000000000002',2)
        self.assertEqual(d.inspect(p)['step'],2)

    def test_orbax_numeric_directory(self):
        self.put('6DBenchmark/franka_osc_ckpts/forcevla/task/1000/_CHECKPOINT_METADATA',{})
        (self.root/'6DBenchmark/franka_osc_ckpts/forcevla/task/1000/params').mkdir()
        self.assertEqual(d.inspect(self.root/'6DBenchmark/franka_osc_ckpts/forcevla/task/1000')['format'],'orbax')

    def test_orbax_nested_metadata(self):
        self.put('runs/task/2000/params/_METADATA',{})
        self.assertEqual(d.inspect(self.root/'runs/task/2000')['format'],'orbax')

    def test_single_files_epochs_best_last_and_ema(self):
        base='benchmark/dp/task'
        self.put(base+'/metrics.jsonl',b'{}\n')
        for name in ['dp_ep050.pt','dp_ep100.pt','dp_ema.pt','geotwist_best.pt','geotwist_last.pt','checkpoint_step_10690.safetensors']:
            self.put(base+'/'+name)
        state=self.run_scan([self.root/'benchmark'])
        self.assertEqual(len(state['rows']),6)
        self.assertEqual(state['rows'][str(self.root/base/'checkpoint_step_10690.safetensors')]['step'],10690)
        self.assertIsNone(state['rows'][str(self.root/base/'dp_ep050.pt')]['step'])

    def test_reject_pretrained_tests_latents_and_empty_checkpoint(self):
        for parent in ['tests','fixtures','pretrained','smoke-run','export_diagnostics']:
            self.hf('project/'+parent+'/checkpoint-10')
        self.put('project/checkpoints/Qwen/config.json',{})
        self.put('project/checkpoints/Qwen/model.safetensors')
        self.put('project/video/video_latent.pt')
        self.put('project/video/metrics.jsonl',b'{}')
        (self.root/'project'/'checkpoint-999').mkdir()
        self.assertFalse(self.run_scan([self.root/'project'])['rows'])

    def test_single_file_requires_training_context(self):
        p=self.put('download/dp_best.pt')
        self.assertIsNone(d.inspect(p))

    def test_same_basename_different_experiments_not_merged(self):
        a=self.hf('one/exp/checkpoint-10')
        b=self.hf('two/exp/checkpoint-10')
        state=self.run_scan([a.parent,b.parent])
        self.assertEqual(len({r['runId'] for r in state['rows'].values()}),2)

    def test_same_run_explicit_registration_and_resume(self):
        a=self.hf('one/exp/checkpoint-10')
        b=self.hf('two/export/checkpoint-10')
        r=d.register(self.home,a.parent,job_id='11')
        r2=d.register(self.home,a.parent,job_id='12')
        self.assertEqual(r['runId'],r2['runId'])
        self.assertEqual(r2['jobs'],['11','12'])
        d.register(self.home,b.parent,run_id=r['runId'])
        state=self.run_scan([a.parent,b.parent],d.registrations(self.home))
        self.assertEqual(len({r['runId'] for r in state['rows'].values()}),1)

    def test_non_numeric_final_model_uses_its_own_training_group(self):
        a=self.hf('outputs/experiment-one')
        b=self.hf('outputs/experiment-two')
        self.assertEqual(d.inspect(a)['group'],str(a))
        self.assertNotEqual(d.inspect(a)['group'],d.inspect(b)['group'])

    def test_only_current_uid_candidates_are_collected(self):
        a=self.hf('shared/other-user/checkpoint-10')
        state=d.scan_chunk(d.empty_state(),[str(a)],uid=os.getuid()+10000)
        self.assertFalse(state['rows'])

    def test_scan_resume_persists_frontier(self):
        for i in range(6):self.hf(f'outputs/exp{i}/checkpoint-10')
        state=self.run_scan([self.root/'outputs'],max_dirs=1)
        self.assertTrue(state['queue'])
        state=json.loads(json.dumps(state))
        for _ in range(20):
            d.scan_chunk(state,[],max_dirs=2)
            if not state['queue']:break
        self.assertEqual(len(state['rows']),6)
        self.assertFalse(state['queue'])

    def test_wide_directory_is_paginated_without_losing_late_entries(self):
        base=self.root/'wide';base.mkdir()
        for i in range(1040):(base/f'notes-{i}.txt').touch()
        target=self.hf('wide/checkpoint-10')
        state=self.run_scan([base],max_dirs=1)
        self.assertTrue(state['queue'])
        for _ in range(4):d.scan_chunk(state,[],max_dirs=2)
        self.assertIn(str(target),state['rows'])

    def test_submission_script_provides_output_path(self):
        from types import SimpleNamespace
        script=self.put('project/launch.sbatch',b'OUTPUT_DIR="/workspace/short/actual-output"\n')
        text=f'42|alice|train|{script.parent}|/missing/log.out|gres/gpu=8|sbatch {script}|\n'
        with patch.object(d.subprocess,'run',return_value=SimpleNamespace(stdout=text)):
            seeds,_,_,_=d.job_seeds(self.home)
        self.assertIn('/workspace/short/actual-output',seeds)

    def test_missing_submission_line_still_provides_workdir(self):
        from types import SimpleNamespace
        text='42|alice|train|/workspace/short/project|/missing/log.out|gres/gpu=8||\n'
        with patch.object(d.subprocess,'run',return_value=SimpleNamespace(stdout=text)):
            seeds,_,_,_=d.job_seeds(self.home)
        self.assertIn('/workspace/short/project',seeds)

    def test_ambiguous_mounted_copy_is_pending_not_a_second_run(self):
        local=self.hf('workspace/alice/exp/checkpoint-10')
        copied=self.hf('nas/alice/exp/checkpoint-10')
        rows=[d.assign_identity(d.inspect(p),[]) for p in (local,copied)]
        rows[1]['localStore']='NAS'
        result=d.public(dict(rows={r['path']:r for r in rows}))
        self.assertEqual(result['items'][1]['attribution'],'unconfirmed')

    def test_native_nas_without_name_collision_stays_visible(self):
        path=self.hf('nas/alice/unique-experiment/checkpoint-10')
        row=d.assign_identity(d.inspect(path),[]);row['localStore']='NAS'
        self.assertEqual(d.public(dict(rows={row['path']:row}))['items'][0]['attribution'],'located')

    def test_permission_errors_are_reported(self):
        folder=self.root/'private';folder.mkdir()
        original=os.scandir
        def denied(path):
            if Path(path)==folder:raise PermissionError(str(path))
            return original(path)
        with patch.object(os,'scandir',side_effect=denied):
            state=self.run_scan([folder])
        self.assertEqual(state['denied'],[str(folder)])
        self.assertEqual(d.public(state)['coverage']['status'],'partial')

    def test_config_hints_are_literal_and_not_shell_executed(self):
        hints=d.output_hints('output_dir: ./runs/exp\n--save-dir /workspace/a/another\noutput_dir: $(touch /tmp/evil)\napi_key: ignored',Path('/workspace/a/project'))
        self.assertEqual(set(hints),{'/workspace/a/project/runs/exp','/workspace/a/another'})

    def test_config_output_outside_project_is_discovered(self):
        dest=self.hf('different-volume/exp/checkpoint-10')
        config=self.put('project/resolved_config.yaml',('output_dir: '+str(dest.parent)).encode())
        state=self.run_scan([config.parent])
        self.assertIn(str(dest),state['rows'])

    def test_job_query_filters_identity_and_rotates(self):
        from types import SimpleNamespace
        text='42|alice|train|/workspace/short/project|/workspace/short/logs/slurm-42.out|gres/gpu=8|sbatch launch.sh|\n43|bob|train|/workspace/bob|/workspace/bob/x|gres/gpu=8|sbatch launch.sh|\n'
        with patch.object(d.subprocess,'run',return_value=SimpleNamespace(stdout=text)):
            seeds,cursor,note,remaining=d.job_seeds(self.home)
        self.assertIn('/workspace/short/project',seeds)
        self.assertFalse(any('/bob' in p for p in seeds))

    def test_deleted_checkpoints_removed(self):
        p=self.hf('exp/checkpoint-10')
        state=self.run_scan([p])
        import shutil
        shutil.rmtree(p)
        d.scan_chunk(state,[])
        self.assertFalse(state['rows'])

    def test_metrics_for_file_does_not_invent_step_zero(self):
        from checkpoint_state import checkpoint_metrics
        result=checkpoint_metrics(dict(log_history=[dict(step=10,loss=.2)]),None,False)
        self.assertIsNone(result['loss'])
        self.assertIsNone(result['step'])

    def merge(self, records, grus=()):
        rows={r['path']:dict(r,present=True,copies=[],bytes=None,transferable=False) for r in records}
        server.merge_checkpoint_locations(rows,list(grus),[],[])
        return list(rows.values())

    def test_merge_deduplicates_explicit_run_not_just_basename(self):
        a=self.hf('one/exp/checkpoint-10');b=self.hf('two/exp/checkpoint-10')
        records=[d.assign_identity(d.inspect(p),[]) for p in (a,b)]
        self.assertEqual(len(self.merge(records)),2)
        for r in records:r['runId']='explicit-same-run';r['runOwner']='alice'
        merged=self.merge(records)
        self.assertEqual(len(merged),1)
        self.assertEqual(len(merged[0]['otherLocal']),1)

    def test_unverified_remote_basename_does_not_join_local(self):
        p=self.hf('workspace/alice/exp/checkpoint-10')
        remote=dict(destination='/mnt/data0/arx_ckpts/exp/checkpoint-10',bytes=10,updated=10)
        self.assertEqual(len(self.merge([d.assign_identity(d.inspect(p),[])],[remote])),2)

    def test_remote_only_checkpoint_keeps_step(self):
        remote=dict(destination='/mnt/data0/arx_ckpts/exp/checkpoint-123',bytes=10,updated=10)
        result=self.merge([], [remote])
        self.assertEqual(result[0]['step'],123)

    def test_best_last_are_distinct_not_step_zero(self):
        self.put('exp/metrics.jsonl',b'{}')
        a=self.put('exp/model_best.pt');b=self.put('exp/model_last.pt')
        records=[d.assign_identity(d.inspect(p),[]) for p in (a,b)]
        self.assertEqual(len(self.merge(records)),2)

    def test_resource_endpoint_handles_all_formats_and_unknown_backup(self):
        a=self.hf('outputs/experiment')
        b=self.hf('outputs/experiment/checkpoint-10')
        copied=self.hf('model-backups/experiment/checkpoint-10')
        self.put('other/metrics.jsonl',b'{}')
        single=self.put('other/policy_best.pt')
        items=[d.assign_identity(d.inspect(p),[]) for p in (a,b,copied,single)]
        scan=dict(items=items,coverage=dict(status='bounded-complete'),stamp=1)
        with patch.object(d,'snapshot',return_value=scan),patch.object(monitor,'inventory',return_value={}),patch.object(server,'H',self.home),patch.object(server,'ROOTS',[self.root]),patch.object(server.nas,'enabled',return_value=False),patch.object(server.nas,'job_list',return_value=[]),patch.object(server.grus,'checkpoints',return_value={'items':[]}):
            result=server.checkpoint_sources({'items':[]})
            self.assertEqual(len(result['items']),2)
            self.assertEqual(len(result['pending']),1)
            self.assertEqual(len(result['identities']),2)
            self.assertIsNone(next(r for r in result['items'] if r['kind']=='file')['step'])

    def test_training_charts_accept_named_models_and_files(self):
        a=self.hf('outputs/experiment')
        b=self.hf('outputs/experiment/checkpoint-10')
        self.put('other/metrics.jsonl',b'{}')
        single=self.put('other/policy_best.pt')
        items=[d.assign_identity(d.inspect(p),[]) for p in (a,b,single)]
        with patch.object(d,'snapshot',return_value=dict(items=items)),patch.object(monitor,'inventory',return_value={}):
            result=charts.training_charts(self.home,lambda p:p)
            charts.training_summary(self.home,lambda p:p)
            self.assertEqual(len(result['curves']),1)


if __name__=='__main__':unittest.main()
