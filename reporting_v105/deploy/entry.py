"""Installed as a sibling of reporting_v105 in the signed reporting directory."""
import runpy
import sys
from pathlib import Path
if __name__=="__main__":
    root=Path(__file__).resolve().parent
    sys.path.insert(0,str(root))
    mode=sys.argv[1]
    module={"analytics":"analytics","snapshot":"publish","memory_comparison":"research_job",
            "outcome_learning":"research_job"}[mode]
    runpy.run_module("reporting_v105."+module,run_name="__main__")
