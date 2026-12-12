"""Offline acquisition and audit tools; never imported by the calendar runtime.

Import manually obtained official documents. Original bytes and restricted data
remain under artifacts/, outside the wheel. No importer upgrades verification.
"""
from __future__ import annotations
import argparse
from datetime import datetime,date
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse


def _ensure_repo_src() -> None:
    if importlib.util.find_spec("commodex") is None:
        src = Path(__file__).resolve().parents[2] / "src"
        if (src / "commodex").is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))


_ensure_repo_src()


def _timestamp(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.utcoffset() is None:raise ValueError('Acquisition timestamps require an explicit offset.')
    return result.isoformat()


def capture(path,*,source_id,source_url,retrieved_at,published_at=None,redistribution_status='unknown',output_root=Path('artifacts/calendar-reference')):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',source_id):raise ValueError('Unsafe source identity.')
    if urlparse(source_url).scheme!='https' or not urlparse(source_url).hostname:raise ValueError('Use an explicit HTTPS source reference.')
    if redistribution_status not in ('unknown','permitted','restricted'):raise ValueError('Unknown redistribution status.')
    path=Path(path)
    if path.stat().st_size>50_000_000:raise ValueError('Raw source exceeds the acquisition size bound.')
    payload=path.read_bytes();checksum=sha256(payload).hexdigest()
    if len(payload)>50_000_000:raise ValueError('Raw source exceeds the acquisition size bound.')
    precision='unknown'
    if published_at is not None:
        if len(published_at)==10:date.fromisoformat(published_at);precision='date'
        else:published_at=_timestamp(published_at);precision='instant'
    record={'schema_version':'1.0','source_id':source_id,'source_url':source_url,'source_document_hash':checksum,
        'source_published_at':published_at,'publication_precision':precision,'retrieved_at':_timestamp(retrieved_at),
        'verification_status':'unverified','redistribution_status':redistribution_status}
    folder=Path(output_root)/'raw'/source_id;folder.mkdir(parents=True,exist_ok=True)
    destination=folder/(checksum+path.suffix.lower())
    if destination.exists() and destination.read_bytes()!=payload:raise ValueError('Source checksum collision or corrupted archive.')
    destination.write_bytes(payload)
    metadata=json.dumps(record,indent=2)+'\n'
    # A second retrieval of identical source bytes must retain the first audit
    # record. Content-address each retrieval separately from the raw source.
    metadata_id=sha256(metadata.encode('utf-8')).hexdigest()
    (folder/(metadata_id+'.metadata.json')).write_text(metadata,encoding='utf-8')
    return record


def _read_json(path):
    path=Path(path)
    if path.stat().st_size>50_000_000:raise ValueError('Reference input exceeds the size bound.')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON key: '+key)
            result[key]=value
        return result
    def nonfinite(value):raise ValueError('Nonfinite reference values are forbidden.')
    try:return json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique,parse_constant=nonfinite)
    except RecursionError as exc:raise ValueError('Reference JSON nesting limit exceeded.') from exc


def normalize(path):
    from commodex.core.calendar.reference import load_reference_records,ReferenceLedger
    from commodex.core.calendar.serialisation import dumps
    records=load_reference_records(json.dumps(_read_json(path),ensure_ascii=False,allow_nan=False))
    ledger=ReferenceLedger(records)
    return dumps(ledger)


