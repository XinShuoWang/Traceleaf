# Traceleaf 归档与存储重构实施计划

> **执行说明**　仅供评审，尚未开始实施。后续执行时使用 `superpowers:executing-plans` 或 `superpowers:subagent-driven-development` 逐项完成。复选框用于跟踪已验证的步骤。

**目标**　让指定目录中的 Markdown 直接进入检索和同步，每个归档可选纯本地、Git 或 S3。

**架构**　`SyncEngine` 保留采集顺序、来源合并和冲突处理。`SnapshotRepository` 负责当前快照及写入回执。`ObjectStore` 提供字节读写和条件替换，Git 与 S3 各实现一次。

**技术栈**　现有 Python 运行时、标准库 Protocol 与 unittest、cryptography、QMD、本机裸 Git 仓库、Boto3。

**设计依据**　[冻结的归档目录与远端存储设计](../specs/2026-12-21-storage-design.md)。本文决定实现顺序与测试方法。协议、范围和验收行为以冻结设计为准。

## 全局约束

- 沿用 `data/local/<machine>/documents/`、`sessions/` 和已注册的共享归档目录。手写笔记按相对路径管理，原样保留普通 UTF-8 `.md`，本机删除不自动传播。移除顶层 `add`，保留 `contact add`。
- 每个归档只有一个 `storage` 值。只在需要远端的命令里初始化对应后端。保留现有 `key`、`machine`、索引选项及来源合并规则。S3 路径不运行 Git。
- 远端只有 `current` 和 `objects/<前两位>/<密文摘要>` 两类应用数据。所有新记录使用小时格式。旧仓库不升级、不覆盖、不自动迁移。不双写，不实现历史查询、回滚或自动清理。
- 一轮最多尝试四次发布。仅 `run` 在同步期间采集，最多一次。维护命令不推进已应用清单，不夹带本地文档。远端成功、索引失败时不撤销发布。
- 任务二至六先通过构造函数注入测试，保持现有 CLI 调用路径可用。若新旧接口重名，在新模块中先验证新接口，在任务七一次性替换调用与移除旧接口。过渡代码不发布，不引入兼容模式。下文测试片段是要实现的关键断言，夹具和数据随各任务补齐。
- 仅在临时目录、临时裸仓库和独立测试前缀验证。本文用 `$PY` 表示已具备对应依赖的项目 Python，完整集成验证用初始化后的 `./runtime/python/bin/python3`。每项完成后单独审阅变更。在有源码 Git 元数据的工作区按任务提交，当前交付目录没有 `.git`，不为此初始化仓库。

## 评审重点

| 最容易遗漏的情况 | 预期行为 | 负责的任务 |
|---|---|---|
| 索引器仍能从软链或自行注册的集合读外部文件 | 归档与检索范围一致，外部内容均不可见 | 1 |
| 两台机器同时首次写入，或者缺少读取权限 | 只有一个归档 ID，禁止把权限错误当作空目标 | 2、3、6 |
| 写入应答丢失后另一台机器已经发布 | 通过回执确认自己的操作，重新核验快照后再做普通冲突检查 | 4、7 |
| 取消关注的旧请求遇到同一人重新关注 | 保留新一代订阅 | 4、7 |
| 后端或桶前缀被改，旧本地状态仍在 | 在写入前阻止混用，不把缓存带到新目标 | 3、7 |

## 一、让指定目录成为唯一的手写笔记入口

**文件**　修改 `traceleaf`、`src/{cli,context,bootstrap}.py`、`src/commands/help.sh`、`src/archive/changes.py`、`src/storage/snapshot.py`、`src/search/qmd.py`、`locks/{requirements,intel}.{in,txt}`、`skills/traceleaf/{SKILL.md,scripts/traceleaf}`、`README.md`、`GUIDE.md`。移除 `src/{commands/add,core/documents,adapters/documents,archive/documents}.py`。

**接口**　`Paths.documents: Path` 指向 `paths.local / "documents"`。新增 `src/archive/scope.py` 的 `managed_page(paths, path: Path) -> bool`，盘点、同步和检索共用目录规则。

- [ ] 把 `tests/import_unit.py`、`tests/documents.py` 改成目录行为测试。更新 `tests/{help,skill,hourly_sync,integration,boundaries}.py` 的相关断言和输入。两个同内容不同路径的文件应分别保留，禁止写入额外来源头。

```python
def test_managed_notes_only(self):
    self.assertEqual(self.indexed_paths(), {"documents/a.md", "documents/项目/b.md"})
    self.assertEqual(self.synced_notes(), self.indexed_paths())
    self.assertEqual(self.read_back("documents/a.md"), self.original_bytes)
    self.assertEqual(self.search_note("a.md")["time_basis"], "unknown")
```

