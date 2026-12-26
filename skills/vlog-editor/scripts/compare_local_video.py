"""Controlled local Qwen multi-image/native-video comparison, never GUI playback."""
import argparse,json,os,time,resource,importlib.metadata
from pathlib import Path
from common import read_project,project_lock
from local_content_index import rows,save,inside,sha,digest,model_identity,fingerprint,PROMPT,RESPONSE_SCHEMA,parse_response
from decision_exclusions import decision_files, ensure_no_rejected_candidates

EXPERIMENT_VERSION=2
# Same neutral task wording for every branch; changed framing/evidence requires a new 2B baseline.
TASK_PROMPT=PROMPT.replace('只检查按时间排列的静态图片，不是观看视频。','仅检查提供的有界画面样本，不能推断窗口外事件。')

def identity(job,root,media,model,mode):
 source=(media/job['relative_path']).resolve()
 if media not in source.parents or fingerprint(source)!=job['source_fingerprint']:raise ValueError('Stale/escaping source')
 clip=inside(root/job['video_path'],root)
 if sha(clip)!=job['video_sha256']:raise ValueError('Changed comparison clip')
 if len(job['frames'])!=6:raise ValueError('Need exactly six aligned frames')
 for f in job['frames']:
  if sha(inside(root/f['path'],root))!=f['sha256']:raise ValueError('Changed still')
 model_id=model_identity(model)
 video_config=Path(model)/'video_preprocessor_config.json'
 model_id['video_processor_sha256']=sha(video_config) if video_config.exists() else None
 prov={'source_fingerprint':job['source_fingerprint'],'clip_sha256':job['video_sha256'],'frames':job['frames'],'video_metadata':job['video_metadata'],'model':model_id,'mode':mode,'prompt_sha256':digest(TASK_PROMPT),'schema_sha256':digest(RESPONSE_SCHEMA),'script_sha256':sha(__file__),'experiment_version':EXPERIMENT_VERSION,'settings':{'max_tokens':700,'temperature':0,'repetition_penalty':1.1,'nframes':6,'source_resolution':[768,432],'processed_resolution':[768,448],'enable_thinking':False,'memory_limit_bytes':7<<30,'cache_limit_bytes':128<<20},'runtime':{n:importlib.metadata.version(n) for n in ['mlx','mlx-vlm','transformers','opencv-python']}}
 return digest(prov),prov

