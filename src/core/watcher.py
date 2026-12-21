"""One portable watch loop per Traceleaf directory, on macOS and Linux."""

import argparse
import errno
import fcntl
import os
import select
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

# A local stop pipe won't target unrelated processes after PID reuse.
STATE = Path("data/state")
STOP = STATE / "watch.fifo"
STATUS = STATE / "watch.status"
LOG = Path("data/logs/watch.log")


def command(action):
    # Opening a FIFO non-blocking for writing succeeds only with a live reader.
    try:
        fd = os.open(STOP, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.ENXIO):
            raise
        print("watch 未运行")
        return
    with os.fdopen(fd, "wb", buffering=0) as pipe:
        if not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError("watch 控制文件类型异常")
        if action == "status":
            print(STATUS.read_text() if STATUS.is_file() else "watch 正在启动或停止")
            return
        try:
            pipe.write(b"x")
        except BrokenPipeError:
            pass
    for _ in range(20):
        if not STOP.exists():
            print("watch 已停止")
            return
        time.sleep(0.025)
    print("已请求停止，当前轮次结束后退出")


def options(args):
    parser = argparse.ArgumentParser(
        prog="./traceleaf watch",
        allow_abbrev=False,
        description="立即运行，之后每轮结束再等待指定分钟数。",
    )
    parser.add_argument(
        "minutes", type=int, nargs="?", help="间隔 1–10080 分钟，默认 15"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--daemon", action="store_true", help=f"在后台运行，日志写入 {LOG}"
    )
    group.add_argument(
        "--status", action="store_true", help="查看当前目录的 watch 状态"
    )
    group.add_argument(
        "--stop", action="store_true", help="当前轮次结束后退出，等待期间立即退出"
    )
    opts = parser.parse_args(args)
    if opts.status or opts.stop:
        if opts.minutes is not None:
            parser.error("查看状态或停止时无需指定分钟数")
        try:
            command("stop" if opts.stop else "status")
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        parser.exit()
    if opts.minutes is None:
        opts.minutes = 15
    if not 1 <= opts.minutes <= 10080:
        parser.error("需要 1–10080 分钟")
    return opts


def redirect():
    LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if LOG.is_symlink() or (LOG.exists() and not LOG.is_file()):
        raise ValueError("日志必须是普通文件")
    if LOG.is_file() and LOG.stat().st_size >= 5 * 1024 * 1024:
        LOG.replace(LOG.with_suffix(".log.1"))
    fd = os.open(LOG, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.dup2(fd, 1)
        os.dup2(fd, 2)
    finally:
        os.close(fd)


def start(opts):
    if not opts.daemon:
        watch(opts.minutes, False)
        return
    # Wait for the worker to own the lock, open the log and open the control pipe.
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-u", __file__, str(opts.minutes)],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    with proc.stdout as pipe:
        if not select.select([pipe], [], [], 15)[0]:
            proc.terminate()
            raise ValueError("后台启动超时，请用 watch --status 检查")
        result = pipe.readline().decode(errors="replace").strip()
    if result != "READY":
        raise ValueError(result or "后台启动失败")
    print(
        f"watch 已在后台启动 · PID {proc.pid} · 间隔 {opts.minutes} 分钟 · 日志 {LOG}"
    )


def watch(minutes, background):
    with (STATE / "watch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(
                "当前目录已有 watch 运行，请用 ./traceleaf watch --status 查看"
            ) from exc
        if STOP.is_fifo():
            STOP.unlink()
        STATUS.unlink(missing_ok=True)
        os.mkfifo(STOP, 0o600)
        try:
            # Hold a writer too, so closing a status client never causes EOF.
            with (
                os.fdopen(os.open(STOP, os.O_RDONLY | os.O_NONBLOCK), "rb") as reader,
                os.fdopen(
                    os.open(STOP, os.O_WRONLY | os.O_NONBLOCK), "wb", buffering=0
                ) as writer,
            ):
                signal.signal(signal.SIGTERM, lambda *_: writer.write(b"x"))
                loop(reader, minutes, background)
        finally:
            STATUS.unlink(missing_ok=True)
            STOP.unlink(missing_ok=True)


def loop(reader, minutes, background):
    mode = "后台" if background else "前台"
    info = f"watch {mode}运行 · PID {os.getpid()} · 间隔 {minutes} 分钟"

    def report(state):
        tmp = STATUS.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with tmp.open("x") as f:
            f.write(f"{info} · {state}" + (f" · 日志 {LOG}" if background else ""))
        tmp.replace(STATUS)
        print(time.strftime("%F %T"), state, flush=True)

    if background:
        with os.fdopen(os.dup(1), "w") as pipe:
            redirect()
            report("已启动")
            print("READY", file=pipe)
    while not select.select([reader], [], [], 0)[0]:
        report("执行中")
        result = subprocess.run(["./traceleaf", "run"], check=False)
        report(
            "等待中 · 上轮成功"
            if not result.returncode
            else "等待中 · 上轮失败，下轮重试"
        )
        # Requests during a sync stay queued until the child has finished.
        if select.select([reader], [], [], minutes * 60)[0]:
            break
        if background:
            redirect()
    print(time.strftime("%F %T"), "watch 已退出", flush=True)


if __name__ == "__main__":
    try:
        watch(int(sys.argv[1]), True)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
