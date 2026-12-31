"""P095B fictional exercise. The supervisor owns an independent, exclusive lock."""
if __name__=="__main__":
    from pathlib import Path
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    import synthetic_run
    synthetic_run.start()
