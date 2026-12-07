import os, sys, time, subprocess
from pathlib import Path
if __name__=='__main__':
    if not all(os.environ.get(k) for k in ('RENGY_IDENTIFIER','RENGY_PASSWORD')):
        raise SystemExit('Configure authorized CRM credentials in environment variables.')
    interval=max(60,int(os.environ.get('REFRESH_SECONDS','300')))
    while True:
        try:
            result=subprocess.run([sys.executable,str(Path(__file__).with_name('extract.py'))],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3600)
            print('Refresh completed' if result.returncode==0 else 'Refresh failed; retaining previous snapshot',flush=True)
        except subprocess.TimeoutExpired:
            print('Refresh timed out; retaining previous snapshot',flush=True)
        time.sleep(interval)
