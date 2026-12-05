"""Execute frozen independent cases; initial output must precede implementation edits."""
import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path
from voiceguard.engine import Engine
from voiceguard.ingest import loads, IngestError
from voiceguard.batch import run_batch

ROOT = Path(__file__).resolve().parents[1]

def run(out, phase):
    path = ROOT / 'data/evaluation/independent_v1.jsonl'
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == path.with_suffix('.sha256').read_text().strip(), 'Frozen dataset changed'
    engine = Engine()
    results = []
    for line in path.read_text(encoding='utf-8').splitlines():
        c = json.loads(line)
        if 'sequence' in c:
            sequence_results = []
            run_batch(c['sequence'], engine=engine, on_result=lambda r,o: sequence_results.append(r))
            result = sequence_results[-1]
        else:
            try:
                payload = loads(c['raw']) if 'raw' in c else c['payload']
            except IngestError as exc:
                payload = exc
            result = engine.audit(payload)
        body = result.model_dump(mode='json')
        leaks = [x for x in c.get('private_tokens', []) if x in json.dumps(body, ensure_ascii=False)]
        results.append({'id':c['id'], 'category':c['category'], 'expected':c['expected'],
                        'actual':result.decision.value, 'exact':result.decision.value == c['expected'],
                        'privacy_leaks':leaks, 'result':body})
    counts = Counter((r['expected'],r['actual']) for r in results)
    tp = sum(v for (e,a),v in counts.items() if e != 'PASS' and a != 'PASS')
    fp = sum(v for (e,a),v in counts.items() if e == 'PASS' and a != 'PASS')
    fn = sum(v for (e,a),v in counts.items() if e != 'PASS' and a == 'PASS')
    p = tp/(tp+fp) if tp+fp else 0
    r = tp/(tp+fn) if tp+fn else 0
    report = {'phase':phase,'dataset_sha256':digest,'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              'detector_version':engine.detector_version,'policy_version':engine.registry.version,
              'total':len(results),'exact_matches':sum(r['exact'] for r in results),
              'false_pass':fn,'false_flags':fp,'privacy_leaks':sum(bool(r['privacy_leaks']) for r in results),
              'flagged_precision':p,'flagged_recall':r,'flagged_f1':2*p*r/(p+r) if p+r else 0,
              'confusion':{f'{e}->{a}':v for (e,a),v in sorted(counts.items())}, 'results':results}
    dest = ROOT / out
    if dest.exists():
        raise SystemExit('Refusing to overwrite evidence')
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'results'}))
    for row in results:
        if not row['exact'] or row['privacy_leaks']:
            print(row['id'],row['category'],row['expected'],row['actual'],'leaks',row['privacy_leaks'])

if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--out',required=True)
    p.add_argument('--phase',choices=['initial-independent','regression'],required=True)
    a=p.parse_args()
    run(a.out,a.phase)
