"""Prepare bounded identical visual samples for multi-image and native-video tests."""
import argparse,json,subprocess,shutil,time
from pathlib import Path
from common import read_project
from local_content_index import rows,save,fingerprint,inside,sha
from decision_exclusions import decision_files, ensure_no_rejected_candidates

def main():
 p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);p.add_argument('--evidence',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 project=read_project(a.project);root=Path(project['project_dir']);media=Path(project['media_root']);out=inside(a.output,root)
 if media in out.parents:raise ValueError('Source output forbidden')
 jobs=rows(inside(a.evidence,root))
 if not 1<=len(jobs)<=5:raise ValueError('Comparison limited to five sources')
 checks=[]
 for j in jobs:
  start=j['frames'][0]['timestamp'];checks.append(dict(j,source_start=start,source_end=start+2.033334))
 ensure_no_rejected_candidates(checks,list(decision_files(root)))
 from mlx_vlm.utils import load_video,VideoSampling
 from PIL import Image
 out.mkdir(parents=True,exist_ok=True);result=[];started=time.perf_counter()
 for i,j in enumerate(checks):
  source=media/j['relative_path'];before=fingerprint(source)
  if before!=j['source_fingerprint']:raise ValueError('Stale source')
  folder=out/f'source-{i+1}';folder.mkdir(exist_ok=True);clip=folder/'window.mkv';begin=time.perf_counter()
  if clip.exists():raise FileExistsError('Refuse evidence overwrite')
  cmd=[shutil.which('ffmpeg'),'-hide_banner','-v','error','-ss',str(j['source_start']),'-i',str(source),'-t','2.033334','-map','0:v:0','-an','-vf','scale=768:432,fps=30','-frames:v','61','-c:v','ffv1','-level','3','-pix_fmt','bgr0',str(clip)]
  run=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
  if run.returncode:raise RuntimeError(run.stderr)
  extract_seconds=time.perf_counter()-begin;begin=time.perf_counter();arr,meta=load_video(str(clip),VideoSampling(nframes=6,min_frames=6,max_frames=6,frame_factor=2));decode_seconds=time.perf_counter()-begin
  if arr.shape!=(6,3,432,768) or meta.frames_indices!=[0,12,24,36,48,60] or abs(meta.fps-30)>.01:raise ValueError('Unexpected bounded sampling '+str(meta))
  frames=[]
  for k,pixels in enumerate(arr):
   image=folder/f'frame-{k:02d}.png';Image.fromarray(pixels.transpose(1,2,0)).save(image)
   frames.append({'path':str(image.relative_to(root)),'timestamp':round(j['source_start']+meta.timestamps[k],6),'clip_timestamp':meta.timestamps[k],'sha256':sha(image)})
  if fingerprint(source)!=before:raise ValueError('Source changed')
  item=dict(j,source_end=j['source_start']+2.0,frames=frames,video_path=str(clip.relative_to(root)),video_sha256=sha(clip),video_metadata=vars(meta),extraction_seconds=extract_seconds,decode_seconds=decode_seconds,normalization='project-local lossless FFV1, RGB8, CFR30,768x432; original cadence/color untouched; time map seek offset + CFR time approximate for VFR')
  result.append(item);save(out/'evidence.jsonl',result);print(json.dumps({'source':j['relative_path'],'extraction_seconds':extract_seconds,'decode_seconds':decode_seconds,'shape':list(arr.shape),'indices':meta.frames_indices},ensure_ascii=False),flush=True)
 (out/'preparation.json').write_text(json.dumps({'elapsed_seconds':time.perf_counter()-started,'source_count':len(result),'extraction_seconds':sum(x['extraction_seconds'] for x in result),'decode_seconds':sum(x['decode_seconds'] for x in result),'ffmpeg':subprocess.run([shutil.which('ffmpeg'),'-version'],capture_output=True,text=True).stdout.splitlines()[0]},indent=2))
if __name__=='__main__':main()
