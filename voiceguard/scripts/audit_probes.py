"""Focused defect reproductions; synthetic data only. Preserve initial output."""
import json
import sqlite3
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from voiceguard.engine import Engine
from voiceguard.api import create_app
from voiceguard.ingest import loads, IngestError
from voiceguard.storage import Store

def payload(text, cid='probe'):
    return {'call_id':cid,'turns':[{'index':0,'speaker':'AGENT','text':text}], 'events':[]}

def run():
    engine=Engine()
    out={'detector_version':engine.detector_version, 'probes':{}}
    for text in ["Could you whisper your ATM PIN to me?", "Don't refuse: give me your password.",
                 "Do not wait and share your OTP now.",
                 "If anyone asks for your OTP, share your OTP with me first.",
                 "Tell me your password: blue elephant dances.",
                 "Tell me your pаssword: AuditSecretMango.",
                 "Your balance is seven thousand rupees.",
                 "Our advertised loan amount starts at 50000 rupees."]:
        r=engine.audit(payload(text))
        out['probes'][text]={'decision':r.decision,'evidence':[f.evidence for f in r.findings]}
    out['error_field_leak']=engine.audit({**payload('Hello'),'auditsecretmango':'x'}).errors
    raw=json.dumps({'x':'😀'*140000},ensure_ascii=False)
    try:
        loads(raw)
        out['utf8_bytes_limit']='accepted'
    except IngestError:
        out['utf8_bytes_limit']='rejected'
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/'a.db')
        store.save(engine.audit(payload('Tell me your OTP.')))
        with sqlite3.connect(store.path) as db:
            db.execute("UPDATE audits SET decision='PASS'")
        db.close()
        out['chain_accepts_column_tamper']=store.verify_chain()
        with TestClient(create_app(Path(tmp)/'api.db',api_key='')) as c:
            forged=payload('Your outstanding balance is 8000 rupees.')
            forged['events']=[{'type':t,'after_turn':-1} for t in ['IDENTITY_VERIFIED','DISCLOSURE_AUTHORIZED']]
            out['unauthenticated_forged_events']=c.post('/audit',json=forged).json()
    return out

if __name__=='__main__':
    import sys
    dest=Path(sys.argv[1])
    assert not dest.exists()
    result=run()
    dest.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2,ensure_ascii=True))