- [ ] 先运行 `"$PY" -I -B tests/import_unit.py`，确认外部导入仍可调用或目录限定断言失败。测试夹具同时放入隐藏页、外部页、软链、PDF 和未注册子目录。
- [ ] 让 `init` 创建笔记目录，`status` 打印绝对路径。清理导入分派、参数、`TL_CALLER_DIR`、帮助和 Skill 示例。去掉 MarkItDown 和专用于转换的依赖，显式锁定仍需的 cryptography。仅允许受管集合进入 QMD，检查透传命令不能添加外部集合。保留来源采集和 `documents` 检索解析。
- [ ] 重跑 `tests/import_unit.py` 和 `tests/documents.py`，要求通过。用真实 QMD 验证外部唯一关键词零命中，直接修改笔记后可检索新正文，`contact add` 继续工作。
- [ ] 独立审阅目录范围、依赖锁和命令变更，记录检查点。

## 二、先用内存后端固定存储契约

**文件**　新增 `src/storage/base.py`、`tests/store_contract.py`、`tests/memory_store.py`，更新 `tests/run.py`。内存实现只存在于测试中。

**接口**　`Token = str`，令牌只做相等判断。`Value` 包含 `data: bytes` 与 `token: Token`。`Missing` 与 `Unchanged` 为不同的结果类型。统一错误为 `Conflict`、`OutcomeUnknown`、`StoreError`，上层无需识别 SDK 或子进程异常。

```python
class ObjectStore(Protocol):
    def read(self, key: str, if_changed_since: Token | None = None) -> Value | Missing | Unchanged: ...
    def read_many(self, keys: Iterable[str]) -> Iterator[tuple[str, bytes]]: ...
    def is_empty(self) -> bool: ...
    def batch(self) -> WriteBatch: ...

class WriteBatch(Protocol):
    def put_immutable(self, key: str, data: bytes) -> None: ...
    def replace_if(self, key: str, expected: Token | Missing, data: bytes) -> Token: ...
```

- [ ] 写三种后端共用的契约用例。要求同名同内容可重试、同名异内容拒绝、批次失败不改当前值，旧令牌不能覆盖新数据。

```python
def test_two_writers(self):
    old = self.store.batch().replace_if("current", Missing(), b"A")
    new = self.store.batch().replace_if("current", old, b"B")
    with self.assertRaises(Conflict):
        self.store.batch().replace_if("current", old, b"C")
    self.assertEqual(self.store.read("current").data, b"B")
    self.assertIsInstance(self.store.read("current", new), Unchanged)
```

- [ ] 执行 `"$PY" -I -B tests/store_contract.py`，确认尚无可用实现。
- [ ] 实现协议、内存后端和故障注入。可分别模拟写入前失败、写入后丢应答、延迟到达和读取失败。批次只允许一次条件替换。
- [ ] 重跑同一命令，要求并发新建和替换都只有一个成功，成功时关联对象全部可读。
- [ ] 记录可复用的存储契约检查点。

## 三、用一份加密清单实现当前快照

**文件**　新增 `src/sync/repository.py`、`src/sync/binding.py`、`tests/repository.py`。修改 `src/storage/{crypto,paths,layout,manifest}.py` 和 `tests/run.py`。

**接口**　`SnapshotRepository(store, vault, binding)` 提供 `load(cache: Manifest | None, *, create: bool) -> Current | None`、`changes(previous: Current | None, current: Current) -> Delta`、`blobs(delta: Delta) -> Iterator[tuple[bytes, bytes]]`、`begin(current: Current) -> Draft`。`Draft.put(ciphertext: bytes) -> str` 返回密文摘要。`Draft.publish(changes: dict[bytes, str | None], operation_id: str) -> Current` 使用打开该批次时的令牌。

- [ ] 编写 `tests/repository.py`，固定变更映射、归档隔离和失败行为。使用两个客户端同时创建，重读后得到同一归档 ID。拒绝旧格式、已绑定目标丢失、归档 ID 不符、换桶前缀、密钥错误、重复字段和对象损坏。

```python
def test_single_hour_delta(self):
    self.assertEqual(self.delta.changed.keys(), {self.changed_hour})
    self.assertEqual(self.delta.removed, set())
    self.assertEqual(self.body_reads, [self.changed_digest])
    self.assertEqual(self.idle_body_reads, [])
```

