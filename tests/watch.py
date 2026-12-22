"""Run from an initialized package. Only the temporary test copy has a fake run."""

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

source = Path(__file__).resolve().parents[1]


def invoke(*args, success=True):
    proc = subprocess.run(
        [root / "traceleaf", "watch", *args],
        capture_output=True,
        timeout=6,
        text=True,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert (proc.returncode == 0) == success, output
    return output


def wait_for(text):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        value = invoke("--status")
        if text in value:
            return value
        time.sleep(0.05)
    raise AssertionError(value)


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder) / "test watch"
    root.mkdir()
    shutil.copytree(source / "src", root / "src")
    cfg = root / "config.json"
    shutil.copy2(source / "config.example.json", cfg)
    (root / "runtime").symlink_to(source / "runtime")
    # Swap out data collection, leaving the CLI, control path, daemon and lock real.
    exe = root / "traceleaf"
    exe.write_text(
        (source / "traceleaf")
        .read_text()
        .replace(
            'case "$(uname -s)"',
            '''
if [ "${1-}" = run ]; then
    echo start >> rounds
    while [ -f pause ]; do sleep 0.1; done
    echo complete >> rounds
    if [ -f fail ]; then exit 1; fi
    exit 0
fi
case "$(uname -s)"''',
        )
    )
    exe.chmod(0o700)
    assert "未运行" in invoke("--status")
    assert "未运行" in invoke("--stop")
    assert "--daemon" in invoke("--help")
    for args in [
        ["--deamon"],
        ["--dae"],
        ["0"],
        ["10081"],
        ["3", "--stop"],
        ["--daemon", "--status"],
    ]:
        invoke(*args, success=False)
    log = root / "data/logs/watch.log"
    pause = root / "pause"
    rounds = root / "rounds"
    try:
        print(invoke("--daemon").strip())
        result = wait_for("上轮成功")
        assert "间隔 15 分钟" in result and "后台" in result
        pid = int(re.search(r"PID (\d+)", result)[1])
        assert os.getsid(pid) == pid
        assert log.stat().st_mode & 0o777 == 0o600
        assert "已有 watch" in invoke("7", "--daemon", success=False)
        assert "已有 watch" in invoke("2", success=False)
        assert rounds.read_text() == "start\ncomplete\n"
        saved = cfg.read_bytes()
        cfg.write_text("{")
        assert "后台" in invoke("--status")
        assert "已停止" in invoke("--stop")
        wait_for("未运行")
        cfg.write_bytes(saved)
        print("detachment, interval, exclusive lock and stop with invalid config OK")
        with log.open("ab") as out:
            out.truncate(5 * 1024 * 1024)
        pause.touch()
        invoke("--daemon", "7")
        wait_for("执行中")
        assert log.with_suffix(".log.1").exists()
        cfg.unlink()
        assert "后台" in invoke("--status")
        assert "当前轮次" in invoke("--stop")
        assert rounds.read_text().endswith("start\n")
        pause.unlink()
        wait_for("未运行")
        assert not cfg.exists()
        cfg.write_bytes(saved)
        assert rounds.read_text().count("complete") == 2
        print("rotation and graceful stop during an active round OK")
        (root / "fail").touch()
        invoke("2", "--daemon")
        result = wait_for("上轮失败")
        pid = int(re.search(r"PID (\d+)", result)[1])
        os.kill(pid, signal.SIGKILL)
        wait_for("未运行")
        assert (root / "data/state/watch.fifo").is_fifo()
        (root / "fail").unlink()
        invoke("9", "--daemon")
        assert "间隔 9 分钟" in wait_for("上轮成功")
        invoke("--stop")
        wait_for("未运行")
        fg = subprocess.Popen([exe, "watch", "3"], stdout=subprocess.DEVNULL)
        assert "前台" in wait_for("上轮成功")
        invoke("--stop")
        assert fg.wait(timeout=5) == 0
        print("failure status, crash recovery, foreground and both argument orders OK")
    finally:
        pause.unlink(missing_ok=True)
        invoke("--stop")
