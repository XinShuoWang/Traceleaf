# Traceleaf 开发指南

Traceleaf 仍以一个目录部署。Shell 选择平台并引导本地 Python，`src/main.py` 加载源代码和本地依赖，`src/cli.py` 分派命令。每个 CLI 进程通过 `app/wiring.py` 装配一次组件。watch 启动新一轮 run 时会重新读取配置。

以下代码路径相对于 `src/`。导入模块时不创建目录、不改动环境、不访问用户配置。只有需要远端的命令才创建 Vault、存储客户端和 SyncEngine。

## 1. 各模块的边界

| 模块 | 职责 | 扩展入口 |
|---|---|---|
| `app/wiring.py` | 将实现注入用例，注册内置来源与历史格式 | `builtins(ctx)`、`build(ctx, registry, indexer)` |
| `core/pipeline.py`、`core/result.py` | 控制任务锁、调用顺序与各步骤失败报告 | `Pipeline.job` |
| `archive/` | 目录范围、来源识别、路径校验、写入、文件指纹与本轮变更 | `MachinePages`、`PageWriter`、`ChangeSet` |
| `sources/` | 来源探测、采集、专属记录声明及合并规则 | `SourceSpec`、`Registry` |
| `storage/` | 本地快照、清单、存储契约及后端注册、认证加密和压缩 | `Snapshot`、`Manifest`、`ObjectStore`、`Vault` |
| `sync/` | 认证、恢复、推送、重试、提交后的本地确认、重压缩 | `SyncEngine`、`SnapshotRepository`、`Pending` |
| `search/` | 候选读取、来源解析、稳定排序、CLI 展示 | `SearchBackend`、`Candidate`、来源解析函数 |
| `context.py`、`bootstrap.py`、`core/watcher.py` | 目录及进程环境、锁定依赖的安装、后台控制 | 运行时与部署 |

`tests/boundaries.py` 检查依赖方向。采集器不导入同步引擎。归档层不导入具体来源、Git 或检索引擎。同步和存储层不导入任何具体数据源。索引表结构只在 QMD 适配器中使用。

## 2. 任务执行顺序

| 命令 | 输入与输出 |
|---|---|
| `collect` | 逐来源探测、采集 → 本地索引。仅可用的企微采集器需要加载本地联系人 |
| `sync` | 校验远端 → 恢复及合并 → 发布本地变化 → 保存同步进度 → 本地索引 |
| `run` | 已配置远端时，在 sync 的恢复与发布之间采集一次。无远端时等同 collect |
| `index` | 强制执行本地索引，不采集，不访问远端 |
| `lark` | `commands/lark.py` 负责可选安装、应用配置、用户授权与退出。采集器不会主动登录 |
| `contact`、`migrate-wecom` | 由 `commands/wecom.py` 调用显式的订阅编辑和旧版迁移 |
| `compress` | 对已认证的远端记录进行预览或重压缩，不发布本地待同步内容 |

本地采集时，单个来源不可用会跳过该来源，探测或采集发生异常会记为失败，其他来源继续运行。已写入的内容仍能进入后续步骤。远端读取或认证失败时不开始依赖远端快照的采集。已完成的本地写入和远端发布不随索引失败而回滚。命令最终报告失败步骤并返回非零。

## 3. 新增普通数据源

可运行的双机示例在 `tests/extensions.py`。普通机器级来源只需添加一个采集器、一个注册项和对应测试。下面的片段假定已向采集器传入拥有 `available()` 和 `read_since(cursor)` 方法的客户端。

```python
from archive.origins import wrap
from sources.base import ArchiveWriter


class NotesSource:
    def __init__(self, client):
        self.client = client

    def available(self):
        return self.client.available()

    def collect(self, writer: ArchiveWriter):
        state = writer.load_checkpoint()
        for note in self.client.read_since(state.get("cursor")):
            # id 是来源提供的稳定文件名，event_at 是带时区的原文时间。
            origin = {"kind": "note", "name": note.id, "source": "Notes",
                      "event_at": note.event_at}
            writer.write_page(note.id + ".md", wrap(note.body.encode(), [origin]))
            writer.save_checkpoint({"cursor": note.cursor})
```

在 `app/wiring.py` 的 `builtins` 里构造客户端，并添加以下声明。

```python
yield SourceSpec(
    "notes",
    NotesSource(notes_client),
    MachinePages("notes", checkpoint="notes.json"),
    provenance.document,
)
```