- [ ] 执行 `"$PY" -I -B tests/repository.py`，确认当前尚不能通过内存后端恢复快照。
- [ ] 按冻结设计编码 `current`，包含格式号、归档 ID、写入随机编号、`entries` 与 `receipts`。使用独立关联数据认证清单。记录按密文 SHA-256 寻址，原小时路径继续用于 Vault 认证。只对未绑定、确认空且允许写入的目标条件创建空清单，竞争时重新认证胜方。已绑定后缺失清单、密钥不匹配、读取失败均停止操作。
- [ ] 将本机绑定、实例 ID 与可丢弃缓存分开保存。身份由后端类型及规范化目标决定，排除凭证。扩展带认证的 `Manifest` 保存实际已应用令牌及映射。保留指纹、小时摘要和完整校验回退。绝不上传本地清单。
- [ ] 重跑 `tests/repository.py`，确认首次全量、后续增量、空闲零正文读取、无变更零发布和损坏即停。审阅远端字节，确保没有原始路径或正文泄露。
- [ ] 记录当前快照实现检查点。

## 四、用回执替换历史查询

**文件**　新增 `src/sync/receipts.py`、`tests/receipts.py`，修改 `src/sync/recovery.py`、`src/sources/wecom/{contacts,catalog}.py` 和 `tests/run.py`。

**接口**　`Pending.prepare(operation: Operation, expected: Token) -> None`、`Pending.recover(current: Current) -> Decision`、`Pending.clear() -> None`。`Operation` 记录归档 ID、安装 ID、操作类型、操作 ID 及可选的基线差量与订阅代次。`Decision` 为已确认、未生效或需先使旧令牌失效。

- [ ] 在 `tests/receipts.py` 用前两项建立的内存后端模拟下列场景，加入旧请求在超时后迟到、响应丢失后有其他作者提交、同名机器远端改回旧值和本地基线已变。

```python
def test_lost_reply_followed_by_another_writer(self):
    self.assertEqual(self.recovered_base, self.first_publish)
    self.assertEqual(self.local_after_conflict, self.offline_edit)
    self.assertEqual(self.remote_after_conflict, self.other_edit)

def test_remove_then_resubscribe(self):
    self.assertEqual(self.current_generation, self.new_generation)
    self.assertEqual(self.replayed_deletions, 0)
```

- [ ] 运行 `"$PY" -I -B tests/receipts.py`，确认现有依赖 Git 祖先判断的路径无法处理上述故障。
- [ ] 条件发布前持久化带认证的未决操作。每个安装实例最多一笔，其他实例的回执原样保留。已确认且旧基线匹配才补差量，随后继续正常冲突判断。未确认且令牌未变时，先用原条件只刷新随机编号，竞争后重新读取。结果仍不明时保留待确认记录并退出。
- [ ] 取消关注时固定联系人 ID 与 `generation`，确认成功就结束重试。代次不同则保留新关注。维护命令不能覆盖未收尾的归档回执，只读预览不能为恢复而写远端。
- [ ] 重跑 `tests/receipts.py`，要求所有故障注入场景通过，验证错误密钥与本地待确认记录损坏均不会错误推进基线。
- [ ] 记录恢复逻辑检查点。

## 五、让 Git 只负责存储与条件更新

**文件**　修改 `src/storage/git.py` 和 `tests/git_paths.py`，复用 `tests/store_contract.py`。

**接口**　`GitStore(git: Path, env: dict, root: Path, remote: str)` 实现任务二的 `ObjectStore`。临时仓库中的 `main` 提交 ID 用作令牌。

- [ ] 在临时裸仓库运行存储契约，加入两个独立客户端、错误分支、异常文件类型和推送失败用例。

```python
def test_one_push_per_batch(self):
    self.assertEqual(self.push_count, 1)
    self.assertEqual(self.remote_parent, self.expected_token)
    self.assertEqual(self.current_bytes, self.sent_bytes)
```

- [ ] 执行 `"$PY" -I -B tests/git_paths.py`，确认旧实现无法通过新存储契约。
- [ ] 沿用裸仓库、临时索引与批量读对象。未变化时仅查询分支。每个新提交严格从预期的远端提交追加，按显式预期值条件更新分支。拒绝无条件覆盖。把分支竞争、结果未知与确定失败分开返回。
- [ ] 重跑 `tests/git_paths.py`，确认并发冲突不覆盖胜方、一个批次只推送一次。同步切换后移除旧 `diff-tree`、祖先查询和本地 applied 引用逻辑。
- [ ] 记录 Git 存储契约检查点。

## 六、接入 S3 并复用同一契约

**文件**　新增 `src/storage/s3.py`、`tests/s3_store.py`、`tests/s3_live.py`。修改 `src/bootstrap.py`、`locks/{requirements,intel}.{in,txt}` 和 `tests/run.py`。

**接口**　`S3Store(client, bucket: str, prefix: str)` 实现任务二的 `ObjectStore`。通过装配层注入 Boto3 客户端，ETag 作为不透明令牌。

