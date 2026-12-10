"""Data-only rule ledger: effective dates, public knowledge and system replay.

Validity is half-open [valid_from, valid_to). Public queries intentionally do not
filter recorded_at: a March notice ingested in June was public knowledge in
April. Select knowledge='system' (or an explicit recorded_as_of) for ingestion
replay. Record supersession is append-only and scoped to applicable candidates.
Payload fields are atomic: an override of close_local preserves open_local.
"""
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from importlib.resources import files
import json

from .types import UTCTimestamp, LocalTimestamp
from .lifecycle.types import instant, _freeze, content_hash
from .exceptions import HistoricalDataUnavailableError, ConflictingOverrideError, ReferenceDataIntegrityError, UnconfirmedCalendarError


def _text(value):
    if type(value) is not str or not value.strip():raise ValueError('Reference identities must be nonempty strings.')
    return value


def _instant(value):
    return UTCTimestamp.from_iso(value) if isinstance(value,str) else instant(value)


def _data(value,depth=0):
    if depth>24:raise ValueError('Reference payload nesting limit exceeded.')
    if value is None or type(value) in (str,bool,int):return
    if isinstance(value,Mapping):
        for key,child in value.items():_text(key);_data(child,depth+1)
    elif isinstance(value,(tuple,list)):
        for child in value:_data(child,depth+1)
    else:raise TypeError('Reference payloads contain only data; use text for exact decimal parameters.')


@dataclass(frozen=True,slots=True)
class ReferenceSource:
    source_id: str
    issuer: str
    document: str
    url: str | None = None
    section: str | None = None

    def __post_init__(self):
        for key in ('source_id','issuer','document'):_text(getattr(self,key))


@dataclass(frozen=True,slots=True)
class ReferenceRecord:
    record_id: str
    entity_id: str
    category: str
    version: str
    version_basis: str
    valid_from: date
    valid_to: date | None
    published_at: UTCTimestamp | date | None
    recorded_at: UTCTimestamp
    source: ReferenceSource
    payload: Mapping
    confirmation_status: str
    verification_status: str
    role: str = 'base'
    targets: Mapping = field(default_factory=dict)
    priority: int = 0
    supersedes: tuple[str,...] = ()
    superseded_at: UTCTimestamp | None = None
    publication_timezone: str | None = None
    content_hash: str = field(init=False)

    def __post_init__(self):
        for key in ('record_id','entity_id','category','version','version_basis'):_text(getattr(self,key))
        if self.version_basis not in ('session_date','contract_month','delivery_date','assessment_date','calendar_date'):raise ValueError('Unknown rule applicability basis.')
        if type(self.valid_from) is not date or self.valid_to is not None and (type(self.valid_to) is not date or self.valid_to<=self.valid_from):raise ValueError('Reference validity is a nonempty half-open date range.')
        if not isinstance(self.source,ReferenceSource):raise TypeError('Every rule requires precise source metadata.')
        if not isinstance(self.payload,Mapping) or not isinstance(self.targets,Mapping):raise TypeError('Payload and exact-match targets must be mappings.')
        _data(self.payload);_data(self.targets)
        object.__setattr__(self,'payload',_freeze(self.payload));object.__setattr__(self,'targets',_freeze(self.targets))
        if any(type(v) is not str for v in self.targets.values()):raise TypeError('Target values must be canonical strings.')
        if self.role not in ('base','override'):raise ValueError('Reference role must be base or override.')
        if self.role=='override' and not self.targets:raise ValueError('Dated overrides require a specific target.')
        if type(self.priority) is not int:raise TypeError('Override priority must be an integer.')
        if self.confirmation_status not in ('confirmed','projected','provisional','withdrawn'):raise ValueError('Unknown confirmation status.')
        if self.verification_status not in ('unverified','source_checked','independently_verified','official_reference_verified'):raise ValueError('Unknown verification status.')
        if self.published_at is not None and type(self.published_at) is not date:object.__setattr__(self,'published_at',_instant(self.published_at))
        if type(self.published_at) is date:
            if self.publication_timezone is None:raise ValueError('Date-only publication needs the source timezone.')
            from zoneinfo import ZoneInfo
            ZoneInfo(self.publication_timezone)
        object.__setattr__(self,'recorded_at',_instant(self.recorded_at))
        if self.superseded_at is not None:
            object.__setattr__(self,'superseded_at',_instant(self.superseded_at))
            if self.superseded_at<=self.recorded_at:raise ValueError('System transaction end must follow ingestion.')
        object.__setattr__(self,'supersedes',tuple(self.supersedes))
        if len(set(self.supersedes))!=len(self.supersedes):raise ValueError('Duplicate supersession links.')
        object.__setattr__(self,'content_hash',content_hash({f.name:getattr(self,f.name) for f in fields(self) if f.name!='content_hash'}))

    def public_from(self):
        if self.published_at is None:return None
        if type(self.published_at) is date:
            # No unsupported midnight assumption: a date-only notice becomes
            # eligible after the whole publication date in the source timezone.
            from datetime import time
            return LocalTimestamp.from_parts(self.published_at+timedelta(days=1),time(),self.publication_timezone).to_utc()
        return self.published_at


