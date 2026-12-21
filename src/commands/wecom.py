"""Explicit contact edits and opt-in legacy account migration."""

import tempfile
from pathlib import Path

from archive.changes import ChangeSet
from archive.shared import MergeContext
from core.result import RunResult
from sources.wecom import contacts
from sources.wecom.catalog import CONTACTS
from sources.wecom.client import account_id
from sources.wecom.collector import client
from sources.wecom.layout import PAGES


def contact(ctx, app, args):
    def transact(edit):
        if ctx.config.storage:
            return app.engine().edit_catalog(CONTACTS, edit)
        catalog = app.registry.rules.catalogs[CONTACTS]
        book = catalog.load()
        if edit is not None:
            edit(book)
            catalog.save(book)
            print("未配置远端，仅修改本地名单")
        return book

    with ctx.lock():
        contacts.command(args, client(ctx), transact)


def migrate(ctx, app):
    records = app.registry.rules.shared[PAGES]
    changes = ChangeSet(ctx.paths)
    result = RunResult()

    def bind(catalogs):
        api = client(ctx)
        if not api.authorized():
            raise ValueError("请先在原采集机登录旧归档所属的企业微信账号")
        records.migration_target = account_id(api.call("identity", "whoami"))

    def remote():
        app.engine(changes).archive(full=True, collect=bind)

    def local():
        with tempfile.TemporaryDirectory(dir=ctx.paths.data) as tmp:
            catalogs = {CONTACTS: records.contacts.load()}
            bind(catalogs)
            current = MergeContext(
                ctx.paths, ctx.config.machine, Path(tmp), changes, catalogs, {}, {}, {}
            )
            records.plan(current).finish(changes.write)

    with ctx.lock():
        try:
            if ctx.config.storage:
                result.step("sync", remote)
            else:
                result.step("migrate-wecom", local)
        finally:
            records.migration_target = None
        result.step("index", app.index, changes)
    result.check()
