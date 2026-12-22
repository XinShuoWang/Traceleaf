# 维护 Traceleaf

开发前按需查阅 [架构与模块边界](ARCHITECTURE.md)。用户需要检索归档或保存笔记时，使用 [Traceleaf Skill](skills/traceleaf/SKILL.md) 中的流程。

## 修改代码

- `traceleaf` 在安装 Python 前处理帮助和引导。`src/cli.py` 分派命令，`src/app/wiring.py` 装配组件。模块导入时不读用户配置、不写文件、不联网。
- 不要自动创建 `config.json`。配置缺失时，`init` 必须在下载依赖前报错退出，首次安装也一样。帮助、`watch --status` 和 `watch --stop` 应在配置不可用时仍能执行。
- 修改 CLI 时核对 `src/commands/help.sh`、`GUIDE.md` 和 Skill。新增主命令时单独评估是否向 Agent 开放，按具体子命令和参数限制转发范围。
- 新增数据源时通过 `SourceSpec` 注册。采集器不依赖同步引擎，存储和同步层不依赖具体数据源。用 `tests/boundaries.py` 检查依赖方向。

## 验证与数据保护

使用临时目录、合成数据和模拟账号。避免在含个人数据的实例上运行采集、同步、授权或迁移命令。不要将真实配置、密钥、授权文件、聊天或日志写入测试、提交或回复。

在初始化过的开发副本中运行相关测试。完整测试需要内置 Git 和 QMD，详见[运行测试](GUIDE.md#运行测试)。

```sh
./runtime/python/bin/python3 -I -B tests/help.py
./runtime/python/bin/python3 -I -B tests/run.py --unit
./runtime/python/bin/python3 -I -B tests/run.py
```
