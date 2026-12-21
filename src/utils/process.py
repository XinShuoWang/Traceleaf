import contextlib
import fcntl
import subprocess


def run(args, env, **kw):
    return subprocess.run(
        list(map(str, args)), env=env, check=kw.pop("check", True), **kw
    )


@contextlib.contextmanager
def lock(data):
    with (data / "state/job.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已有任务在运行")
        yield
