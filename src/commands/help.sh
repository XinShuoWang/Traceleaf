#!/bin/sh
# Help must work before the bundled Python runtime is installed.
set -eu
bold='' accent='' reset=''
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
    bold=$(printf '\033[1m')
    accent=$(printf '\033[36m')
    reset=$(printf '\033[0m')
fi

heading() { printf '\n%s%s%s\n' "$bold" "$1" "$reset"; }
entry() { printf '  %s%-16s%s%s\n' "$accent" "$1" "$reset" "$2"; }
usage() { printf '%s用法%s  ./traceleaf %s\n' "$bold" "$reset" "$1"; }

topic=${1-}
case "$topic" in
    ''|help|-h|--h|--help)
        printf '%sTraceleaf 0.14.0%s  拾迹 · 本地归档与检索\n\n' "$bold" "$reset"
        usage '<命令> [参数]'

        heading '开始使用'
        entry init          '准备好 config.json 后安装依赖'
        entry status        '查看数据来源、同步配置和索引状态'
        entry keygen        '生成多机同步密钥，仅在首台机器执行'

        heading '归档与同步'
        entry collect       '采集会话和聊天，仅更新本地归档与索引'
        entry sync          '同步已有归档，用 --full 完整核验远端快照'
        entry run           '采集并更新索引，配置远端后同时同步'
        entry watch         '定时执行 run，用 --daemon 在后台运行'

        heading '检索与阅读'
        entry search        '按关键词搜索，支持 --sort time 和 --json'
        entry vsearch       '按语义搜索'
        entry query         '结合关键词和语义搜索'
        entry lookup        '返回最多 8 条 JSON 结果，供 Agent 使用'
        entry read          '按搜索结果中的路径或文档 ID 读取原文'

        heading '聊天与工具'
        entry lark          '用 lark login 配置和登录国内版飞书'
        entry wecom         '调用企业微信 CLI'
        entry contact       '管理企业微信单聊关注名单'
        entry mcp           '启动 QMD 的 stdio MCP 服务'
        entry qmd           '查询受管 QMD 索引'
        entry git           '调用内置 Git'

        heading '索引与仓库维护'
        entry index         '强制更新本地索引'
        entry embed         '为已索引的内容生成向量'
        entry compress      '预览远端压缩效果，用 --apply 提交'
        entry migrate-wecom '迁移本机旧版企业微信归档与进度'

        heading '示例'
        cat <<'EOF'
  ./traceleaf index
  ./traceleaf search "项目排期" --sort time
  ./traceleaf watch --status

查看命令帮助  ./traceleaf help <命令>  或  ./traceleaf <命令> --help
EOF
        ;;
    search|vsearch|query|lookup)
        usage "$topic <搜索内容> [--sort relevance|time] [--json]"
        case "$topic" in
            search)  echo '按关键词搜索本地归档。' ;;
            vsearch) echo '使用向量按语义搜索本地归档。' ;;
            query)   echo '结合关键词和向量搜索本地归档。' ;;
            lookup)  echo '按关键词搜索，始终返回 JSON，最多 8 条结果。' ;;
        esac
        heading '选项'
        entry '--sort' 'relevance 按相关性排序（默认），time 按时间从新到旧'
        entry '--json' '输出 JSON，包含来源、时间依据和原文位置'
        heading '示例'
        printf '  ./traceleaf %s "项目排期" --sort time\n' "$topic"
        ;;
    watch)
        usage 'watch [分钟] [--daemon]'
        echo '立即执行 run，每轮结束后等待 1 到 10080 分钟，默认 15 分钟。'
        heading '选项'
        entry --daemon '后台运行，日志写入 data/logs/watch.log'
        entry --status '查看本目录的运行状态'
        entry --stop   '停止任务，正在执行的轮次会先完成'
        heading '示例'
        printf '  ./traceleaf watch 30 --daemon\n  ./traceleaf watch --status\n  ./traceleaf watch --stop\n'
        ;;
    sync|run)
        usage "$topic [--full]"
        if [ "$topic" = run ]; then
            echo '合并远端归档后采集、推送并更新索引。未配置远端时等同于 collect。'
        else
            echo '合并远端归档、推送本地变更并更新索引，不采集新内容。'
        fi
        heading '选项'
        entry --full '完整核验远端快照，保留采集进度'
        ;;
    contact)
        usage 'contact <操作> [姓名 | --id 用户ID]'
        heading '企业微信单聊'
        entry list   '查看关注名单'
        entry search '按姓名搜索企业通讯录'
        entry add    '按姓名或用户 ID 添加关注'
        entry remove '取消关注，保留已归档的聊天'
        heading '示例'
        printf '  ./traceleaf contact search 张三\n  ./traceleaf contact add --id "用户ID"\n'
        printf '\n配置远端后，名单变更会立即同步到共享仓库。\n'
        ;;
    lark)
        usage 'lark <操作>'
        heading '国内版飞书'
        entry login         '登录飞书，首次使用时自动安装并配置应用'
        entry 'auth status' '检查当前授权'
        entry 'auth logout' '退出登录，保留已归档的聊天'
        entry 'config init' '重新配置应用'
        entry install       '安装或修复 Lark CLI'
        printf '\n登录后，采集范围包括用户可读取的全部群聊和单聊。\n'
        ;;
    compress)
        usage "$topic [--dry-run | --apply]"
        echo '压缩远端当前快照中可缩小的记录。'
        heading '选项'
        entry --dry-run '只预览，不写入远端（默认）'
        entry --apply   '仅压缩远端记录，不上传本地待同步资料'
        ;;
    read)
        usage 'read <路径或文档ID>'
        heading '示例'
        printf "  ./traceleaf read 'qmd://local/documents/周会.md:1:30'\n  ./traceleaf read '#096b09'\n"
        ;;
    init)
        usage init
        echo '仅在全新目录缺少 config.json 时，先复制模板并按需编辑。'
        echo '  cp config.example.json config.json'
        echo '已有实例请恢复原配置和密钥。'
        echo '下载并校验项目依赖，不采集聊天或同步归档。'
        ;;
    status)  usage status; echo '查看主机名、数据来源、远端配置状态和本地索引。' ;;
    keygen)  usage keygen; echo '生成随机密钥并写入 config.json。请备份密钥，其他机器使用同一密钥。' ;;
    collect) usage collect; echo '采集全部可用来源并更新本地索引，不访问远端。' ;;
    index)   usage index; echo '强制更新本地索引，按 auto_embed 配置生成向量。' ;;
    embed)   usage embed; echo '为已索引的内容生成向量。首次运行可能下载模型。' ;;
    mcp)     usage mcp; echo '通过标准输入输出提供 QMD 检索服务，供 MCP 客户端调用。' ;;
    migrate-wecom)
        usage migrate-wecom
        echo '将旧版企微归档与进度迁移到当前授权账号。请在原采集机登录原账号。'
        ;;
    wecom|git|qmd)
        usage "$topic <参数...>"
        printf '参数将转交原生工具。初始化后用 ./traceleaf %s --help 查看详情。\n' "$topic"
        ;;
    *)
        printf '未知命令，请用 ./traceleaf --help 查看命令列表。\n' >&2
        exit 2 ;;
esac
