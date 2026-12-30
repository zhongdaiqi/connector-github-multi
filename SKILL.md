---
name: connector-github-multi
description: "通过 connector-github-multi MCP server 以多账号方式调用 GitHub REST API。支持在同一会话里按 account 参数切换不同 GitHub 身份。当用户需要用指定 GitHub 账号操作仓库、issue、PR、文件、搜索时使用。"
description_zh: "多账号 GitHub MCP 连接器，按 account 参数路由到不同 GitHub 身份"
description_en: "Multi-account GitHub MCP connector, routes by account parameter"
version: 1.0.0
allowed-tools: Read,Write,Bash
---

该 Skill 需要调用 `connector-github-multi` MCP server。

## 使用约定

1. 首次使用先调用 `list_accounts` 确认已配置哪些账号名。
2. 之后每个工具调用都通过 `account` 参数指定目标账号；省略则使用 `default`（或配置中的首个账号）。
3. 未封装的 GitHub REST 接口用 `github_request`（method + path + params/body）覆盖。
4. 涉及创建/修改/删除等写操作前，先向用户确认目标账号与仓库。
