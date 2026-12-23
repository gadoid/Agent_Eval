"""只读生成实验清单。输出到标准输出，不分配运行目录。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from .preview import followup_example, normalize, scope_example


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--plan",type=Path,help="M2 示例预览或 M8 导出计划")
    source.add_argument("--example",choices=["scope","followup"])
    parser.add_argument("--retry",action="append",default=[],metavar="SAMPLE_ID=N",
                        help="只预览该样本的第 N 次尝试，N 从 2 起")
    args = parser.parse_args()
    try:
        if args.plan:
            preview = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        else:
            preview = scope_example() if args.example=="scope" else followup_example()
        retries = {}
        for item in args.retry:
            sample, n = item.split("=")
            if sample in retries or int(n) < 2:
                parser.error("重试样本不能重复，尝试号至少为 2")
            retries[sample] = int(n)
        manifest = normalize(preview,retries)
        print(json.dumps(manifest,ensure_ascii=False,indent=2))
    except (OSError,KeyError,ValueError,TypeError,subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