- `MachinePages` 把归档范围限制在本机指定子目录。页面名是可见的相对路径，须以小写 `.md` 结尾。不得包含绝对路径、隐藏目录、上级路径或软链。无进度的来源省略 checkpoint。
- 进度名只允许小写字母、数字、短横线和 `.json` 后缀。可用第三个参数声明额外校验函数。进度只记录恢复采集所需的数据。凭证和临时文件不应进入进度。
- 先持久化正文，再推进相应进度。使用稳定的归档键，保证失败后重放不会重复生成文件。普通写入器是可信代码之间的接口约束，不提供进程级隔离。
- `SourceSpec` 的采集器可以是 `None`。关闭采集后保留记录规则和检索解析器，即可继续恢复进度及检索历史。注册表拒绝重复的来源名、归档前缀、进度名及共享命名空间。
- status 和 collect 均遍历同一份采集器声明。检索按最长的目录前缀选择解析器，未匹配时仍尝试解释 Traceleaf 文档头。没有可靠时间时保留 unknown。
- 若上游 Agent 导出器已经支持新工具，在 `sources/agent.py` 的 `NATIVE` 加入默认探测路径即可复用 Agent 规则。外部导出器通过 `ExportTarget` 获取 sessions 根目录和自己的进度文件。启动前把该输出目录标记为可能已变更。

## 4. 增加共享来源

不同主机可能同时写同一页时，需要明确指定合并语义。`archive/shared.py` 中的 `SharedPolicy` 描述了这组方法。`tests/extensions.py` 的 SharedNotes 是最小的跨机合并例子。

1. 用 `rules.namespace("@名称", policy)` 注册目录。名字以 @ 开头，后接小写英文字母、数字或短横线。通过 `validate` 确认该来源允许的记录类型和内容，`destination` 决定记录落盘位置。
2. 通过 `merge` 合并已认证的远端内容。通过 `records` 枚举需要发布的记录，包含必要的进度。未注册的共享目录会明确报错。
3. 不需要迁移时 `plan` 返回空的 `Plan()`。需要迁移时分别列出新增记录、临时文件、旧记录和成功后执行的清理动作。推送失败时保留原文件。
4. 如果需要跨主机编辑的名单，使用独立 catalog 声明其记录键、解码、增删和本地缓存规则。同步引擎先恢复完整名单，再合并依赖名单的进度。

企微实现位于 `sources/wecom/`。其中 `catalog.py` 处理联系人，`records.py` 负责账号目录、日报和进度策略，`messages.py` 合并消息，`migration.py` 生成旧版迁移计划，`provenance.py` 解释命中位置。日报合并保留同一秒重复出现的相同消息。进度合并只在订阅 generation 匹配时取更晚的成功时间。取消后重新关注不会沿用旧进度。

### 飞书共享来源

`app/wiring.py` 以单个 `SourceSpec` 将 `lark` 接入原有管线。没有安装飞书 CLI 的机器也注册 `@lark` 及检索解析器。按目录分发后，核心管线、同步引擎、存储和查询代码无需识别 IM 类型。

| 文件 | 职责 |
|---|---|
| `sources/lark/client.py` | 按项目设置独立的 CLI 配置目录，读取本地用户身份，固定应用和用户模式，逐页验证响应和游标。错误信息不回显请求参数和响应正文 |
| `sources/lark/collector.py` | 完成会话发现后，按进度从旧到新读取聊天窗口，补拉截断的话题回复。复核账号后写入日报与进度 |
| `sources/lark/messages.py` | 规范化时间及消息体，编解码可索引日报。同一 ID 按撤回、编辑版本及稳定的字段顺序取胜，支持重放和并发合并 |
| `sources/lark/records.py` | 以应用和用户的摘要隔离账号。验证日报日期与会话类型，按会话合并每个成功时间，只有 Markdown 进入索引 |
| `sources/lark/provenance.py` | 从同一命中标题提取发送时间、发送人、消息 ID 和可选话题 ID |

企微采用关注名单和订阅代次，飞书采用会话自动发现和稳定消息 ID。二者共用注册表、受限写入器、共享记录接口、变更跟踪和检索匹配逻辑，各自维护消息格式与进度合并规则。


## 5. 新增存储后端

入口是 [storage/providers.py](src/storage/providers.py) 中的 `PROVIDERS`，标准接口见 [storage/base.py](src/storage/base.py)。只需在源码注册受信任的后端。配置文件只选择后端名和参数，不加载用户指定的 Python 模块。最小可运行例子在 [tests/backends.py](tests/backends.py) 和 [tests/memory_store.py](tests/memory_store.py)。

