"""Explicit expensive gates: actual isolated source mutations and large batches."""
from datetime import date,timedelta
import json
import os
import shutil
import subprocess
import sys
import time
import tracemalloc
import xml.etree.ElementTree as ET

import pytest


@pytest.mark.mutation
def test_calendar_targeted_source_mutants_are_killed(tmp_path,repository_root):
    """Three seeded source mutations; not a whole-package mutation score."""
    mutants=(
        ('prompt_boundary','periods/resolution.py','context.reference_timestamp<c.last_trade_at','context.reference_timestamp<=c.last_trade_at','test_listed_m1_and_m2_roll_at_the_explicit_last_trade_boundary'),
        ('duration_factor','physical/common.py','3600000000','360000000','test_physical_delivery_hour_factor'),
        ('publication_boundary','reference.py','elif publication>cutoff:continue','elif publication>=cutoff:continue','test_reference_notice_is_available_at_publication_not_one_tick_later'),
    )
    results=[]
    for name,source,old,new,oracle in mutants:
        target=tmp_path/name
        shutil.copytree(repository_root/'src',target/'src',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        test_file=target/'test_v1_workflows.py'
        shutil.copy2(repository_root/'tests/core/calendar/test_v1_workflows.py',test_file)
        environment=dict(os.environ);environment['PYTHONPATH']=str(target/'src')
        def run(label):
            junit=target/(label+'.xml')
            code="import commodex.core.calendar as c; from pathlib import Path; assert Path(c.__file__).is_relative_to(Path(__import__('sys').argv[1])); import pytest; raise SystemExit(pytest.main(__import__('sys').argv[2:]))"
            result=subprocess.run([sys.executable,'-B','-c',code,str(target),'-q','--noconftest','--import-mode=importlib',str(test_file)+'::'+oracle,'--junitxml='+str(junit)],cwd=target,env=environment,capture_output=True,text=True,timeout=180)
            assert junit.exists(),result.stdout+result.stderr
            cases=ET.parse(junit).getroot().findall('.//testcase')
            assert cases and not any(c.find('error') is not None or c.find('skipped') is not None for c in cases),result.stdout+result.stderr
            return result,sum(c.find('failure') is not None for c in cases)
        baseline,failures=run('baseline')
        assert baseline.returncode==0 and failures==0,baseline.stdout+baseline.stderr
        source_file=target/'src/commodex/core/calendar'/source
        source_text=source_file.read_text(encoding='utf-8')
        assert old in source_text,'Mutation target changed; review the oracle instead of silently skipping.'
        source_file.write_text(source_text.replace(old,new,1),encoding='utf-8')
        mutant,failures=run('mutant')
        results.append({'name':name,'killed':mutant.returncode==1 and failures>0,'failures':failures})
    (repository_root/'artifacts/calendar-mutation.json').write_text(json.dumps({'scope':'three seeded Calendar source mutants','results':results},indent=2),encoding='utf-8')
    assert all(r['killed'] for r in results),results


@pytest.mark.performance
def test_million_observation_calendar_stream_is_exact_and_chunked(repository_root):
    """Record time and memory at 10k/100k/1m without claiming an unmeasured SLA."""
    from commodex.core.calendar.batch import iter_batches
    from commodex.core.calendar.business_days import is_business_day
    rows=[]
    for size in (10000,100000,1000000):
        values=(date(2027,1,4)+timedelta(days=i%7) for i in range(size))
        tracemalloc.start();start=time.perf_counter();opened=0;seen=0
        for batch in iter_batches(is_business_day,values,chunk_size=4096):
            assert not batch.errors and not batch.missing
            assert len(batch.values)<=4096
            seen+=len(batch.values);opened+=sum(batch.values)
        elapsed=time.perf_counter()-start;_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        assert seen==size and opened==(size//7)*5+min(size%7,5)
        rows.append({'observations':size,'seconds':elapsed,'peak_traced_bytes':peak,'chunk_size':4096})
    (repository_root/'artifacts/calendar-performance.json').write_text(json.dumps({'measurements':rows,'absolute_sla_claimed':False},indent=2),encoding='utf-8')
