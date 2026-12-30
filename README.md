# connector-github-multi

WorkBuddy 专用的**多账号 GitHub MCP 连接器**。

WorkBuddy 内置 GitHub 连接器走 OAuth 单账号授权，一个 `connector:github` 槽位只能绑定一个 GitHub 身份，换号要解绑重连、同时只能用一个。本连接器把多路复用做进一个 MCP server 内部：维护多组 `{name, token, baseUrl}`，每次工具调用通过 `account` 参数路由到对应身份，从而绕开单账号限制。

- 零第三方依赖，Python 3.9+ 标准库即可运行
- MCP stdio 传输，直接挂到 WorkBuddy 自定义连接器 / `~/.workbuddy/mcp.json`
- 支持 GitHub.com 与 GitHub Enterprise（`baseUrl`）

## 为什么需要它

WorkBuddy 内置连接器的本地实现是「预置 MCP 清单 + 加密 OAuth 凭据 + 运行时注入 `Authorization` 头」：

| 文件 | 作用 |
|---|---|
| `mcp.json` | `connector:github` 指向 `https://api.githubcopilot.com/mcp/`，单一 URL |
| `connector-states.json` | `connectors.github = {bound, enabled}`、`headerOverrides.github = {Authorization}` |
| `.credentials.v3.json` + `.master.key` | AES-256-GCM 加密的 OAuth token |

整个模型是「一个连接器 id → 一份凭据」的单值槽位，没有多账号的概念。本项目的做法是在这一个槽位里装一个**多路复用器**：WorkBuddy 只认一个 MCP server，但 server 内部按 `account` 分发到多套 token。

## 快速开始

### 1. 配置账号

```bash
cp accounts.example.json accounts.json
```

编辑 `accounts.json`，填入各账号的 Personal Access Token：

```json
{
  "defaultBaseUrl": "https://api.github.com",
  "accounts": [
    { "name": "default", "token": "ghp_xxx", "baseUrl": "https://api.github.com" },
    { "name": "work",    "token": "ghp_yyy", "baseUrl": "https://api.github.com" }
  ]
}
```

Token 权限按最小原则申请：只读场景给 `repo:status`、`read:user`、`public_repo`；需要操作私有仓库再给 `repo`。`accounts.json` 已被 `.gitignore` 忽略。

也可以用环境变量（优先级高于文件）：

```bash
# JSON 数组形式
export GH_MULTI_ACCOUNTS='[{"name":"default","token":"ghp_xxx"},{"name":"work","token":"ghp_yyy"}]'
# 或简写形式
export GH_MULTI_ACCOUNTS='default=ghp_xxx;work=ghp_yyy'
```

### 2. 接入 WorkBuddy

把 `mcp.json.example` 里的 `connector-github-multi` 节点合并进 `~/.workbuddy/mcp.json`（按本机 Python 路径调整），并让 `SKILL.md` 成为连接器技能描述。重启 WorkBuddy 后即可在对话中调用。

### 3. 使用

先列账号，再带 `account` 调用任意工具：

```
list_accounts                         -> 看有哪些账号名
get_me(account="work")                -> 确认 work 号的身份
list_repos(account="default")         -> 列 default 号的仓库
github_request(account="work",
  method="GET", path="/repos/owner/repo/commits")  -> 任意 REST 接口
```

## 工具清单

所有工具都接受可选 `account` 参数（省略则用 `default` 或首个账号）：

| 工具 | 说明 |
|---|---|
| `list_accounts` | 列出已配置账号名（不联网、不暴露 token） |
| `get_me` | `GET /user`，验证 token 与身份 |
| `github_request` | 通用 REST 逃生舱，覆盖所有未封装接口 |
| `list_repos` | 列当前账号或指定 owner 的仓库 |
| `get_repo` | 仓库详情 |
| `list_issues` / `create_issue` | 查询 / 创建 issue |
| `list_pull_requests` | 查询 PR |
| `get_file_content` | 读文件（自动 base64 解码） |
| `create_or_update_file` | 创建/更新文件（自动补 sha） |
| `search` | 搜索 repositories / code / issues |
| `list_orgs` | 列出所属组织 |

## 安全说明

- Token 只从 `accounts.json` 或环境变量读取，不写进代码、不出现在 `list_accounts` 结果里。
- 写操作（创建/修改/删除）请在使用前确认目标账号与仓库。
- 不要把填好真实 token 的 `accounts.json` 提交或分享给他人；误泄露请立即在 GitHub 撤销对应 PAT。

## License

MIT © zhongdaiqi
