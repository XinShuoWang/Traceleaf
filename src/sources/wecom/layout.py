"""Wire paths and local directories for account-scoped WeCom records."""

import re

from archive.validation import safe

ACCOUNT = r"[a-f0-9]{64}"
DAY = r"(direct|group)/[0-9a-f]{32}/[0-9]{4}-[0-9]{2}-[0-9]{2}\.md"
BINDING = "wecom-account.json"
PAGES = "@wecom"
STATE = "wecom.json"


def check_account(value):
    if not isinstance(value, str) or not re.fullmatch(ACCOUNT, value):
        raise ValueError("企微账号标识异常")


def pages(paths):
    return safe(paths.shared / PAGES)


def progress(paths):
    return safe(paths.data / "progress/wecom")
