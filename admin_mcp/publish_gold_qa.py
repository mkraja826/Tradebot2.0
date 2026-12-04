#!/usr/bin/python3
import json,os,tempfile,grp
from pathlib import Path
source=Path('/var/lib/tb2-admin/qa/gold-v2-qa.json')
with source.open() as f:data=json.load(f)
assert data['schema_version']==1 and isinstance(data['scans'],list) and len(data['scans'])<=240
target=Path('/var/lib/tb2-admin/gold-v2-qa.json')
fd,name=tempfile.mkstemp(prefix='.gold-v2-qa-',dir=target.parent)
try:
 with os.fdopen(fd,'w') as f:
  json.dump(data,f,allow_nan=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
 os.chown(name,0,grp.getgrnam('tb2-admin').gr_gid);os.chmod(name,0o640);os.replace(name,target)
finally:
 if os.path.exists(name):os.unlink(name)
