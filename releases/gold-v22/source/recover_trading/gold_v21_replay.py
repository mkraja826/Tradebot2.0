"""Offline chronological candidate comparison. Never simulates fills or P&L."""
import argparse
import json
from .gold_v2_engine import Bar, FRAMES
from .gold_v2_mark_model import evaluate_mark
from .gold_v2_entry_hours import entry_pause_reason


def replay(records):
    output=[]
    previous=None
    for record in records:
        if len(output)>=1000:raise ValueError("bounded_replay_required")
        as_of=record["as_of"]
        if type(as_of) is not int or as_of<=0 or (previous is not None and as_of<=previous):
            raise ValueError("chronological_as_of_required")
        previous=as_of
        def bars(rows):
            if not isinstance(rows,list) or len(rows)>1000:raise ValueError("bounded_candles_required")
            result=[Bar(*row) for row in rows]
            if any(type(b.ts) is not int for b in result):raise ValueError("integer_close_timestamp_required")
            return [b for b in result if b.ts<=as_of]
        primary={sec:bars(record["primary"][str(sec)]) for sec in FRAMES}
        peer={sec:bars(record["peer"][str(sec)]) for sec in FRAMES}
        fine=bars(record["fine"])
        strict=evaluate_mark(primary,peer,fine,as_of)
        adaptive=evaluate_mark(primary,peer,fine,as_of,adaptive_entry=True)
        pause=entry_pause_reason(as_of)
        output.append(dict(as_of=as_of,data_status=adaptive["status"],
            strict_candidates=[(c["family"],c["direction"]) for c in strict["candidates"]],
            adaptive_candidates=[(c["family"],c["direction"]) for c in adaptive["candidates"]],
            entry_scoring=adaptive.get("entry_scoring"),entry_pause_reason=pause,
            entry_decision_eligible=pause is None and bool(adaptive.get("entry_scoring",{}).get("eligible")),
            execution_effect="none"))
    return dict(observations=output,observations_count=len(output),
                fills_simulated=False,pnl_estimated=False,execution_effect="none")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",help="JSON array of timestamped primary/peer/fine closed-candle snapshots")
    args=parser.parse_args()
    with open(args.input,encoding="utf-8") as stream:records=json.load(stream)
    if not isinstance(records,list):raise ValueError("snapshot_array_required")
    print(json.dumps(replay(records),allow_nan=False,indent=2))


if __name__=="__main__":main()
