"""Subscriptions, outside QMD. Only an explicit edit changes the shared list."""

import argparse
import hashlib
import json
import re
import secrets
import sys


def uid(value):
    # Opaque identifiers from the CLI, never interpreted as a path or option.
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_=@.+:-]{0,255}", value
    ):
        raise ValueError("无效的成员 userid，请使用通讯录返回的值")
    return value


def label(value):
    if not isinstance(value, str):
        raise TypeError("姓名格式无效")
    return "".join(c for c in " ".join(value.split()) if c.isprintable())[:256]


def record_path(user):
    return b"@contacts/" + hashlib.sha256(uid(user).encode()).hexdigest().encode() + b".json"


def check(item):
    uid(item["userid"])
    if label(item["name"]) != item["name"] or not re.fullmatch(
        "[a-f0-9]{32}", item["generation"]
    ):
        raise ValueError("联系人记录异常")
    return item


def load(path):
    if not path.exists():
        return {}
    book = json.loads(path.read_bytes())
    for user, item in book.items():
        if check(item)["userid"] != user:
            raise ValueError("本地联系人索引异常")
    return book


def show(items):
    for i, x in enumerate(items, 1):
        dept = " / ".join(label(d) for d in (x.get("departments") or []))
        print(f"{i}. {x['name'] or '未命名'}\t{x['userid']}\t{dept}".rstrip())
    if not items:
        print("暂无联系人")


def choose(items):
    if not items:
        raise ValueError("未找到联系人")
    if len(items) == 1:
        return items[0]
    show(items)
    if not sys.stdin.isatty():
        raise ValueError("找到多个候选人，请用 --id 指定")
    index = input("输入序号确认，直接回车取消 ").strip()
    if not index.isdecimal() or not 1 <= int(index) <= len(items):
        raise ValueError("已取消，名单未修改")
    return items[int(index) - 1]


def command(args, client, transact):
    parser = argparse.ArgumentParser(
        prog="./traceleaf contact", description="管理企业微信单聊归档"
    )
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("list", help="查看已关注联系人")
    subs.add_parser("search", help="搜索企业通讯录").add_argument("name")
    for action, description in [
        ("add", "按姓名或 --id 添加"),
        ("remove", "按姓名或 --id 取消关注"),
    ]:
        p = subs.add_parser(action, help=description)
        p.add_argument("name", nargs="?")
        p.add_argument("--id", dest="userid", type=uid)
    a = parser.parse_args(args)
    if a.action == "list":
        show(sorted(transact(None).values(), key=lambda x: (x["name"], x["userid"])))
        return
    if bool(a.name) == bool(getattr(a, "userid", None)):
        parser.error("请提供姓名或 --id USERID，二选一")
    if a.action == "search" or (a.action == "add" and a.name):
        candidates = client.search(a.name)
        if a.action == "search":
            show(candidates)
            return
        # Even a single fuzzy match needs confirmation.
        if len(candidates) == 1 and candidates[0]["name"] != a.name:
            show(candidates)
            if (
                not sys.stdin.isatty()
                or input("仅有模糊匹配，输入 y 确认 ").strip().lower() != "y"
            ):
                raise ValueError("未添加。可使用 --id 精确指定")
        entry = choose(candidates)
        user, name = entry["userid"], entry["name"]
    elif a.action == "remove" and a.name:
        entry = choose([v for v in transact(None).values() if v["name"] == a.name])
        user, name = entry["userid"], entry["name"]
    else:
        user, name = a.userid, ""

    edit = SubscriptionEdit(a.action, user, name)
    if a.action == "remove" and a.name:
        edit.intent["generation"] = entry["generation"]
    transact(edit)
    if edit.newer:
        print("原关注已取消，保留后续重新关注")
    else:
        print("已关注，下次采集将同步单聊" if a.action == "add" else "已取消关注，保留已归档消息")


class SubscriptionEdit:
    def __init__(self, action, user, name):
        self.user, self.name = user, name
        self.intent = {
            "action": action,
            "user": user,
            "name": name,
            "generation": secrets.token_hex(16) if action == "add" else None,
        }
        self.newer = False

    def resume(self, previous):
        if previous and all(
            previous.get(k) == self.intent[k] for k in ("action", "user", "name")
        ):
            self.intent = previous

    def __call__(self, book):
        if self.intent["action"] == "add":
            item = book.setdefault(
                self.user,
                {"userid": self.user, "name": self.name, "generation": self.intent["generation"]},
            )
            if self.name:
                item["name"] = self.name
            return
        item = book.get(self.user)
        if item is None:
            if self.intent["generation"] is not None:
                return
            raise ValueError("该 userid 不在关注名单中")
        if self.intent["generation"] is None:
            self.intent["generation"] = item["generation"]
        if self.intent["generation"] == item["generation"]:
            del book[self.user]
        else:
            self.newer = True
