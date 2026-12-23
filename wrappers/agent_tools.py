from functools import wraps
from pathlib import Path
from tools.ast_diff_external import ast_diff_methods

import time, logging, os, json

TRACE = os.getenv("TRACE", "1") != "0"  # Environment variable toggle

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(message)s",
    datefmt="%H:%M:%S"
)

def traced(name):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if TRACE: logging.info(f"▶ {name} ...")
            t0 = time.time()
            try:
                out = fn(*args, **kwargs)
                if TRACE: logging.info(f"✓ {name} ({time.time()-t0:.2f}s) {str(out)[:160]}")
                return out
            except Exception as e:
                if TRACE: logging.info(f"✗ {name} FAILED ({time.time()-t0:.2f}s) {e}")
                try:
                    with open("progress.jsonl","a",encoding="utf-8") as f:
                        f.write(json.dumps({"step":name,"error":str(e)}, ensure_ascii=False)+"\n")
                except:
                    pass
                return {"error": str(e)}
        return wrapper
    return deco

STATE = {}

@traced("ast_diff")
def tool_ast_diff():
    before = STATE.get('before'); after = STATE.get('after'); tmp = STATE.get('tmp')
    if not before or not after or not tmp: raise RuntimeError("checkout first")
    repo_path = str(Path(tmp))
    before_sha, after_sha = STATE.get('shas', (None,None))
    if not before_sha or not after_sha:
        # fall back to gumtree dir diff
        before_sha, after_sha = "PARENT", "HEAD"
    # Pass before and after directories explicitly for cached worktrees
    changes = ast_diff_methods(repo_path, before_sha, after_sha, before_dir=before, after_dir=after)
    STATE['changed'] = changes

    return {"count": len(changes)}
