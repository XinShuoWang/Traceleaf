# 拾迹 Traceleaf

Traceleaf 把 AI 编程助手的会话、飞书和企业微信聊天、文档与笔记归档为本地 Markdown。你可以在终端里搜索，也可以让 Agent 查出某次讨论的时间、参与人和原文。

搜索在本机完成。需要跨设备使用时，可以选择 Git 私有仓库或 Amazon S3，加密同步归档、企微联系人名单和采集进度。

[使用指南](GUIDE.md) · [更新日志与升级说明](CHANGELOG.md) · [开发指南](ARCHITECTURE.md)

## 快速开始

在 macOS 或使用 glibc 的 Linux 上，将项目解压到可写目录，进入项目根目录。首次初始化需要联网下载依赖，无需预装 Python、Node 或 Git。建议至少预留 3 GiB 空间，另计归档和模型。

首次安装时，先在项目根目录复制[配置模板](config.example.json)，按需编辑 `config.json`。已有配置请跳过复制。**已有实例丢失配置时，请[恢复原配置和密钥](GUIDE.md#配置丢失时怎么办)。**

```sh
cp config.example.json config.json
```

准备好配置后再初始化。缺少 `config.json` 时，`init` 会在下载依赖前报错退出。

```sh
./traceleaf init
./traceleaf status
```

用编辑器打开 `status` 显示的笔记目录，新建 `周会.md`，写入「周会决定用 Zstd 压缩日志」。接着运行以下命令。

```sh
./traceleaf index
./traceleaf search Zstd
```

文件名和正文会原样保留。只试用关键词搜索时，在索引之前将 `config.json` 中的 `auto_embed` 改为 `false`，跳过向量模型下载。

随时运行 `./traceleaf --help` 查看命令总览，或用 `./traceleaf help search` 查看搜索选项和示例。

## 添加资料

| 来源 | 如何开始 | 采集范围 |
|---|---|---|
| [文档和笔记](GUIDE.md#文档和笔记) | 在 `data/local/<machine>/documents/` 里直接编辑 | 支持子目录中的 UTF-8 Markdown |
| [Agent 会话](GUIDE.md#agent-会话) | `./traceleaf status` | 自动检测 Codex、Claude Code、Cursor 等工具的默认数据目录 |
| [国内版飞书](GUIDE.md#国内版飞书) | `./traceleaf lark login` | 授权用户可读的全部群聊和单聊，包括免打扰会话 |
| [企业微信](GUIDE.md#企业微信) | `./traceleaf wecom auth init` | 自动发现活跃群聊，单聊通过 `./traceleaf contact add 张三` 加入关注名单 |

要采集会话和聊天，先用 `./traceleaf status` 查看已检测到的来源，再运行 `./traceleaf collect`。它会处理所有可用来源，首次采集飞书和企微时默认回看近 7 天。

**归档不会自动脱敏。** 采集前请确认资料的使用权限。本地 Markdown 和搜索索引以明文保存，首次同步前请检查归档内容。

## 搜索和核对原文

```sh
./traceleaf search Zstd                    # 按关键词搜索
./traceleaf search Zstd --sort time --json # 按时间倒排，查看时间依据和出处
./traceleaf vsearch '日志怎么压缩'          # 按语义搜索
./traceleaf query 'Zstd 压缩方案'           # 结合关键词和语义
```

想知道哪次讨论改变了决定，可以先按相关性查方案，再按时间查看后续更正。JSON 结果中的 `time_basis` 区分消息发送时间、文件修改时间和归档时间。详见[检索与来源](GUIDE.md#检索与来源)。

也可以[接入 Skill 或 MCP](GUIDE.md#接入-agent)，让 Agent 帮你查找资料。例如，“用 Traceleaf 查一下上次为什么选 Zstd，附上原文出处。”

## 同步与后台运行

只在本机使用时，保持 `storage: null` 和空密钥即可。需要多机共享时，按[多机同步](GUIDE.md#多机同步)配置一个后端和共享密钥。**新格式需要空仓库或独立空前缀，不支持旧归档格式。**

| 命令 | 作用 |
|---|---|
| `./traceleaf collect` | 采集并更新本地索引，不访问远端 |
| `./traceleaf sync` | 合并远端归档、推送本地变更并更新索引，不采集新会话 |
| `./traceleaf run` | 合并远端归档后采集，再推送并更新索引。未配置远端时等同于 `collect` |
| `./traceleaf watch --daemon` | 后台立即执行 `run`，每轮结束后等待 15 分钟再执行 |
| `./traceleaf watch --status` | 查看本目录的后台任务状态 |
| `./traceleaf watch --stop` | 停止本目录的后台任务 |

**请单独备份密钥。** 持有密钥且能读取远端的人可以解密全部归档。密钥丢失后无法仅凭远端恢复资料。详见[加密范围](GUIDE.md#加密范围)和[换机与恢复](GUIDE.md#换机与恢复)。

## 开发

[开发指南](ARCHITECTURE.md)介绍了模块边界、如何新增数据源以及多机合并规则。[测试说明](GUIDE.md#运行测试)列出了独立测试和集成测试的运行方式。
