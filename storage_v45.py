"""Private research backup and merge tool. Configure MP_DATABASE_URL in environment."""
import argparse,os
from dotenv import load_dotenv
from mp_v4_disk_cache import DiskCache
from mp_v45_storage import StorageError

def main():
    load_dotenv()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["backup","restore"])
    p.add_argument("path",help="Private SQLite backup path")
    p.add_argument("--cache-dir",default=os.getenv("MP_CACHE_DIR") or "data/runtime_cache")
    a=p.parse_args()
    try:
        cache=DiskCache(a.cache_dir,os.getenv("MP_DATABASE_URL",""))
        cache.check()
        if a.action=="backup":print(cache.backup(a.path))
        else:print("Rows considered for merge (existing rows preserved):",cache.restore(a.path))
    except Exception:raise SystemExit("Storage operation failed. Check configuration, access and backup path. No credentials are printed.")
if __name__=="__main__":main()
