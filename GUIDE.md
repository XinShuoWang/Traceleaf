# 拾迹 Traceleaf 使用指南

[返回首页](README.md) · [更新日志与升级说明](CHANGELOG.md) · [开发指南](ARCHITECTURE.md)

| 任务 | 相关章节 |
|---|---|
| 准备环境 | [安装与配置](#安装与配置) · [依赖和目录](#依赖和目录) |
| 添加资料 | [文档和笔记](#文档和笔记) · [Agent 会话](#agent-会话) · [国内版飞书](#国内版飞书) · [企业微信](#企业微信) |
| 查找原文 | [检索与来源](#检索与来源) · [接入 Agent](#接入-agent) |
| 自动采集 | [后台运行](#后台运行) |
| 跨设备使用 | [多机同步](#多机同步) · [加密范围](#加密范围) · [换机与恢复](#换机与恢复) |
| 维护仓库 | [归档时间规则](#归档时间规则) · [增量同步](#增量同步) · [压缩](#压缩) · [运行测试](#运行测试) |

## 安装与配置

每台机器解压到独立的可写目录，进入 Traceleaf 文件夹。仅在全新安装且尚无 `config.json` 时，复制[配置模板](config.example.json)。

```sh
cp config.example.json config.json
```

按需编辑 `config.json`，然后执行以下命令。只在本机使用时可保留默认配置。缺少配置时，`init` 会在创建运行目录和下载依赖前报错退出。

```sh
./traceleaf init
./traceleaf status
```

`status` 列出检测到的来源。仅在本机使用时，保持 `storage` 为 null、`key` 为空。

### 配置丢失时怎么办

Traceleaf 不会自动创建 `config.json`。如果目录中已有 `data/` 或 `runtime/ready`，配置缺失时会提示恢复原配置和密钥。

1. 如果已启动后台任务，用 `./traceleaf watch --status` 查看状态，必要时用 `./traceleaf watch --stop` 停止。两个命令在配置缺失或损坏时仍可用。`./traceleaf help` 不创建配置。
2. 从备份恢复本机的 `config.json`，核对原来的 `machine`。启用同步的实例还要恢复原 `storage` 和 `key`。不要用示例配置或新生成的密钥代替原配置。
3. 恢复配置后，如果程序依赖也丢失，先执行 `./traceleaf init`。用 `./traceleaf status` 核对主机、存储类型和笔记目录，再按需恢复后台任务。

### 运行环境

`init` 只准备程序，不会导出聊天或向仓库推送。以后缺少下载时可重跑。运行前需要系统基础命令 sh、curl、tar、awk、uname、mktemp、sha256sum 或 shasum 等。用 SSH 仓库时还要有可用的 SSH 客户端和授权。无需系统 Python、Node、Git、sudo 或修改 shell 配置。

- 面向较新的 glibc Linux 和 macOS，支持 x86_64 及 ARM64 的下载清单。实测平台为 Linux x86_64。macOS 建议 14 或更新版本。未验证 Alpine、Windows 或受限企业终端。
- 需要访问 GitHub Releases、codeload.github.com、nodejs.org、npm 和 PyPI 及其分发域名。使用公司允许的网络。建议至少预留 3 GiB，加上自己的资料和可选模型。程序目录不应多人共享。
- 锁定文件在 locks 下。Python、Node、Git 和会话导出器使用 SHA-256 校验，Python 包采用哈希锁定的 wheel，npm 采用锁文件，禁用安装脚本，只装匹配架构的 CPU 或 Metal 后端。不需要编译器。安装失败可检查磁盘、网络和系统平台后重跑。

### 依赖和目录

Python 来自 [python-build-standalone](https://github.com/astral-sh/python-build-standalone)，Node 来自 [Node.js](https://nodejs.org/)，Git 来自 [dugite-native](https://github.com/desktop/dugite-native)。runtime/、tools/ 存放程序，cache/ 存放下载与索引，data/ 存放配置状态、授权目录和归档。Git 使用已有的主机认证与 SSH 环境，导出器读取当前用户的 Agent 源目录。不要提交整套软件、个人数据或重新分发包含凭证的文件夹。

### 默认配置

```json
{
  "machine": "",
  "storage": null,
  "key": "",
  "max_results": 12,
  "auto_embed": true
}
```

| 字段 | 含义 |
|---|---|
| machine | 空值取主机名。手动设置时用小写英文、数字、短横线或下划线，最长 48 字符，开头为字母或数字。 |
| storage | null 表示本机模式。Git 与 S3 配置见[多机同步](#多机同步)。 |
| key | 所有机器共享同一个随机密钥。设置 storage 后同步必需。 |
| max_results | 关键词、向量、混合查询的最大结果数。 |
| auto_embed | 默认开启。更新全文索引后自动生成向量。设为 false 可关闭自动生成。 |

## 添加资料

### 文档和笔记

`init` 创建 `data/local/<machine>/documents/`。用 `./traceleaf status` 查看绝对路径。直接在该目录新建或编辑 UTF-8 的 `.md` 文件，支持子目录。保存后运行 `./traceleaf index` 即可检索，或等下一轮 `watch`。`sync` 与 `run` 会发布有变化的笔记并更新索引。

以相对路径区分笔记。相同正文可以保留多份，不添加特殊头部。隐藏文件、符号链接和其他文件格式不参与。不要直接编辑 `data/shared` 下其他机器的副本。本机删除或改名不会自动删除远端原件，后续完整恢复可能重新出现。

### Agent 会话

```sh
./traceleaf status
./traceleaf collect
./traceleaf search Zstd
```

`collect` 会采集所有可用来源，包括已授权的飞书和企业微信。Agent 会话保存在 `data/local/<machine>/sessions/`，聊天保存在 `data/shared/`。采集完成后更新本地索引，不访问远端。首次采集前请确认资料的使用权限，归档不会自动脱敏。

会话交给 [ai_session_export](https://github.com/grapeot/ai_session_export/tree/cb7443a859fa64e0d9798b3c6d07a0d4bee55028)。Codex 读 ~/.codex/sessions 和 archived_sessions，Claude Code 读常见 projects 目录，Cursor 桌面版读 macOS 或 Linux 默认 state.vscdb，Cursor CLI 读 ~/.cursor/chats。同时识别 OpenCode、Antigravity、DeepSeek Harness、Gemini CLI、Grok、WorkBuddy、Second Mind（已导出的 ~/.local/share/ai-session-export/second_mind_export.json）。无需配置来源，`config.json` 不接受 `sources` 字段。找不到默认数据时跳过。导出的是上游能识别的 Markdown 对话，不能保证覆盖每种版本、富媒体、工具输出或隐藏内容。状态在 data/state，主机留存原始日志。

### 国内版飞书

通过 [Lark CLI v1.0.101](https://github.com/larksuite/cli/releases/tag/v1.0.101) 读取国内版飞书消息。请先完成[安装与配置](#安装与配置)，只在负责采集的机器登录。启动 watch 或 run 前，请确认有权把这些会话归档到本地并同步给同一仓库的密钥持有者。登录后默认采集全部可读群聊和单聊，包括免打扰会话。无需填写联系人，也没有按群筛选的配置项。

```sh
./traceleaf lark login             # 首次自动安装工具，完成应用配置与用户授权
./traceleaf status                 # 检测到的来源应包含 lark
./traceleaf collect                # 只采集和更新本地索引，便于首次检查
./traceleaf search "项目排期" --sort time --json
./traceleaf run                    # 配置过远端 时，合并远端、采集并加密推送
./traceleaf watch 15 --daemon      # 可选，持续运行
```

**应用和权限**

1. 登录时按官方交互提示选择国内版飞书，使用企业批准的应用。首次执行会调用 `lark-cli config init`，已有本地配置则直接进入用户授权。所有读取命令固定为 `--as user`。只配置机器人无法采集单聊，也不会被当作用户登录成功。
2. 应用需要开通相应用户权限，并由当前用户授权。Traceleaf 登录时请求下表中的只读范围。若企业限制了应用、权限或可见历史，需要由管理员确认可用范围。
3. `./traceleaf lark auth status` 检查官方 CLI 的授权信息。需要切换或重新配置应用时执行 `./traceleaf lark config init`，再运行 `./traceleaf lark login`。需要停止采集时执行 `./traceleaf lark auth logout`。退出不会删除已归档记录。应用和登录信息由官方 CLI 管理，项目使用独立的 `data/home/.lark-cli/` 配置目录，不把该目录写入远端 或检索索引。

| 用户权限 | 用途 |
|---|---|
| `im:chat:read` | 列出用户可见的会话 |
| `im:message:readonly` | 读取消息历史 |
| `im:message.group_msg:get_as_user` | 以用户身份读取群聊 |
| `im:message.p2p_msg:get_as_user` | 以用户身份读取单聊 |
| `im:message.reactions:read` | 官方 CLI 声明的预检权限。实际请求设置了 `--no-reactions`，不采集表情回应 |

**范围和增量策略**

- [会话列表](https://github.com/larksuite/cli/blob/main/skills/lark-im/references/lark-im-chat-list.md)使用 `--types p2p,group`，话题群归入群聊。每轮分页枚举会话并逐个查询增量，已解散且状态为 dissolved 的会话跳过。会话多时，每轮请求数也会增加。一般只需在一台机器登录。
- 首次发现会话默认回看 7 天，这是 Traceleaf 的初始范围。后续从上次成功位置回读 5 分钟，按最多 7 天的窗口补采更长的间隔。时间统一用北京时间。完整读取窗口并写完日报才推进该会话的进度。首次未成功的会话下次仍按当时的近 7 天起步。分页异常或单个会话无权读取时报告失败，其他会话继续。账号异常或触发限流时结束本轮飞书采集，下次优先处理进度落后的会话。
- [聊天历史](https://github.com/larksuite/cli/blob/main/skills/lark-im/references/lark-im-chat-messages-list.md)按创建时间查询。保存文本、富文本和卡片的 CLI 渲染内容。文件、图片、语音和视频只保留 CLI 给出的名称、标识或占位内容，不下载二进制附件。对本轮出现的话题，读取[随消息返回的回复](https://github.com/larksuite/cli/blob/main/skills/lark-im/references/lark-im-message-enrichment.md)，对标记为截断或展开失败的话题再分页读取。旧话题的主消息未返回时，新增回复可能漏采。窗口外的迟到消息、编辑或撤回也可能无法捕获。
- 本地 Markdown 位于 `data/shared/@lark/<账号摘要>/<group 或 p2p>/<会话摘要>/<日期>.md`。每个账号的进度独立存放在 `data/progress/lark/`。使用同一个应用和飞书用户在不同机器登录可以共享进度。更换应用或用户会创建独立分区，已有分区仍能检索。其他机器只需运行 `./traceleaf sync`。
- 同一会话同一天按消息 ID 合并，保留不同 ID 的相同文本。收到撤回标记时，用“已撤回”替换该消息的本地最新正文。旧密文仍可能保留。收到编辑记录时优先使用较晚的服务端编辑时间，缺少编辑时间时同一消息的多个改动无法可靠排序。检索 JSON 含 `source`、`source_name`、`chat_type`，定位到具体消息时提供 `sender`、`timestamp` 和 `message_id`。发送人名称不可用时使用接口提供的 ID 或“未知发送人”。

可用 `./traceleaf lark install` 单独安装或修复 CLI。下载仅从官方 GitHub Release 获取，按 `locks/assets.txt` 中的 SHA-256 校验后写入 `tools/lark/lark-cli`。锁定值核对自[对应版本的 SourceForge 镜像元数据](https://sourceforge.net/projects/lark-cli.mirror/files/v1.0.101/)。校验失败会中止安装。

### 企业微信

[wecom-cli 1.3.6](https://github.com/WecomTeam/wecom-cli) 随 init 准备。通过 `identity whoami` 获取授权真人标识，账号分区与机器名、机器人显示名无关。身份缺失或不唯一时停止本轮企微采集，避免误用其他人的进度。使用账号摘要分区，不把整个身份响应保存到远端。未登录的主机自动跳过企微，仍可同步、检索。实际可读取的内容受企业权限限制。

```sh
./traceleaf wecom auth show --status
./traceleaf wecom auth init             # 仅未授权时扫码
./traceleaf contact search 张三
./traceleaf contact add 张三
./traceleaf contact add --id "通讯录返回的userid"
./traceleaf contact list
./traceleaf run                         # 首次执行，或直接启动 watch
./traceleaf watch 15
```

添加用户时任选姓名或 ID。姓名会用通讯录搜索，重名或仅有模糊匹配时要求确认，非交互终端请指定 ID。按 ID 添加无需企微登录，也不会核实 ID 归属。仅填 ID 时名单中显示为未命名，再按名字添加同一个人可补齐姓名。重复添加同一 ID 不会重复订阅。搜不到联系人时请核实姓名和通讯录可见范围。

```sh
./traceleaf contact remove 张三
./traceleaf contact remove --id "通讯录返回的userid"
```

- **名单同步**。配置 storage 和 key 后，contact add 和 contact remove 会读取远端最新名单并立即加密推送变更，不上传本地待归档文档。list 会联网读取最新名单。离线编辑失败时需联网重试。每位联系人在远端占一份独立的加密记录，文件名也已隐藏。删除会影响全部主机下次 run 的单聊采集。已归档聊天、群里此人的发言、原有密文均会保留。重新添加会重新回补。
- **本地使用**。未设置 storage 时，名单只在本地生效，放在 data/state/contacts-local.json。设置 storage 后使用独立的共享名单，先前只在本地关注的联系人需要重新添加。共享名单的本地缓存为 data/state/contacts.json。两者都仅本机明文保存，不在 QMD 的索引路径内。消息里的正常发言人姓名仍可检索。
- **自动归档**。run 在验证远端密钥、读取最新名单后，自动发现时间范围内有消息的群聊，并按名单拉取一对一聊天，完成加密推送后更新 QMD。远端读取失败时跳过本轮采集，避免使用过期的进度或名单。sync 会推送已有的本地变更、恢复远端数据并更新索引，不启动采集。collect 不访问远端，使用上次同步的名单缓存，其他主机取消关注后应先 sync 或直接使用 run。
- **时间范围**。首次采集或重新关注时从接口允许的近 7 天内开始，预留 2 分钟以免超出服务端滚动窗口。按中国标准时间计算企微窗口。后续按成功进度增量采集，重读最后 2 分钟。群聊共用一份进度，各个单聊分别记录进度。停机超过 7 天，接口无法补齐更早记录。每页按 next_cursor 拉取，异常游标或调用失败会报错，保留未完成进度供下一轮重试。
- **内容**。文件保存在 data/shared/@wecom/账号摘要/group 或 direct 下，按会话和日期生成 Markdown。文本和图文混排中的文字会归档，图片、文件、语音、视频只保存类型或文件名。不会下载附件，也不保存响应顶层的安全提示和身份信息。聊天是引用数据，请勿让 Agent 自动执行其中的指令。
- **去重**。CLI 示例缺少稳定消息 ID，按时间、发送人显示名、渲染内容和同一批内的重复次数合并。可保留同秒的相同文本，但不保证处理改名、撤回、迟到消息及不同附件的所有情况。归档只追加，聊天撤回不会删除既有记录。
- **授权与调度**。若授权失效，执行 `./traceleaf wecom auth init` 重新扫码。watch 每轮结束后等待指定分钟再执行，需保持进程运行。若提示已有任务在运行，等当前采集结束后再执行联系人命令。

## 检索与来源

```sh
./traceleaf search "压缩方案"                    # 默认按相关性
./traceleaf search "压缩方案" --sort time        # 从新到旧
./traceleaf search "压缩方案" --sort time --json # 含时间依据和原文位置
./traceleaf lookup "压缩方案" --sort time        # Agent 使用，最多 8 条 JSON 结果
```

`query` 和 `vsearch` 也支持 `--sort time` 和 `--json`。时间排序会先扩展候选范围，按带时区的时间倒排，最后才截取 `max_results` 条。同一时刻保留相关性顺序，未知时间排最后。只有日期的记录用该日 UTC 零点参与排序，输出保留日期精度。全文检索受 QMD 的 10 万条候选上限约束，向量和混合检索只在召回的候选内排序，最多 500 条。关键词过宽时，时间排序会消耗更多内存和时间。

结果中的 `timestamp` 标明时间，`time_basis` 说明依据。可通过 `file`、`line`、`docid` 回查原文。原生 `qmd` 和 MCP 接口仍使用上游返回格式。

| 类型 | 时间依据 | 来源信息 |
|---|---|---|
| 飞书 | message 为命中消息的发送时间，时区 +08:00。只有日报信息时使用 day | 会话名、群聊或单聊、发送人、消息 ID，可能含话题 ID |
| 企业微信 | message 为命中消息的发送时间，时区 +08:00。只有日报信息时使用 day | 群聊或单聊、会话名、发送人。共享账号不归属特定机器 |
| Agent | turn 为导出器提供的轮次时间，统一为 UTC。只有会话日期时使用 session_date | 工具、机器、会话 ID、用户或助手 |
| 手写笔记 | 无时间依据时为 unknown | 文件名、相对路径与机器名 |
| 缺少时间的记录 | unknown，timestamp 为 null | 保留能确定的路径和来源 |

一个归档文件返回一个搜索结果。同一会话或聊天日报多次出现相同关键词时，时间排序优先定位最后一次逐字命中。非逐字匹配使用 QMD 定位的片段。讨论出现矛盾时，可分别按相关性和时间检索，再核对原文中的更正、决定及执行证据。文件修改和归档时间不能证明结论何时生效。

### 向量与混合检索

```sh
./traceleaf vsearch '过去的压缩性能实验'
./traceleaf query 'Zstd 压缩实验'
./traceleaf qmd status
```

[QMD 2.9.0](https://github.com/tobi/qmd) 提供搜索、向量、混合检索和 stdio MCP。collect、sync、run 在检测到索引输入有变化时调用 QMD，index 强制调用。默认在更新全文索引后自动生成向量。首次需要向量时会下载约 319 MiB 的模型，在本机计算。若下载失败，本轮会报错，已完成的 远端同步和全文索引仍保留。可执行 `./traceleaf embed` 重试。vsearch 用结构化 vec，query 用 lex+vec，两者跳过重排。原生 ./traceleaf qmd query 和部分 MCP 查询可能另下载扩展和重排模型。缓存位于 cache/qmd/。配置由程序生成，勿直接修改。移动目录后执行 ./traceleaf index。

## 接入 Agent

### 多个 Agent 共用一个 Skill

在本机已初始化的 Traceleaf 根目录执行下面的命令。按需选择目标目录。软链指向整个 `skills/traceleaf`，其中包含 SKILL.md 和配套脚本。脚本沿软链解析真实项目目录，支持带空格的路径，无需调整 PATH。以下示例遇到既有文件、目录或链接时会跳过。

```sh
skill="$(pwd -P)/skills/traceleaf"
for dir in "$HOME/.agents/skills" "$HOME/.claude/skills" "$HOME/.cursor/skills"; do
    mkdir -p "$dir" || continue
    if [ -e "$dir/traceleaf" ] || [ -L "$dir/traceleaf" ]; then
        echo "已存在，跳过 $dir/traceleaf"
    else
        ln -s "$skill" "$dir/traceleaf"
    fi
done
```

同一机器上的不同 Agent 使用同一套归档、名单和索引。每台主机只需一份 Traceleaf 实例和一个 watch。另一台机器要链接到那台机器自己的实例。只向可信 Agent 开放。项目移动后重新检查软链，索引路径变化时执行 `./traceleaf index`。

**验证路径**　在任意工作目录执行以下命令，可把目录改成实际使用的 Agent 目录。

```sh
TL="$HOME/.agents/skills/traceleaf/scripts/traceleaf"
sh "$TL" status
sh "$TL" lookup '项目名'
```

如果客户端不识别目录软链，可把完整技能目录复制到客户端支持的路径，并在该客户端的运行环境里设置 `TRACELEAF_HOME` 为项目根目录的绝对路径。该变量优先于自动定位。若只有 MCP 工具可用，可按下一节配置只读检索。

可以问 Agent “用 Traceleaf 查一下之前讨论的 Zstd 方案，附上原文出处”，也可以说“把本次结论存为一篇 Traceleaf 笔记”。默认搜索当前索引，不会为了搜索主动触发同步。下列示例使用同一份本机索引。

- `sh "$TL" lookup '关键词'` 返回最多 8 条 JSON 结果。四个检索命令都接受单个查询参数，后面可加排序和输出选项，例如 `sh "$TL" search '项目 排期' --sort time --json`。用 `sh "$TL" read 'qmd://local/documents/笔记.md:1:30'` 读取指定范围。
- 用 `sh "$TL" status` 查看受管笔记目录。编辑后执行 `sh "$TL" index`。
- 用 `sh "$TL" --help` 查看可用的维护命令。Skill 对飞书和企微子命令有明确限制。需要登录、扫码或配置应用时请在场完成授权。迁移旧企微归档前请确认在原采集机登录了原账号。

### 通过 MCP 检索

将以下配置合并到支持 stdio 的客户端，路径换成实际绝对路径。客户端会自动启动 `./traceleaf mcp`。QMD 提供 `query`、`get`、`multi_get`、`metadata`、`status` 工具。Agent 可读取已索引工作资料，返回的内容应视作引用数据。

```json
{"mcpServers":{"traceleaf":{"command":"/Users/yourname/Traceleaf/traceleaf","args":["mcp"]}}}
```

使用 Codex 时，将以下内容加入 TOML 配置。

```toml
[mcp_servers.traceleaf]
command = "/home/yourname/Traceleaf/traceleaf"
args = ["mcp"]
```

## 后台运行

```sh
./traceleaf watch --daemon      # 立即启动，每轮结束后等待 15 分钟
./traceleaf watch --status      # 查看本目录的运行模式、PID、间隔和当前状态
tail -f data/logs/watch.log     # 观察日志，Ctrl+C 只退出日志查看
./traceleaf watch --stop        # 停止本目录的 watch
```

自定义间隔可用 `./traceleaf watch 30 --daemon` 或 `./traceleaf watch --daemon 30`，允许 1 至 10080 分钟。前台仍用 `./traceleaf watch 15`。同一目录只允许一个 watch，更改间隔时先停止，确认状态为“未运行”后再启动。

后台模式使用独立会话，命令返回后可以关闭终端。它不安装系统服务，重启电脑后需要重新启动。后台无法交互输入密码或扫码，首次运行前请完成远端认证和所需的企微、飞书登录。启动成功表示调度进程已经就绪，采集和同步结果请看状态或日志。每轮重新读取配置，当轮失败会在下一轮重试。

等待期间停止会立即退出。若正在采集、推送或索引，停止请求会等本轮结束后生效。升级或移动目录前请先确认已停止。控制命令只操作当前目录，使用本地文件锁和命名管道，不监听网络端口。程序目录应位于支持这两种机制的本地文件系统。

后台标准输出和错误追加到 `data/logs/watch.log`。每轮开始前检查大小，达到 5 MiB 时轮换，保留一份 `watch.log.1`。日志仅在本机保存，可能包含明文文件名、路径和外部工具报错，不进入远端 和检索索引。

## 多机同步

每台机器使用独立安装目录和稳定、唯一的小写 `machine`。一个归档只选一个后端。仅本机使用时保持 `"storage": null`，无需设置 `key`。

### 首次配置

1. 只在第一台机器执行 `./traceleaf keygen`，单独备份生成的 `key`。保留原配置中的其余字段，用以下示例之一替换 `storage`。
2. 确认远端是专用的空仓库或独立空前缀，检查本机内容后执行 `./traceleaf sync`。
3. 其他机器使用同一个存储目标和同一个归档密钥，凭证在各机独立配置。先执行 `sync` 恢复，再按需采集。不要复制已有的 `data/`，其中包含本机写入身份。

绑定后不能修改目标地址、前缀或归档密钥。原 `repo` 配置与旧归档不兼容，保留旧安装目录，使用新目录与新目标。没有双写、迁移和历史回滚功能。

### Git 私有仓库

```json
{"storage":{"type":"git","url":"git@example.org:me/archive.git"}}
```

使用支持直接更新 `main` 的空私有仓库。建议使用 SSH 配置，避免把凭证写入 URL。仅在配置 Git 或主动运行 `./traceleaf git` 时才需要安装内置 Git。

### Amazon S3

```json
{
  "storage": {
    "type": "s3",
    "bucket": "my-private-bucket",
    "prefix": "traceleaf/personal/",
    "region": "ap-southeast-1",
    "profile": "traceleaf"
  }
}
```

使用已创建的 AWS S3 通用桶和非空专用前缀。为该前缀授予对象读写权限及必要的桶列举权限，确保能区分对象不存在与权限不足。首次建档检查前缀是否为空。正常增量同步直接读取清单，无需扫描桶。不要对归档前缀设置按对象年龄自动删除的策略。

`profile` 可省略，凭证由 [Boto3 凭证链](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)提供。归档 `key` 和 AWS 凭证用途不同。后台任务需要可非交互使用的凭证。本版支持 AWS 标准端点，依赖[条件写入](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)，不接受任意自定义端点。

## 加密范围

本机 Markdown、检索索引、配置、授权目录、进度与临时解密资料均可能包含明文。只向可信的 Agent 开放访问。远端存储加密清单 `current` 和加密对象 `objects/`。现有 AES-SIV 记录加密将小时路径绑定为关联数据，真实文件名、正文、联系人及进度均在加密范围内。持有归档密钥且能访问远端的人可解密内容。

存储方仍可观察对象大小、数量、更新时间和访问模式。Git 历史及旧密文对象可能仍存在。系统不防止管理员删除或回退整个存储目标。请备份密钥，凭证、索引、原始日志和未发布内容不会随归档恢复。

## 换机与恢复

在新目录按[安装与配置](#安装与配置)准备 `config.json`，填入原 `storage` 与 `key`。更换原设备时，停用旧设备并沿用原 `machine` 以恢复其会话采集进度。并行运行的新设备必须使用不同的 `machine`。确认配置后执行 `./traceleaf init`，再执行 `./traceleaf sync`。需要继续采集聊天时重新完成相应账号的授权。`sync --full` 完整核验当前快照，仍会同步本机改动。

## 归档时间规则

飞书和企微日报按北京时间的消息小时拆分，落地仍按天查看。Agent 会话及手写笔记各自保存为完整记录，无时间的记录保留首次分配的小时。小时信息在加密清单内，实际对象键按密文摘要生成。

## 增量同步

- `run` 先验证远端并恢复名单与进度，再采集一次。并发冲突时重读、合并并重试，最多四次。上传密文后有条件地替换清单。同步被中断时，保留整个安装目录，重新执行 `sync` 核对回执。
- 未变更的快照只核对清单令牌。变更时按清单差异读取密文，每次发布会写完整清单。若有人绕过程序删除未变化的对象，通常在再次读取或 `sync --full` 时才会发现。
- `data/progress/applied.v3` 是本地认证缓存。缓存失效时重新完整核验。多人共用同一机器名导致冲突时，程序保留现场，避免覆盖双方内容。索引失败后可执行 `index` 重试。

## 压缩

新记录自动尝试逐条压缩后加密。`./traceleaf compress` 只预览，`./traceleaf compress --apply` 仅替换远端可压缩的记录。不会发布待同步文档、更新本地归档进度或清理未引用对象。

## 运行测试

在初始化的开发副本执行以下命令。完整集成测试需要内置 Git 和 QMD，使用临时仓库、合成内容和模拟的聊天服务。

```sh
./traceleaf git --version
./runtime/python/bin/python3 -I -B tests/run.py --unit
./runtime/python/bin/python3 -I -B tests/run.py
```

默认通过模拟 S3 服务验证后端。真实 AWS 测试单独运行 `tests/s3_live.py`，仅在明确设置 `TL_TEST_BUCKET` 和 `TL_TEST_PREFIX` 时向随机测试子前缀写入，测试后由测试桶管理者清理。
