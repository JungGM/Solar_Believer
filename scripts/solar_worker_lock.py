"""OS-owned training locks: process exit releases ownership, no PID guessing."""
from contextlib import contextmanager
import os
from pathlib import Path
import time


@contextmanager
def worker_lock(path):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as stream:
        if not path.stat().st_size:
            stream.write(b'0'); stream.flush()
        if os.name=='nt':
            import msvcrt
            def acquire():
                stream.seek(0); msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            def release():
                stream.seek(0); msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            def release():
                fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
        while True:
            try:
                acquire(); break
            except OSError as error:
                if error.errno not in (11,13,36):
                    raise
                time.sleep(1)
        try:
            yield
        finally:
            release()