1. 新建独立的适配器，实现下表中的方法。可以继承 `Batch`，在子类中实现 `put` 和 `swap`，复用批次只能发布一次的检查。
2. 增加轻量配置解析器，在 `PROVIDERS` 注册名称。解析器返回 `Target(kind, identity, connect, install=None)`。`identity` 只包含会改变目标位置的稳定字段，不含账号凭证。`connect(ctx)` 才导入 SDK 和创建客户端。可选 `install(ctx)` 在初始化对应后端时执行。新依赖需要更新平台锁。
3. 在测试里继承 `StoreContract`，实现 `clients()`，返回指向同一独立空目标的两个客户端。参考 [tests/git_paths.py](tests/git_paths.py) 与 [tests/s3_sync.py](tests/s3_sync.py) 运行存储契约和双机业务测试。将测试组注册到 `tests/run.py`。

| 方法 | 约定 |
|---|---|
| `read(key, if_changed_since=None)` | 同时返回同一对象的字节及不透明令牌。确认不存在返回 `Missing()`，缓存仍有效返回 `Unchanged()`。无权限应报错 |
| `is_empty()` | 检查归档目标是否为空，只用于首次初始化 |
| `read_many(keys)` | 流式返回键和字节。所有请求的键都必须可读，不能漏项 |
| `batch().put_immutable(key, data)` | 暂存或上传不可变对象。同名同内容可重试，内容不一致则报错 |
| `batch.replace_if(key, expected, data)` | 仅当令牌匹配时替换，`Missing()` 表示仅允许创建。成功时返回新令牌，其他客户端此时能读取全部关联对象 |

并发替换必须依赖服务端的原子条件操作。用“先读再无条件写入”会丢失并发更新。条件竞争抛 `Conflict`，服务器明确拒写抛 `Rejected`，请求可能生效但未收到结果抛 `OutcomeUnknown`，其余存储故障用 `StoreError`。异常信息不要包含敏感请求。新增适配器无需实现差异比较、历史查询、密钥校验、回执或来源合并。

下面的示例展示注册位置，假设已有一个实现上述接口的适配器。

```python
def example_target(settings):
    _fields(settings, ("namespace",))
    namespace = settings["namespace"]

    def connect(ctx):
        from .example import ExampleStore
        return ExampleStore(namespace)

    return Target("example", namespace, connect)


PROVIDERS["example"] = example_target
```

## 6. 清单、并发与恢复

- `storage/snapshot.py` 管理本机归档。`archive/scope.py` 约束笔记、会话、共享来源与其他主机副本的目录。QMD 使用固定索引。采集器和手写笔记进入同一轮文件盘点。
- `sync/repository.py` 将变化的密文存入 `objects/<前两位>/<SHA-256>`。`storage/current.py` 的清单按小时密文路径映射到密文摘要，同时保存归档 ID、写入随机编号及每个安装实例最近一次写入的回执。清单独立认证加密。业务没有变化时不更新清单。
- `storage/layout.py` 的 `Updates` 对正文分片做摘要比较，`Incoming` 暂存下载的小时记录并合成日报。聊天来源继续负责拆合及语义合并。收到记录时先验证密文摘要，再验证记录认证、路径、时间和内容。
- `sync/binding.py` 绑定目标、归档、密钥和安装实例。`data/progress/applied.v3` 是带认证的本地缓存，可能含明文，绝不上传。缓存无效、未决操作、未知删除、首次同步和 `--full` 都重新核验当前快照。
- `sync/recovery.py` 在发布前落盘本次操作的编号、预期令牌和必要的基线差量。若远端回执相同且基线仍匹配，补齐本机基线。令牌未变且结果未知时，条件刷新随机编号，防止迟到的旧请求写入。其他写入者须保留本实例回执。
- `sync/engine.py` 在竞争时重新读取和合并，每轮最多四次尝试。`run` 最多采集一次。联系人编辑和压缩不会发布本地待同步文档或推进归档进度。企微取消关注以选中时的订阅代次为准。

Git 用分支上的一个提交发布整个批次。S3 以 ETag 对 `current` 做条件替换。应用不维护历史版本链。没有自动清理孤立对象的后台任务，不能按文件年龄过期仍被引用的对象。

## 7. 验证

[运行测试](GUIDE.md#运行测试)介绍了依赖准备和命令。`tests/repository.py` 与 `tests/recovery_unit.py` 验证不依赖 SDK 的快照协议和中断恢复。`tests/s3_store.py` 使用确定性的模拟服务，`tests/s3_live.py` 需要显式配置独立的 AWS 测试位置。`tests/boundaries.py` 检查同步层不导入具体后端或 SDK。