@dataclass(frozen=True,slots=True)
class ReferenceResolution:
    entity_id: str
    value: Mapping
    records: tuple[ReferenceRecord,...]
    applicability_date: date
    as_of: UTCTimestamp
    recorded_as_of: UTCTimestamp | None
    knowledge: str
    is_projected: bool
    warnings: tuple[str,...] = ()

    def __post_init__(self):
        object.__setattr__(self,'value',_freeze(self.value));object.__setattr__(self,'records',tuple(self.records))
        object.__setattr__(self,'warnings',tuple(self.warnings));object.__setattr__(self,'as_of',_instant(self.as_of))
        if self.recorded_as_of is not None:object.__setattr__(self,'recorded_as_of',_instant(self.recorded_as_of))


@dataclass(frozen=True,slots=True)
class ReferenceLedger:
    records: tuple[ReferenceRecord,...] = ()

    def __post_init__(self):
        object.__setattr__(self,'records',tuple(self.records))
        if any(not isinstance(r,ReferenceRecord) for r in self.records):raise TypeError('Expected ReferenceRecord.')
        by_id={r.record_id:r for r in self.records}
        if len(by_id)!=len(self.records):raise ValueError('Duplicate immutable record ID.')
        identities={}
        for record in self.records:
            identity=(record.category,record.version_basis)
            if record.entity_id in identities and identities[record.entity_id]!=identity:raise ValueError('An entity cannot change its category or applicability basis across versions.')
            identities[record.entity_id]=identity
        for record in self.records:
            for key in record.supersedes:
                old=by_id.get(key)
                if old is None or (old.entity_id,old.role,old.version_basis,old.targets)!=(record.entity_id,record.role,record.version_basis,record.targets):raise ValueError('Supersession must reference an existing record with the same target and applicability basis.')
                if old.public_from() is not None and record.public_from() is not None and old.public_from()>record.public_from():raise ValueError('Supersession publication precedes its predecessor.')
        active=set();visited=set()
        def visit(key):
            if key in active:raise ValueError('Circular rule supersession.')
            if key in visited:return
            if len(active)>=128:raise ValueError('Supersession depth limit exceeded.')
            active.add(key)
            for previous in by_id[key].supersedes:visit(previous)
            active.remove(key);visited.add(key)
        for key in by_id:visit(key)
        self.verify_integrity()

    def append(self,*records):return ReferenceLedger(self.records+tuple(records))
    def registry_hash(self):return content_hash(self.records)
    def list_entities(self,*,category=None):return tuple(sorted({r.entity_id for r in self.records if category is None or r.category==category}))
    def list_amendments(self,entity_id):return tuple(sorted((r for r in self.records if r.entity_id==entity_id),key=lambda r:(r.recorded_at,r.record_id)))
    def verify_integrity(self):
        for record in self.records:
            expected=content_hash({f.name:getattr(record,f.name) for f in fields(record) if f.name!='content_hash'})
            if record.content_hash!=expected:raise ReferenceDataIntegrityError('Reference record hash mismatch: '+record.record_id)
        return True

    def lookup(self,entity_id,*,applicability,as_of,targets=None,knowledge='public',recorded_as_of=None,
               allow_projected=False,minimum_verification='unverified',unknown_publication='raise'):
        cutoff=_instant(as_of)
        if type(allow_projected) is not bool:raise TypeError('Projection permission must be Boolean.')
        if knowledge not in ('public','system'):raise ValueError('Select public knowledge or system replay.')
        if unknown_publication not in ('raise','include'):raise ValueError('Unknown publication policy must be raise or explicit include.')
        recorded=None if recorded_as_of is None else _instant(recorded_as_of)
        if knowledge=='system' and recorded is None:recorded=cutoff
        verification=('unverified','source_checked','independently_verified','official_reference_verified')
        if minimum_verification not in verification:raise ValueError('Unknown minimum verification status.')
        targets=dict(targets or {});candidates=[];basis_dates=set()
        for record in self.records:
            if record.entity_id!=entity_id or any(targets.get(k)!=v for k,v in record.targets.items()):continue
            on_date=applicability.get(record.version_basis)
            if type(on_date) is not date:raise HistoricalDataUnavailableError(f'Supply {record.version_basis}; do not select the version using the date being calculated.')
            if record.version_basis=='contract_month' and on_date.day!=1:raise ValueError('Contract-month applicability must be the first date of the named contract month.')
            if not record.valid_from<=on_date or record.valid_to is not None and on_date>=record.valid_to:continue
            publication=record.public_from()
            if publication is None:
                if unknown_publication=='raise':continue
            elif publication>cutoff:continue
            if recorded is not None and (record.recorded_at>recorded or record.superseded_at is not None and record.superseded_at<=recorded):continue
            candidates.append(record);basis_dates.add(on_date)
        if len(basis_dates)>1:raise ConflictingOverrideError('One entity must use one applicability date basis.')
        by_id={r.record_id:r for r in self.records};superseded=set()
        def suppress(key):
            if key in superseded:return
            superseded.add(key)
            for previous in by_id[key].supersedes:suppress(previous)
        for record in candidates:
            for key in record.supersedes:suppress(key)
        candidates=[r for r in candidates if r.record_id not in superseded]
        base=[r for r in candidates if r.role=='base']
        if not base:raise HistoricalDataUnavailableError('No applicable base rule was available at the requested cutoff.')
        priority=max(r.priority for r in base);base=[r for r in base if r.priority==priority]
        if len({content_hash((r.payload,r.confirmation_status)) for r in base})!=1:raise ConflictingOverrideError('Conflicting base rules have equal priority and no explicit supersession.')
        chosen=sorted(base,key=lambda r:r.record_id)[0]
        if chosen.confirmation_status=='withdrawn':raise HistoricalDataUnavailableError('Applicable rule was withdrawn; do not fall back to a superseded version.')
        value=dict(chosen.payload);used={chosen.record_id:chosen};patches={}
        for record in candidates:
            if record.role!='override' or record.confirmation_status=='withdrawn':continue
            for key,field_value in record.payload.items():patches.setdefault(key,[]).append((record,field_value))
        for key,options in patches.items():
            priority=max(r.priority for r,v in options);winners=[(r,v) for r,v in options if r.priority==priority]
            if len({content_hash((v,r.confirmation_status)) for r,v in winners})!=1:raise ConflictingOverrideError(f'Equal-priority overrides conflict for {key}.')
            for record,field_value in winners:used[record.record_id]=record
            value[key]=winners[0][1]
        records=tuple(sorted(used.values(),key=lambda r:r.record_id))
        projected=any(r.confirmation_status in ('projected','provisional') for r in records)
        if projected and not allow_projected:raise UnconfirmedCalendarError('Projected rule affects this result; explicit permission is required.')
        if any(verification.index(r.verification_status)<verification.index(minimum_verification) for r in records):raise HistoricalDataUnavailableError('Selected rule does not meet the minimum source verification policy.')
        warnings=tuple(f'Unknown publication time explicitly included: {r.record_id}' for r in records if r.published_at is None)
        return ReferenceResolution(entity_id,value,records,next(iter(basis_dates)),cutoff,recorded,knowledge,projected,warnings)


