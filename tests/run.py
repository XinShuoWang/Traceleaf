"""Run isolated test programs in separate processes, reporting each failed suite."""

import argparse
import subprocess
import sys
from pathlib import Path

UNIT = (
    "s3_sync", "backends", "s3_store", "repository", "store_contract", "boundaries", "help", "extensions", "recovery_unit", "search_unit", "import_unit",
    "lark_install", "lark_format", "lark", "lark_sync",
    "git_paths", "event_time", "chat_hours", "hourly_sync",
)
INTEGRATION = ("architecture", "documents", "compression", "skill", "watch", "integration")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--unit", action="store_true", help="不运行外部工具集成测试")
    args = parser.parse_args()
    suites = UNIT if args.unit else UNIT + INTEGRATION
    failed = []
    for name in suites:
        script = Path(__file__).resolve().with_name(name + ".py")
        print(f"== {name} ==", flush=True)
        if subprocess.run([sys.executable, "-I", "-B", script]).returncode:
            failed.append(name)
    print(f"{len(suites) - len(failed)}/{len(suites)} 组测试通过")
    if failed:
        sys.exit("失败组 " + ", ".join(failed))


if __name__ == "__main__":
    main()
