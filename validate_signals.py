"""Offline validation of archived V4.4 signals, no API call, no new trading orders."""
import argparse,json,os
from pathlib import Path
from dotenv import load_dotenv
from mp_v4_disk_cache import DiskCache
from mp_v41_signal_validation import SignalArchive,metrics,walk_forward
from mp_v41_technical_baseline import cached_baseline
def main():
    load_dotenv()
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["Swing","Intraday"],default="Swing")
    parser.add_argument("--out",default="data/v44_validation.json")
    parser.add_argument("--technical-baseline",action="store_true",help="Fixed historical technical-only baseline, not historical V4 score")
    parser.add_argument("--legacy",action="store_true",help="Read prior V4.1/V4.2 archive instead of V4.3")
    parser.add_argument("--cache-dir",default=os.getenv("MP_CACHE_DIR","data/runtime_cache"))
    args=parser.parse_args()
    key=os.getenv("KITE_API_KEY")
    if not key:raise SystemExit("Configure KITE_API_KEY in private .env (only hash used; no token required).")
    archive=SignalArchive(DiskCache(args.cache_dir),key if args.legacy else key+"|v44")
    records=archive.resolved_records(args.mode)
    content={"mode":args.mode,"source":"Forward-observed "+("legacy V4.1/V4.2" if args.legacy else "V4.4")+" archived signals; gross outcomes",
             "metrics":metrics(records),"walk_forward_folds":walk_forward(records),
             "note":"No parameter fitting. Purged chronological outcomes, minimum sample; no fees/taxes; not portfolio result."}
    if args.technical_baseline:
        content=cached_baseline(DiskCache(args.cache_dir),key,args.mode)
    path=Path(args.out);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(content,indent=2))
    print(path)
if __name__=="__main__":main()