def verify(actual,expected,*,reviewer,reviewed_at):
    """Record field comparisons, not authority or ownership of the underlying data."""
    if not reviewer.strip():raise ValueError('Verification needs an explicit reviewer identity.')
    a=_read_json(actual);b=_read_json(expected)
    if not isinstance(a.get('records'),list) or not isinstance(b.get('cases'),list) or not b['cases']:
        raise ValueError('Verification needs actual records and nonempty independent cases.')
    by_id={}
    for row in a['records']:
        key=row['record_id']
        if type(key) is not str or not key or key in by_id:raise ValueError('Actual record IDs must be nonempty and unique.')
        by_id[key]=row
    seen=set()
    mismatches=[]
    for case in b['cases']:
        key=case['record_id'];row=by_id.get(key)
        if key in seen or not isinstance(case.get('expected'),dict) or not case['expected']:
            raise ValueError('Verification cases must be unique with explicit expected fields.')
        seen.add(key)
        for field,value in case['expected'].items():
            if row is None or row.get(field)!=value:mismatches.append({'record_id':key,'field':field,'expected':value,'actual':None if row is None else row.get(field)})
    source=b.get('source',{}).get('url','')
    evidence=(b.get('independent_expected_values') is True and urlparse(source).scheme=='https' and bool(urlparse(source).hostname))
    return {'schema_version':'1.0','reviewer':reviewer,'reviewed_at':_timestamp(reviewed_at),
        'actual_hash':sha256(Path(actual).read_bytes()).hexdigest(),'independent_fixture_hash':sha256(Path(expected).read_bytes()).hexdigest(),
        'matches':not mismatches,'discrepancies':mismatches,'verification_status':'source_checked' if not mismatches and evidence else 'conflicting' if mismatches else 'unverified'}


def main(source_id=None,action='import',adapter=None):
    parser=argparse.ArgumentParser(description=__doc__)
    if action=='import':
        parser.add_argument('input');parser.add_argument('--source-id',default=source_id,required=source_id is None)
        parser.add_argument('--source-url',required=True);parser.add_argument('--retrieved-at',required=True)
        parser.add_argument('--published-at');parser.add_argument('--output-root',default='artifacts/calendar-reference')
        parser.add_argument('--redistribution-status',choices=('unknown','permitted','restricted'),default='unknown')
        if adapter=='mic':parser.add_argument('--normalised-output')
        args=parser.parse_args();result=capture(args.input,source_id=args.source_id,source_url=args.source_url,retrieved_at=args.retrieved_at,
            published_at=args.published_at,redistribution_status=args.redistribution_status,output_root=args.output_root)
        if adapter=='mic' and args.normalised_output:
            from commodex.core.calendar.exchanges.identifiers import import_mic_catalogue
            from commodex.core.calendar.exchanges.types import ReferenceMetadata
            from commodex.core.calendar.types import UTCTimestamp
            from commodex.core.calendar.serialisation import dumps
            metadata=ReferenceMetadata(result['source_id'],source_url=result['source_url'],source_content_hash=result['source_document_hash'],
                published_at=UTCTimestamp.from_iso(result['source_published_at']) if result['publication_precision']=='instant' else None,
                retrieved_at=UTCTimestamp.from_iso(result['retrieved_at']))
            rows=import_mic_catalogue(Path(args.input).read_bytes(),metadata=metadata)
            output=Path(args.normalised_output);output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(dumps({'records':rows,'source_provenance':result}),encoding='utf-8')
            result['normalised_records']=len(rows)
    elif action=='normalize':
        parser.add_argument('input');parser.add_argument('--output',required=True);args=parser.parse_args()
        value=normalize(args.input);Path(args.output).parent.mkdir(parents=True,exist_ok=True);Path(args.output).write_text(value,encoding='utf-8');return 0
    elif action=='verify':
        parser.add_argument('actual');parser.add_argument('expected');parser.add_argument('--reviewer',required=True);parser.add_argument('--reviewed-at',required=True)
        args=parser.parse_args();result=verify(args.actual,args.expected,reviewer=args.reviewer,reviewed_at=args.reviewed_at)
    elif action=='validate':
        from commodex.core.calendar.exchanges.validation import validate_reference_data
        result=validate_reference_data()
    else:raise ValueError('Unknown reference tool action.')
    print(json.dumps(result,indent=2));return 1 if result.get('matches') is False else 0


if __name__=='__main__':raise SystemExit(main())
