from datetime import datetime, timedelta, timezone

from .client import Client, account_id
from .contacts import label, uid
from .messages import FMT, archive, stream_id


def clock():
    return datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)


def collect(client, book, sink):
    # Per-contact high-water marks let a newly added user backfill independently.
    marks = sink.load_checkpoint()
    end = clock().replace(microsecond=0).strftime(FMT)
    failed = []
    total = 0

    def batch(key, generation, work):
        nonlocal total
        now = clock().replace(microsecond=0)
        # Leave a small margin for the service's rolling 7-day limit and network delay.
        floor = now - timedelta(days=7) + timedelta(minutes=2)
        last = marks.get(key, {})
        start = floor
        if last.get("generation") == generation:
            start = datetime.strptime(last["until"], FMT) - timedelta(minutes=2)
            if start < floor:
                print("企微部分时间超过 7 天，可能有缺失")
        begin = max(start, floor).strftime(FMT)
        if begin >= end:
            raise ValueError("请检查本机时间与上次采集时间")
        try:
            total += work(begin, end)
        except (ValueError, KeyError, OSError, TypeError, AttributeError) as e:
            failed.append(f"{key[:8]} {e}")
            return
        marks[key] = {"generation": generation, "until": end}
        sink.save_checkpoint(marks)

    def groups(begin, end):
        nonlocal total
        chats = {}
        for page in client.pages("groups", begin, end):
            for x in page:
                chats[uid(x["chat_id"])] = label(x.get("chat_name") or "")
        n, errors = 0, []
        for target, name in chats.items():
            try:
                # A large number of groups may take minutes to process.
                limit = (clock() - timedelta(days=7) + timedelta(minutes=2)).strftime(
                    FMT
                )
                n += archive(
                    client, sink, "group", target, name, max(limit, begin), end
                )
            except (ValueError, KeyError, OSError, TypeError, AttributeError) as e:
                errors.append(str(e))
        if errors:
            total += n
            raise ValueError(f"{len(errors)} 个群采集失败，首个错误 {errors[0]}")
        return n

    batch("groups", "groups", groups)
    active = {"groups"}
    for target, item in book.items():
        key = stream_id("direct", target)
        active.add(key)
        batch(
            key,
            item["generation"],
            lambda start, stop, t=target, name=item["name"]: archive(
                client, sink, "direct", t, name, start, stop
            ),
        )
    sink.save_checkpoint({k: v for k, v in marks.items() if k in active})
    print(f"企微新增 {total} 条消息，关注 {len(book)} 人")
    if failed:
        raise ValueError("企微未完成，下轮将重试 " + " / ".join(failed[:4]))


def client(ctx):
    return Client(ctx.run, [ctx.paths.node, ctx.paths.wecom])


class WeComSource:
    def __init__(self, api):
        self.api = api

    def available(self):
        return self.api.authorized()

    def collect(self, writer):
        account = account_id(self.api.call("identity", "whoami"))
        collect(self.api, writer.book, writer.for_account(account))
