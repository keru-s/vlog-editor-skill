#!/usr/bin/env python3
"""Local still-evidence descriptions, independently versioned from curation decisions."""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import resource
import time

PIPELINE_VERSION = 6
SUPPORTED_MODEL_TYPES = {"qwen3_vl", "qwen3_5"}  # Add architectures only after local/official-source validation.
PROMPT_VERSION = 4
PROMPT = '''只检查按时间排列的静态图片，不是观看视频。用中文返回一个JSON，简短、保守、仅写画面直接证据。
people只放人；animals放动物。猴子不属于people。人看不清则不猜身份、性别、年龄。没有证据的字段写空数组。
activity只写直接可见姿态或确有多帧变化的动作；手靠近嘴或持物不证明进食。动作不清楚写uncertainties=["具体动作待确认"]。不要断言完整持续事件。
任何字段都不得猜时间、地点、声音、镜头运动或画面质量。time_of_day必须unknown；橙红天空不能证明早晚，因此summary、landscape、segments也不能写日出/日落/黄昏/黎明等。
示例纠正：不要写“黄昏飞机舷窗”，写“舷窗外有蓝色和橙红色天空与云层”，uncertainties写“具体时段待确认”。不要写“猴子吃东西”，除非每帧清晰证实进食过程；否则写“猴子坐在路边”，不猜吃什么。不要写“男子”，写“戴头盔的人”。
字段：summary一句可见内容；people、animals、activity、landscape、uncertainties为短字符串数组；time_of_day="unknown"；segments数组最多2段，可为空。每段first_frame和last_frame是已给帧编号，last大于first；description只描述可见内容，范围只是静帧跨度，绝非完整动作边界或精剪点。不输出评分或keep/drop。
提供{count}张图片，源时间秒为{timestamps}。未知信息放待确认，不编造。'''

RESPONSE_SCHEMA = {'type':'object','additionalProperties':False,
 'properties':{'summary':{'type':'string','maxLength':120},
 **{k:{'type':'array','maxItems':4,'items':{'type':'string','maxLength':50}} for k in ['people','animals','activity','landscape','uncertainties']},
 'time_of_day':{'const':'unknown'},
 'segments':{'type':'array','maxItems':2,'items':{'type':'object','additionalProperties':False,
 'properties':{'first_frame':{'type':'integer','minimum':0,'maximum':5},'last_frame':{'type':'integer','minimum':1,'maximum':5},'description':{'type':'string','maxLength':80}},
 'required':['first_frame','last_frame','description']}}},
 'required':['summary','people','animals','activity','landscape','time_of_day','uncertainties','segments']}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(8 << 20), b''): h.update(block)
    return h.hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def rows(path):
    p = Path(path)
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def save(path, values):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix(p.suffix + '.tmp')
    temp.write_text(''.join(json.dumps(v, ensure_ascii=False) + '\n' for v in values))
    temp.replace(p)


def inside(path, root):
    p, r = Path(path).resolve(), Path(root).resolve()
    if r not in p.parents: raise ValueError('Path must be inside ' + str(r))
    return p


def fingerprint(path):
    st = Path(path).stat(); return f'{st.st_size}:{st.st_mtime_ns}'


def model_identity(path):
    path = Path(path).resolve()
    cfg = json.loads((path / 'config.json').read_text())
    if cfg.get('model_type') not in SUPPORTED_MODEL_TYPES or cfg.get('auto_map'):
        raise ValueError('Architecture has not been validated by this local adapter')
    weights = sorted(path.glob('*.safetensors'))
    if not weights or any(path.glob('*.py')) or any(path.glob('*.bin')):
        raise ValueError('Require safe local safetensors; no model Python/pickle files')
    return {'config_sha256': sha(path / 'config.json'),
            'weights': {p.name: fingerprint(p) for p in weights},
            'tokenizer_sha256': sha(path / 'tokenizer.json'),
            'processor_sha256': sha(path / 'preprocessor_config.json')}


