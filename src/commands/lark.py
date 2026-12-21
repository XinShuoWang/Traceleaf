"""Interactive setup is explicit. The scheduler never initiates a login."""

from bootstrap import install_lark
from sources.lark.client import SCOPES, Client

USAGE = "用法 ./traceleaf lark install | login | config init | auth status | auth logout"


def lark(ctx, args):
    if args in ([], ["--help"], ["-h"]):
        print(USAGE)
        print("首次执行 login 自动安装并启动应用配置，请选择国内版飞书。")
        return
    if args not in (["install"], ["login"], ["config", "init"], ["auth", "status"], ["auth", "logout"]):
        raise ValueError(USAGE)
    api = Client(ctx)
    with ctx.lock():
        if args == ["install"] or (args in (["login"], ["config", "init"]) and not api.binary.is_file()):
            print("准备目录内的 Lark CLI", flush=True)
            install_lark(ctx)
            if args == ["install"]:
                print("Lark CLI 已就绪，执行 ./traceleaf lark login 登录国内版飞书")
                return
        if not api.binary.is_file():
            raise ValueError("尚未安装，请执行 ./traceleaf lark login")
        if args != ["login"]:
            ctx.run([api.binary, *args], env=api.env)
            return
        if not api.config.is_file():
            print("请按官方提示配置国内版飞书应用，可使用企业已批准的应用。", flush=True)
            ctx.run([api.binary, "config", "init"], env=api.env)
        ctx.run([api.binary, "auth", "login", "--scope", SCOPES], env=api.env)
        if not api.account():
            raise ValueError("未确认飞书用户身份，请检查 ./traceleaf lark auth status")
        print("飞书用户登录成功。下次 collect、run 或 watch 将采集有权读取的群聊和单聊。")