def run(args):
 started=time.perf_counter();data=read_project(args.project);root=Path(data['project_dir']);media=Path(data['media_root']);model=inside(args.model,root);out=inside(args.output,root)
 experiments=root/'analysis/local-video-compare'
 if experiments not in out.parents:raise ValueError('Experimental outputs only')
 jobs=rows(inside(args.evidence,root))[:args.limit]
 if not 1<=len(jobs)<=5:raise ValueError('Five source limit')
 decisions=list(decision_files(root));ensure_no_rejected_candidates(jobs,decisions)
 existing={x['relative_path']:x for x in rows(out)};model_obj=processor=mx=None
 report={'mode':args.mode,'model_dir':str(model.relative_to(root)),'input_jobs':len(jobs),'inferred':0,'reused':0,'failed':0,'model_load_seconds':0.,'preprocess_seconds':0.,'generation_seconds':0.,'video_decode_seconds':0.,'peak_mlx_bytes':0,'model_loaded':False}
 for job in jobs:
  name=job['relative_path'];record=None
  try:
   key,prov=identity(job,root,media,model,args.mode);old=existing.get(name)
   if old and old.get('status')=='complete' and old.get('cache_key')==key:
    parse_response(old['raw_response'],job);report['reused']+=1;continue
   if old and old.get('status')=='failed' and old.get('cache_key')==key and not args.retry_failed:
    report['failed']+=1;continue
   record={'relative_path':name,'source_start':job['source_start'],'source_end':job['source_end'],'source_fingerprint':job['source_fingerprint'],'status':'running','cache_key':key,'provenance':prov,'mode':args.mode,'semantic_verification':'unverified','confidence':'low'}
   existing[name]=record;save(out,existing.values())
   if model_obj is None:
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    import mlx.core as mx
    from mlx_vlm import load
    begin=time.perf_counter();mx.set_memory_limit(7<<30);mx.set_cache_limit(128<<20)
    model_obj,processor=load(str(model),trust_remote_code=False,local_files_only=True)
    report['model_load_seconds']=time.perf_counter()-begin;report['model_loaded']=True
    processor.video_processor.min_pixels=0;processor.video_processor.max_pixels=6*768*448
    processor.video_processor.min_frames=6;processor.video_processor.max_frames=6
   from mlx_vlm.prompt_utils import apply_chat_template
   from mlx_vlm.utils import prepare_inputs,should_add_special_tokens
   from mlx_vlm.structured import build_json_schema_logits_processor
   from mlx_vlm import generate
   import mlx_vlm.utils as utils
   from PIL import Image
   import numpy as np
   relative_times=[x['clip_timestamp'] for x in job['frames']]
   prompt=TASK_PROMPT.format(timestamps=relative_times,count=6)+f"窗口源偏移为{job['source_start']:.6f}秒；所列时间均相对于窗口。"
   template_kwargs={'video':str(root/job['video_path'])} if args.mode=='native' else {'num_images':6}
   formatted=apply_chat_template(processor,model_obj.config,prompt,enable_thinking=False,**template_kwargs)
   decoded=[];original_loader=utils.load_video
   def checked_loader(path,*a,**kw):
    tic=time.perf_counter();arr,meta=original_loader(path,*a,**kw);seconds=time.perf_counter()-tic
    if meta.frames_indices!=job['video_metadata']['frames_indices'] or list(arr.shape)!=[6,3,432,768]:raise ValueError('Video decoding drift')
    for i,f in enumerate(job['frames']):
     expected=np.asarray(Image.open(root/f['path']).convert('RGB')).transpose(2,0,1)
     if not np.array_equal(arr[i],expected):raise ValueError('Video and multi-image pixels differ')
    decoded.append({'seconds':seconds,'shape':list(arr.shape),'metadata':vars(meta),'pixel_sha256':__import__('hashlib').sha256(arr.tobytes()).hexdigest()})
    return arr,meta
   begin=time.perf_counter();utils.load_video=checked_loader
   try:
    inputs=prepare_inputs(processor,prompts=formatted,images=[str(root/f['path']) for f in job['frames']] if args.mode=='multi' else None,videos=[str(root/job['video_path'])] if args.mode=='native' else None,image_token_index=model_obj.config.image_token_index,add_special_tokens=should_add_special_tokens(model_obj.config.model_type,processor),nframes=6,min_frames=6,max_frames=6,resized_height=448,resized_width=768)
   finally:utils.load_video=original_loader
   mx.eval(*[v for v in inputs.values() if isinstance(v,mx.array)])
   preprocess=time.perf_counter()-begin
   visual_key='pixel_values_videos' if args.mode=='native' else 'pixel_values';grid_key='video_grid_thw' if args.mode=='native' else 'image_grid_thw'
   grid=inputs[grid_key].tolist();pixels=inputs[visual_key]
   if args.mode=='native' and (grid!=[[3,28,48]] or not decoded):raise ValueError('No actual native temporal grid')
   if args.mode=='multi' and grid!=[[1,28,48]]*6:raise ValueError('Unaligned spatial image grid')
   token_id=model_obj.config.video_token_index if args.mode=='native' else model_obj.config.image_token_index
   token_count=int((inputs['input_ids']==token_id).sum().item())
   if token_count<=0 or float(mx.max(mx.abs(pixels)).item())==0:raise ValueError('Missing visual content')
   decoded_prompt=processor.tokenizer.decode(inputs['input_ids'][0].tolist(),skip_special_tokens=False)
   import re
   markers=re.findall(r'<[0-9.]+ seconds>',decoded_prompt)
   if args.mode=='native' and len(markers)!=3:raise ValueError('Missing temporal markers')
   schema=json.loads(json.dumps(RESPONSE_SCHEMA));schema['properties']['segments']['items']={'anyOf':[{'type':'object','additionalProperties':False,'properties':{'first_frame':{'const':a},'last_frame':{'const':b},'description':{'type':'string','maxLength':80}},'required':['first_frame','last_frame','description']} for a in range(6) for b in range(a+1,6)]}
   grammar=build_json_schema_logits_processor(processor.tokenizer,schema)
   vision_calls=[];vision_cls=type(model_obj.vision_tower);original_vision_call=vision_cls.__call__
   def vision_hook(obj,*a,**kw):
    result=original_vision_call(obj,*a,**kw);mx.eval(result[0]);vision_calls.append({'pixels_shape':list(a[0].shape),'grid':a[1].tolist(),'features_shape':list(result[0].shape)});return result
   prepared=dict(inputs);prepared['mask']=prepared.pop('attention_mask',None)
   begin=time.perf_counter();vision_cls.__call__=vision_hook
   try:answer=generate(model_obj,processor,formatted,**prepared,max_tokens=700,temperature=0.,repetition_penalty=1.1,logits_processors=[grammar],verbose=False)
   finally:vision_cls.__call__=original_vision_call
   generation=time.perf_counter()-begin
   record.update(raw_response=answer.text,metrics={'preprocess_seconds':preprocess,'generation_seconds':generation,'video_decode_seconds':sum(x['seconds'] for x in decoded),'decode_evidence':decoded,'visual_input_key':visual_key,'grid_key':grid_key,'grid':grid,'pixels_shape':list(pixels.shape),'visual_token_count':token_count,'temporal_markers':markers,'vision_calls':vision_calls,'generation_tokens':answer.generation_tokens,'mlx_peak_bytes':mx.get_peak_memory()})
   if not vision_calls or vision_calls[0]['grid']!=grid:raise ValueError('Actual vision forward not established')
   semantic=parse_response(answer.text,job)
   if identity(job,root,media,model,args.mode)[0]!=key:raise ValueError('Inputs changed during model call')
   record.update(status='complete',semantic=semantic);report['inferred']+=1
   report['preprocess_seconds']+=preprocess;report['generation_seconds']+=generation;report['video_decode_seconds']+=record['metrics']['video_decode_seconds'];report['peak_mlx_bytes']=max(report['peak_mlx_bytes'],record['metrics']['mlx_peak_bytes']);mx.clear_cache()
  except Exception as e:
   record=record or {'relative_path':name};record.update(status='failed',error=str(e),semantic_verification='unverified',confidence='low');existing[name]=record;report['failed']+=1
  save(out,existing.values());print(json.dumps({'source':name,'status':existing[name]['status'],'error':existing[name].get('error')},ensure_ascii=False),flush=True)
 report.update(entry_seconds=time.perf_counter()-started,peak_process_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,timing_scope='entry excludes Python startup/imports; preprocess includes decode/PIL/tensor preparation+evaluation; generation includes vision forward/prefill/decode; video_decode is subset of preprocess',json_valid_completed=sum(x.get('status')=='complete' for x in existing.values()))
 out.with_suffix('.run.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
 if report['failed']:raise SystemExit(1)

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,required=True);p.add_argument('--evidence',type=Path,required=True);p.add_argument('--model',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['multi','native'],required=True);p.add_argument('--limit',type=int,default=5);p.add_argument('--retry-failed',action='store_true');args=p.parse_args()
 with project_lock(args.project/'analysis/.video-comparison.lock'):run(args)
if __name__=='__main__':main()