- [ ] 用模拟客户端固定请求参数和错误映射。真实服务验收单独运行相同契约，默认测试不访问云端。

```python
def test_conditional_put(self):
    self.assertEqual(self.create_args["IfNoneMatch"], "*")
    self.assertEqual(self.update_args["IfMatch"], self.previous_etag)
    self.assertEqual(self.list_calls_during_incremental_sync, 0)
    self.assertFalse(self.initialized_after_403)
```

- [ ] 运行 `"$PY" -I -B tests/s3_store.py`，确认新后端尚未实现。
- [ ] 固定支持条件写入的 Boto3 及传递依赖，用 SDK 凭证链和可选 profile。只在首次确认空目标时列前缀。对已存在的不可变对象核验相同字节。所有上传确认后再替换清单。清单的 412、条件竞争 409、403 和超时分别走冻结设计的错误路径。
- [ ] 重跑 `tests/s3_store.py`。在隔离的 AWS S3 通用桶测试前缀执行 `"$PY" -I -B tests/s3_live.py`，要求两客户端并发创建、旧条件拒写、写后读取及无 Git 环境通过。测试程序仅在显式指定的测试前缀下新建随机子前缀，未配置测试目标时报告未执行，不能计作通过。
- [ ] 记录模拟测试与真实服务验证各自的结果。

## 七、统一装配并切换所有使用方

**文件**　修改 `config.example.json`、`src/{config,context,bootstrap,cli}.py`、`src/app/wiring.py`、`src/core/pipeline.py`、`src/commands/{wecom.py,help.sh}`、`src/sync/{engine,recovery,repack}.py`、`src/storage/{snapshot,layout,manifest,paths,git}.py`、`skills/traceleaf/{SKILL.md,scripts/traceleaf}`、`README.md`、`GUIDE.md`、`ARCHITECTURE.md`、`CHANGELOG.md`。

**接口**　`Config.storage: GitConfig | S3Config | None`。Git 取 `url`，S3 取 `bucket`、`prefix`、`region`、可选 `profile`。`build_store(ctx: Context) -> ObjectStore` 仅由远端装配路径调用。`SyncEngine(snapshot, vault, repository)` 消费任务三、四的接口，保留 `archive(*, full=False, collect=None)`、`edit_catalog(name, edit)`、`compress(apply)`。

- [ ] 在 `tests/{boundaries,architecture,extensions,recovery_unit,hourly_sync,lark_sync,compression,integration,help,skill,watch}.py` 替换依赖旧 Git 结构的断言。更新 `tests/lark.py` 的配置夹具。用同一批合成数据运行 Git、模拟 S3 的双机流程。把 `tests/organize.py` 中仍适用的认证失败断言移入 `tests/repository.py`，移除旧格式整理测试及对应的测试注册。

```python
def test_retry_does_not_collect_again(self):
    self.assertEqual(self.attempts, 4)
    self.assertEqual(self.collect_calls, 1)
    self.assertEqual(self.recovered_notes, self.expected_notes)

def test_maintenance_is_isolated(self):
    self.assertEqual(self.applied_after, self.applied_before)
    self.assertNotIn(self.local_draft, self.remote_entries)
```

- [ ] 执行 `"$PY" -I -B tests/run.py --unit`，确认尚未切换的旧装配和新协议不匹配。
- [ ] 统一配置、状态、联系人缓存、后台任务和错误标签。拒绝非空旧 `repo`、混配和错误目标。仅 Git 模式要求 Git，S3 模式不下载或启动 Git。仅本地时 `run` 等同 `collect`。移除旧平铺格式的 `organize`，保留当前快照的 `compress`，预览不写入。
- [ ] 串起读取与校验、恢复、合并、按需采集、暂存、条件发布、收尾、索引。首次、`--full`、缓存无效、未决写入或无法识别的记录删除均完整核验。仅在确认后保存本地应用状态，再清理待确认记录。竞争重读并重新合并，采集不重放。解除同步层对 Git 命令、SDK 和 Git 异常的依赖。同步更新 CLI 帮助、Skill、示例与升级边界。
- [ ] 运行 `"$PY" -I -B tests/run.py --unit` 及 `./runtime/python/bin/python3 -I -B tests/run.py`，要求注册套件全部通过。独立核对真实 S3 验收结果。记录空闲、仅改一小时、换机全量三种情况下的正文读取数、请求数、清单大小和传输量。对两后端比较恢复后的文件字节、名单及进度。
- [ ] 按冻结设计做最终审阅。明确记录未覆盖的外部环境、失败项及每次重写完整清单的成本。首版不因清理孤立对象改动既有归档。