def prepare(item, project, media_root, model_id, config, runtime):
    rel = item['relative_path']; source = (media_root / rel).resolve()
    if media_root not in source.parents: raise ValueError('Source escapes media root')
    actual = fingerprint(source)
    if actual != item['source_fingerprint']: raise ValueError('Stale source fingerprint: ' + rel)
    a, b = float(item['source_start']), float(item['source_end'])
    if not math.isfinite(a+b) or not 0 <= a < b <= float(item['source_duration']):
        raise ValueError('Invalid source window')
    frames = item['frames']
    if not 2 <= len(frames) <= config['max_frames']: raise ValueError('Invalid bounded frame count')
    stamps = [float(x['timestamp']) for x in frames]
    if stamps != sorted(set(stamps)) or not all(a <= t <= b for t in stamps):
        raise ValueError('Frame coverage is unordered/outside window')
    evidence = []
    for frame in frames:
        p = inside(project / frame['path'], project)
        if p.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp'}:
            raise ValueError('Models receive still images only')
        evidence.append({'path': str(p.relative_to(project)), 'timestamp': float(frame['timestamp']), 'sha256': sha(p)})
    provenance = {'source_fingerprint': actual, 'evidence': evidence, 'evidence_digest': digest(evidence),
                  'model_identity': model_id, 'configuration': config, 'runtime_versions': runtime,
                  'pipeline_version': PIPELINE_VERSION, 'prompt_version': PROMPT_VERSION,
                  'prompt_sha256': digest(PROMPT), 'response_schema_sha256': digest(RESPONSE_SCHEMA), 'pipeline_sha256': sha(__file__)}
    job_id = digest([rel, a, b])[:20]
    key = digest(provenance)
    return job_id, key, provenance


def validate_response(value, item):
    if not isinstance(value, dict) or set(value) != set(RESPONSE_SCHEMA['required']):
        raise ValueError('Unexpected/missing model JSON fields')
    if not isinstance(value['summary'], str) or not value['summary'].strip(): raise ValueError('Empty summary')
    if value['time_of_day'] != 'unknown': raise ValueError('Unsupported daypart claim')
    for k in ['people','animals','activity','landscape','uncertainties']:
        if not isinstance(value[k], list) or not all(isinstance(x,str) for x in value[k]): raise ValueError('Invalid ' + k)
    if not isinstance(value['segments'],list) or len(value['segments']) > 2: raise ValueError('Invalid segments')
    for s in value['segments']:
        if set(s) != {'first_frame','last_frame','description'}: raise ValueError('Invalid segment fields')
        a,b=s['first_frame'],s['last_frame']
        if type(a) is not int or type(b) is not int or not 0 <= a < b < len(item['frames']): raise ValueError('Unanchored segment')
        if not isinstance(s['description'],str) or not s['description'].strip(): raise ValueError('Empty segment description')
    return value


