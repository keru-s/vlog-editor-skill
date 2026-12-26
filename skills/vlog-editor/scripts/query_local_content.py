"""Text-only content lookup with identity and prior-drop checks; no vectors/model calls."""
import argparse
import json
from pathlib import Path

from common import read_project
from decision_exclusions import decision_files, conflicts_with_drop, load_items, rejected_ranges
from local_content_index import current_context, fingerprint, rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',type=Path,required=True)
    p.add_argument('--query',required=True,help='Comma-separated literal terms, e.g. 猴子,森林')
    p.add_argument('--decisions',type=Path,nargs='*',default=[])
    a=p.parse_args();data=read_project(a.project)
    project=Path(data['project_dir']);media=Path(data['media_root'])
    paths=sorted(set(a.decisions)|set(decision_files(project)))
    drops=rejected_ranges([x for path in paths for x in load_items(path)])
    terms=[x.strip().casefold() for x in a.query.split(',') if x.strip()]
    if not terms:raise ValueError('Provide at least one term')
    matches=[];invalid=0
    for row in rows(project/'analysis/local-content-index.jsonl'):
        try:
            source=(media/row['relative_path']).resolve()
            if media not in source.parents:raise ValueError('Source path escapes media root')
            context=current_context(row,project,fingerprint(source))
        except (OSError,KeyError,ValueError):context=None
        if context is None:invalid+=1;continue
        if conflicts_with_drop(row,drops):continue
        text=json.dumps(context['semantic'],ensure_ascii=False).casefold()
        hits=[t for t in terms if t in text]
        if hits:
            matches.append({'relative_path':row['relative_path'],'source_start':row['source_start'],
                            'source_end':row['source_end'],'summary':context['semantic']['summary'],
                            'matched_terms':hits,'uncertainties':context['semantic']['uncertainties'],
                            'selection_status':'description_only','semantic_verification':context['semantic_verification'],
                            'confidence':context['confidence'],'input_mode':context['input_mode'],
                            'needs_motion_evidence':True})
    matches.sort(key=lambda x:(-len(x['matched_terms']),x['relative_path'],x['source_start']))
    print(json.dumps({'query':terms,'matches':matches,'invalid_or_incomplete_records':invalid,
                      'limits':'Literal text lookup, not semantic-vector similarity or final curation'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