def load_reference_records(source,*,max_bytes=2000000):
    """Strict JSON, duplicate-key rejection, no Python evaluation or object imports."""
    if type(source) is not str or len(source.encode('utf-8'))>max_bytes:raise ValueError('Reference input exceeds its size bound.')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate reference JSON key.')
            result[key]=value
        return result
    def reject(value):raise ValueError('Nonfinite reference numeric data is forbidden.')
    try:payload=json.loads(source,object_pairs_hook=unique,parse_constant=reject)
    except RecursionError as exc:raise ValueError('Excessively nested reference JSON.') from exc
    if not isinstance(payload,dict) or set(payload)!={'schema_version','records'} or payload['schema_version']!='1.0':raise ValueError('Unknown reference schema or document fields.')
    if not isinstance(payload['records'],list) or len(payload['records'])>10000:raise ValueError('Reference record count exceeds bounds.')
    allowed={f.name for f in fields(ReferenceRecord) if f.init};records=[]
    for raw in payload['records']:
        if not isinstance(raw,dict) or set(raw)-allowed:raise ValueError('Unknown reference record field.')
        row=dict(raw);row['source']=ReferenceSource(**row['source'])
        for key in ('valid_from','valid_to'):
            if row.get(key) is not None:row[key]=date.fromisoformat(row[key])
        if row.get('published_at') is not None and len(row['published_at'])==10:row['published_at']=date.fromisoformat(row['published_at'])
        records.append(ReferenceRecord(**row))
    return tuple(records)


def load_packaged_reference_ledger():
    from .exchanges.validation import validate_reference_data
    validate_reference_data()
    root=files('commodex.core.calendar').joinpath('reference_data')
    index=json.loads(root.joinpath('manifests','rule_catalogue.json').read_text(encoding='utf-8'))
    if set(index)!={'schema_version','files'} or index['schema_version']!='1.0':raise ReferenceDataIntegrityError('Unknown reference catalogue schema.')
    checksums=json.loads(root.joinpath('manifests','checksums.json').read_text(encoding='utf-8'))
    protected={record['path'] for record in checksums['records']}
    if 'manifests/rule_catalogue.json' not in protected or any(path not in protected for path in index['files']):raise ReferenceDataIntegrityError('Reference catalogue points to a resource without a registered checksum.')
    records=[]
    from pathlib import PurePosixPath
    for path in index['files']:
        parts=PurePosixPath(path)
        if not parts.parts or parts.is_absolute() or '..' in parts.parts or '\\' in path or ':' in path:raise ReferenceDataIntegrityError('Unsafe reference resource path.')
        records.extend(load_reference_records(root.joinpath(*parts.parts).read_text(encoding='utf-8')))
    return ReferenceLedger(tuple(records))


def lookup_reference_rule(entity_id,*,ledger=None,**query):
    return (load_packaged_reference_ledger() if ledger is None else ledger).lookup(entity_id,**query)