def parse_response(text, item):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n',1)[1].rsplit('```',1)[0].strip()
    value=validate_response(json.loads(text),item)
    merged=[]
    for segment in value['segments']:
        if merged and merged[-1]['description']==segment['description'] and segment['first_frame']<=merged[-1]['last_frame']:
            merged[-1]['last_frame']=max(merged[-1]['last_frame'],segment['last_frame'])
        else:merged.append(dict(segment))
    value['segments']=merged
    return value


def reusable(record, key):
    return bool(record and record.get('status') == 'complete' and record.get('cache_key') == key
                and isinstance(record.get('semantic'),dict) and record['semantic'].get('summary'))


def current_context(record, project, source_fingerprint):
    """Validate a saved local description before exposing it to a later reviewer."""
    if record.get('status') != 'complete' or record.get('source_fingerprint') != source_fingerprint:
        return None
    try:
        prov = record['provenance']
        if prov['pipeline_version'] != PIPELINE_VERSION or prov['prompt_sha256'] != digest(PROMPT) or prov['pipeline_sha256'] != sha(__file__):
            return None
        if record['cache_key'] != digest(prov): return None
        model = inside(Path(project) / record['model_dir'], project)
        if model_identity(model) != prov['model_identity']: return None
        for frame in prov['evidence']:
            if sha(inside(Path(project) / frame['path'],project)) != frame['sha256']: return None
        item = {'frames': prov['evidence']}
        validate_response(record['semantic'], item)
        return {'source_start':record['source_start'],'source_end':record['source_end'],
                'semantic':record['semantic'],'origin':'local_generated',
                'status':'complete','cache_key':record['cache_key'],
                'semantic_verification':'unverified','confidence':'low','input_mode':'timestamped_multi_image',
                'limits':'sampled still evidence; not human keep/drop or continuous playback'}
    except (KeyError, ValueError, TypeError, OSError):
        return None


def run_jobs(jobs, project, media_root, model_path, config, output, backend_factory, decisions, runtime=None, retry_failed=False):
    from decision_exclusions import ensure_no_rejected_candidates
    project,media_root,output=Path(project).resolve(),Path(media_root).resolve(),Path(output).resolve()
    inside(output,project)
    if media_root in output.parents or output==media_root: raise ValueError('Output inside source media')
    if not 1 <= len(jobs) <= 50: raise ValueError('Explicit bounded jobs required')
    ensure_no_rejected_candidates(jobs,decisions)
    identity=model_identity(model_path)
    records={x['job_id']:x for x in rows(output)}
    report={'input_jobs':len(jobs),'inferred':0,'reused':0,'failed':0,'failed_not_retried':0,
            'model_loaded':False,'model_load_seconds':0.0,'peak_mlx_bytes':0,'attempted_inferences':0,'inference_seconds':0.0,'source_fingerprint_checks':0,'completed_sources_verified_before_after':0}
    started=time.perf_counter();backend=None
    runtime=runtime or {}
    for item in jobs:
        job=digest([item['relative_path'],float(item['source_start']),float(item['source_end'])])[:20]
        old=records.get(job);attempts=int((old or {}).get('attempts',0))
        try:
            job,key,prov=prepare(item,project,media_root,identity,config,runtime)
            report['source_fingerprint_checks']+=1
            if reusable(old,key):
                validate_response(old['semantic'],item)
                report['reused']+=1;continue
            if old and old.get('status')=='failed' and old.get('cache_key')==key and not retry_failed:
                report['failed_not_retried']+=1;continue
            record={'schema_version':2,'job_id':job,'relative_path':item['relative_path'],
                    'source_start':item['source_start'],'source_end':item['source_end'],
                    'source_fingerprint':prov['source_fingerprint'],'source_fps':item.get('source_fps'),
                    'cache_key':key,'provenance':prov,'origin':'local_generated',
                    'semantic_verification':'unverified','confidence':'low','input_mode':'timestamped_multi_image',
                    'status':'running','attempts':attempts+1,'updated_at':time.time(),
                    'model_dir':str(Path(model_path).resolve().relative_to(project))}
            records[job]=record;save(output,records.values())
            if backend is None:
                load_started=time.perf_counter()
                backend=backend_factory();report['model_loaded']=True
                report['model_load_seconds']+=time.perf_counter()-load_started
            start=time.perf_counter()
            report['attempted_inferences']+=1
            text,metrics=backend(item, project, config)
            record.update(raw_response=text,metrics=metrics,inference_seconds=time.perf_counter()-start)
            report['peak_mlx_bytes']=max(report['peak_mlx_bytes'],metrics.get('mlx_peak_bytes',0))
            report['inference_seconds']+=record['inference_seconds']
            semantic=parse_response(text,item)
            if fingerprint(media_root/item['relative_path'])!=prov['source_fingerprint']:raise ValueError('Source changed during inference')
            # Model/frames must not drift while inference is running.
            _,after_key,_=prepare(item,project,media_root,model_identity(model_path),config,runtime)
            if after_key!=key:raise ValueError('Evidence/model changed during inference')
            record.pop('error',None)
            record.update(status='complete',semantic=semantic,metrics=metrics,inference_seconds=time.perf_counter()-start)
            report['inferred']+=1;report['completed_sources_verified_before_after']+=1
        except Exception as exc:
            record=records.get(job,{})
            record.update(job_id=job,relative_path=item['relative_path'],status='failed',error=str(exc),attempts=attempts+1,updated_at=time.time())
            records[job]=record;report['failed']+=1
        save(output,records.values())
        print(json.dumps({'source':item['relative_path'],'status':records[job]['status'],'error':records[job].get('error')}),flush=True)
    report.update(elapsed_seconds=time.perf_counter()-started,peak_process_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return list(records.values()),report


def candidates(records, jobs):
    by_id={digest([x['relative_path'],float(x['source_start']),float(x['source_end'])])[:20]:x for x in jobs}
    result=[]
    for rec in records:
        if rec.get('status')!='complete' or rec['job_id'] not in by_id:continue
        item=by_id[rec['job_id']]
        for i,s in enumerate(rec['semantic']['segments']):
            result.append({'relative_path':rec['relative_path'],'source_fingerprint':rec['source_fingerprint'],
                           'segment_id':f"local-{rec['job_id']}-{i}",'type':'video',
                           'source_start':item['frames'][s['first_frame']]['timestamp'],
                           'source_end':item['frames'][s['last_frame']]['timestamp'],
                           'role':s['description'],'reason':rec['semantic']['summary'],
                           'preview_speed':1,'audio_strategy':'review_ambience',
                           'selection_status':'description_only',
                           'semantic_verification':'unverified','confidence':'low','input_mode':'timestamped_multi_image',
                           'needs_motion_evidence':True})
    return result


class MLXBackend:
    def __init__(self, model_dir):
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
        import mlx.core as mx
        from mlx_vlm import load
        self.mx=mx
        mx.set_memory_limit(8 << 30);mx.set_cache_limit(256 << 20)
        self.model,self.processor=load(str(Path(model_dir).resolve()),trust_remote_code=False,local_files_only=True)

    def __call__(self,item,project,config):
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template
        stamps=[x['timestamp'] for x in item['frames']]
        prompt=PROMPT.format(timestamps=stamps,count=len(stamps))
        formatted=apply_chat_template(self.processor,self.model.config,prompt,num_images=len(stamps),enable_thinking=False)
        from mlx_vlm.structured import build_json_schema_logits_processor
        schema=json.loads(json.dumps(RESPONSE_SCHEMA))
        # Constrain each pair to valid supplied-frame indices, not a generic 0..5.
        schema['properties']['segments']['items']={'anyOf':[
            {'type':'object','additionalProperties':False,
             'properties':{'first_frame':{'const':a},'last_frame':{'const':b},
                           'description':{'type':'string','maxLength':80}},
             'required':['first_frame','last_frame','description']}
            for a in range(len(stamps)) for b in range(a+1,len(stamps))]}
        grammar=build_json_schema_logits_processor(self.processor.tokenizer,schema)
        result=generate(self.model,self.processor,formatted,
                        image=[str(project/x['path']) for x in item['frames']],
                        max_tokens=config['max_tokens'],temperature=0.0,verbose=False,logits_processors=[grammar],repetition_penalty=1.1)
        self.mx.clear_cache()
        return result.text,{'mlx_peak_bytes':self.mx.get_peak_memory(),'generation_tokens':result.generation_tokens}


BACKENDS = {"mlx": MLXBackend}

def main():
    entry_started=time.perf_counter()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',type=Path,required=True);p.add_argument('--evidence',type=Path,required=True)
    p.add_argument('--model',type=Path,required=True);p.add_argument('--output',type=Path)
    p.add_argument('--decisions',type=Path,nargs='*',default=[]);p.add_argument('--max-tokens',type=int,default=500)
    p.add_argument('--retry-failed',action='store_true')
    p.add_argument('--backend',choices=sorted(BACKENDS),default='mlx')
    a=p.parse_args()
    from common import read_project, project_lock
    project=read_project(a.project);root=Path(project['project_dir'])
    inside(a.evidence,root);inside(a.model,root)
    output=a.output or root/'analysis/local-content-index.jsonl'
    from decision_exclusions import decision_files
    decision_paths=sorted(set(a.decisions)|set(decision_files(root)))
    if any((root/'analysis/decisions').glob('*export*.json')) and not decision_paths:
        raise ValueError('Import prior human exports before local inference')
    config={'max_tokens':a.max_tokens,'max_frames':6,'temperature':0.0,'backend':a.backend}
    versions={n:importlib.metadata.version(n) for n in ['mlx','mlx-vlm','transformers']}
    jobs=rows(a.evidence)
    # Retry flag controls scheduling, not semantic configuration identity.
    with project_lock(root/'analysis/.local-content.lock'):
        result,report=run_jobs(jobs,root,Path(project['media_root']),a.model,config,output,lambda:BACKENDS[a.backend](a.model),decision_paths,versions,retry_failed=a.retry_failed)
        items=candidates(result,jobs)
        from decision_exclusions import ensure_no_rejected_candidates
        ensure_no_rejected_candidates(items,decision_paths)
        proposal=Path(output).with_suffix('.candidates.json')
        proposal.write_text(json.dumps({'items':items,'status':'provisional_descriptions_only'},ensure_ascii=False,indent=2))
        report.update(entry_elapsed_seconds=time.perf_counter()-entry_started,
                      timing_scope='entry excludes Python startup/imports; loop includes model load plus inference; inference includes preprocessing/prefill/decode',
                      input_mode='timestamped_multi_image',
                      model_dir=str(a.model.resolve().relative_to(root)),runtime=versions,decision_inputs=[str(x.relative_to(root)) for x in decision_paths],candidates=len(items))
        Path(output).with_suffix('.run.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if report['failed'] or report['failed_not_retried']:raise SystemExit(1)


if __name__=='__main__':main()
