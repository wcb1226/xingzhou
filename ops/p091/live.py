"""One-time sealed exercise. The shared supervisor binds to this file and its own lock."""
from pathlib import Path
import sys
if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    import synthetic_run
    synthetic_run.start()
