"""Convert official local Qwen3-VL safetensors to MLX, without remote code."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import resource
import time


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',type=Path,required=True)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    from common import read_project
    from local_content_index import inside, sha
    project=read_project(a.project);root=Path(project['project_dir']);media=Path(project['media_root'])
    source=inside(a.input,root);output=inside(a.output,root)
    if source==output or source==media or media in source.parents or media in output.parents:
        raise ValueError('Conversion must use separate project-local model directories')
    receipt=json.loads((source/'download-receipt.json').read_text())
    if receipt['repo'] not in {'Qwen/Qwen3-VL-2B-Instruct','Qwen/Qwen3.5-2B','Qwen/Qwen3.5-4B'}:raise ValueError('Unsupported source receipt')
    for item in receipt['files']:
        if sha(source/item['Path'])!=item['Sha256']:raise ValueError('Source model checksum changed')
    if output.exists():raise FileExistsError('Refusing to overwrite converted model')
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    import mlx.core as mx
    from mlx_vlm.convert import convert
    mx.set_memory_limit(8 << 30);mx.set_cache_limit(256 << 20)
    start=time.perf_counter()
    convert(str(source),str(output),quantize=True,q_bits=4,q_group_size=64,trust_remote_code=False)
    report={'source_receipt_sha256':sha(source/'download-receipt.json'),
            'trust_remote_code':False,'bits':4,'group_size':64,
            'mlx_vlm':importlib.metadata.version('mlx-vlm'),
            'elapsed_seconds':time.perf_counter()-start,'peak_mlx_bytes':mx.get_peak_memory(),
            'peak_process_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'output_bytes':sum(p.stat().st_size for p in output.glob('*') if p.is_file())}
    (output/'conversion-receipt.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report))


if __name__=='__main__':main()
