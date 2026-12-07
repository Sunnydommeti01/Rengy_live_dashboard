import os, json, uuid
from pathlib import Path
from datetime import datetime, timezone
ROOT = Path(os.environ.get('RENGY_DATA_DIR', str(Path(__file__).resolve().parent/'private_data')))
def publish(df, fallbacks=0, warnings=0):
    if df.empty or len(df.columns)!=19 or not df.leadCode.is_unique:
        raise ValueError('Invalid master snapshot')
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    version=uuid.uuid4().hex
    path=ROOT/(version+'.parquet')
    df.to_parquet(path,index=False)
    os.chmod(path,0o600)
    meta=dict(version=version,rows=len(df),completed_at=datetime.now(timezone.utc).isoformat(),fallbacks=fallbacks,warnings=warnings)
    temp=ROOT/(version+'.json.tmp')
    temp.write_text(json.dumps(meta)); os.chmod(temp,0o600)
    os.replace(temp,ROOT/'current.json')
    # Keep recent snapshots for concurrent readers; remove old ones after a day.
    import time
    for old in ROOT.glob('*.parquet'):
        if old!=path and time.time()-old.stat().st_mtime>86400: old.unlink(missing_ok=True)
def current_snapshot():
    meta=json.loads((ROOT/'current.json').read_text())
    return ROOT/(meta['version']+'.parquet'),meta
