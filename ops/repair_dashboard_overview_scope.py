"""Repair the legacy reporting handler without touching trading code."""
from pathlib import Path
def repair(path):
    path=Path(path);source=path.read_text()
    old='                root = "/var/lib/recover-trading/gold-v2-mark-hybrid"'
    if source.count(old)!=1:raise ValueError('expected legacy dashboard scope defect')
    fixed=source.replace(old,old.replace('root =','gold_root ='))
    fixed=fixed.replace('read_mark_status(root, now)','read_mark_status(gold_root, now)')
    fixed=fixed.replace('read_mark_learning(root, now)','read_mark_learning(gold_root, now)')
    compile(fixed,str(path),'exec');path.write_text(fixed)
if __name__=='__main__':
    import sys
    repair(sys.argv[1])
