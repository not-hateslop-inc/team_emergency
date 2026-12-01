"""One background collection/definition workflow for the simple local UI."""
import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path
from config import ROOT
from .storage import atomic_json,now
from .run_lock import RunLock


def job_path(settings):
    return settings.path('DATA_DIR','./data')/'mvp_job.json'


def process_running(pid):
    if not pid:return False
    if os.name=='nt':
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=ctypes.c_void_p
        handle=kernel.OpenProcess(0x1000,False,int(pid))
        if not handle:return False
        try:
            code=ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle),ctypes.byref(code))) and code.value==259
        finally:kernel.CloseHandle(ctypes.c_void_p(handle))
    try:os.kill(int(pid),0);return True
    except (ProcessLookupError,ValueError):return False
    except PermissionError:return True


def read_job(settings):
    path=job_path(settings)
    if not path.exists():return {}
    value=json.loads(path.read_text(encoding='utf-8'))
    if value.get('status')=='RUNNING' and not process_running(value.get('pid')):
        value={**value,'status':'INTERRUPTED'}
    return value


def start_collection(settings,run_id=None):
    directory=settings.path('DATA_DIR','./data')
    lock=RunLock(directory/'locks'/'mvp_launch.lock').acquire()
    try:
        old=read_job(settings)
        if old.get('status')=='RUNNING':return old
        args=[sys.executable,str(ROOT/'tools/run_mvp.py')]
        if run_id:args+=['--run-id',run_id]
        logs=directory/'mvp_logs';logs.mkdir(parents=True,exist_ok=True)
        path=logs/(now().replace(':','').replace('.','')+'.log')
        with path.open('w',encoding='utf-8') as stream:
            proc=subprocess.Popen(args,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        value={'status':'RUNNING','pid':proc.pid,'started_at':now(),'run_id':run_id}
        atomic_json(job_path(settings),value)
        return value
    finally:lock.release()
