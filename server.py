#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
connector-github-multi — WorkBuddy 专用的多账号 GitHub MCP 连接器。

WorkBuddy 内置 GitHub 连接器走 OAuth 单账号授权，一个 connector:github 槽位
只能绑定一个 GitHub 身份。本连接器把多路复用放进一个 MCP server 内部：
维护多组 {name, token, baseUrl}，每次工具调用通过 account 参数路由到对应身份，
从而绕开单账号限制。

传输：MCP stdio（换行分隔的 JSON-RPC 2.0），零第三方依赖，Python 3.9+。
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "connector-github-multi"
SERVER_VERSION = "1.0.0"
USER_AGENT = f"{SERVER_NAME}/{SERVER_VERSION}"
API_VERSION = "2022-11-28"

DEFAULT_API = "https://api.github.com"
CONFIG_FILE = os.environ.get(
    "GH_MULTI_CONFIG",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "accounts.json"),
)


# --------------------------------------------------------------------------- #
# 多账号配置
# --------------------------------------------------------------------------- #

def load_accounts():
    """按优先级读取账号：环境变量 GH_MULTI_ACCOUNTS > accounts.json > accounts.example.json。

    返回 dict[str, dict]，值为 {"token": str, "baseUrl": str}。
    """
    accounts = {}
    raw = os.environ.get("GH_MULTI_ACCOUNTS")
    if raw:
        raw = raw.strip()
        if raw.startswith("["):
            items = json.loads(raw)
            for it in items:
                accounts[it["name"]] = {
                    "token": it["token"],
                    "baseUrl": (it.get("baseUrl") or DEFAULT_API).rstrip("/"),
                }
        else:
            # 形式：name=token;name2=token2
            for pair in raw.split(";"):
                if "=" in pair:
                    name, token = pair.split("=", 1)
                    accounts[name.strip()] = {"token": token.strip(), "baseUrl": DEFAULT_API}
    else:
        path = CONFIG_FILE if os.path.exists(CONFIG_FILE) else os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "accounts.example.json"
        )
        if os.path.exists(path):
            cfg = json.load(open(path, "r", encoding="utf-8"))
            default_base = (cfg.get("defaultBaseUrl") or DEFAULT_API).rstrip("/")
            for it in cfg.get("accounts", []):
                accounts[it["name"]] = {
                    "token": it["token"],
                    "baseUrl": (it.get("baseUrl") or default_base).rstrip("/"),
                }
    return accounts


def resolve_account(accounts, name):
    """根据 account 名解析配置，缺省取 default 或首个账号。"""
    if not accounts:
        raise RuntimeError(
            "未配置任何 GitHub 账号。请参考 accounts.example.json 创建 accounts.json，"
            "或设置环境变量 GH_MULTI_ACCOUNTS。"
        )
    if not name:
        name = "default" if "default" in accounts else next(iter(accounts))
    if name not in accounts:
        raise RuntimeError(
            f"未知账号 '{name}'。可用账号：{', '.join(accounts.keys())}"
        )
    return name, accounts[name]


# --------------------------------------------------------------------------- #
# GitHub REST 客户端
# --------------------------------------------------------------------------- #

def gh_call(account_cfg, method, path, params=None, body=None, raw=False):
    """发起一次 GitHub REST 调用，返回 (文本结果, 是否错误)。"""
    base = account_cfg["baseUrl"]
    token = account_cfg["token"]
    url = base + (path if path.startswith("/") else "/" + path)
    if params:
        url += "?" + urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None}
        )
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": USER_AGENT,
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            status = resp.status
            if raw or not text:
                return text or f"HTTP {status} OK", False
            try:
                obj = json.loads(text)
                return json.dumps(obj, ensure_ascii=False, indent=2), False
            except json.JSONDecodeError:
                return text, False
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")
        try:
            obj = json.loads(err)
            msg = obj.get("message", err)
        except json.JSONDecodeError:
            msg = err
        return f"GitHub API 错误 HTTP {e.code}: {msg}", True
    except urllib.error.URLError as e:
        return f"网络错误: {e.reason}", True
    except Exception as e:  # noqa: BLE001
        return f"请求失败: {type(e).__name__}: {e}", True


def _account_arg(args):
    return args.get("account")


# --------------------------------------------------------------------------- #
# 工具实现
# --------------------------------------------------------------------------- #

def tool_list_accounts(accounts, args):
    lines = []
    for name in accounts:
        lines.append(f"- {name}")
    body = "已配置账号：\n" + "\n".join(lines) if lines else "未配置任何账号"
    return body + "\n\n（调用工具时传 account 参数选择，省略则使用 default 或首个账号）", False


def tool_get_me(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "GET", "/user")


def tool_github_request(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(
        cfg,
        args["method"],
        args["path"],
        params=args.get("params"),
        body=args.get("body"),
        raw=args.get("raw", False),
    )


def tool_list_repos(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    owner = args.get("owner")
    path = f"/users/{urllib.parse.quote(owner)}/repos" if owner else "/user/repos"
    return gh_call(cfg, "GET", path, params={
        "type": args.get("type", "all") if not owner else None,
        "sort": args.get("sort", "updated"),
        "per_page": args.get("per_page", 30),
        "page": args.get("page", 1),
    })


def tool_get_repo(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "GET", f"/repos/{args['owner']}/{args['repo']}")


def tool_list_issues(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "GET", f"/repos/{args['owner']}/{args['repo']}/issues", params={
        "state": args.get("state", "open"),
        "labels": args.get("labels"),
        "since": args.get("since"),
        "per_page": args.get("per_page", 30),
        "page": args.get("page", 1),
    })


def tool_create_issue(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "POST", f"/repos/{args['owner']}/{args['repo']}/issues", body={
        "title": args["title"],
        "body": args.get("body"),
        "labels": args.get("labels"),
        "assignees": args.get("assignees"),
    })


def tool_list_pull_requests(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "GET", f"/repos/{args['owner']}/{args['repo']}/pulls", params={
        "state": args.get("state", "open"),
        "head": args.get("head"),
        "base": args.get("base"),
        "per_page": args.get("per_page", 30),
        "page": args.get("page", 1),
    })


def tool_get_file_content(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    path = f"/repos/{args['owner']}/{args['repo']}/contents/{args['path'].lstrip('/')}"
    params = {"ref": args.get("ref")}
    res, is_err = gh_call(cfg, "GET", path, params=params)
    if is_err:
        return res, True
    try:
        obj = json.loads(res)
        if isinstance(obj, dict) and obj.get("encoding") == "base64" and "content" in obj:
            obj["content"] = base64.b64decode(obj["content"]).decode("utf-8", errors="replace")
        return json.dumps(obj, ensure_ascii=False, indent=2), False
    except json.JSONDecodeError:
        return res, False


def tool_create_or_update_file(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    path = f"/repos/{args['owner']}/{args['repo']}/contents/{args['path'].lstrip('/')}"
    sha = args.get("sha")
    if not sha:
        existing, is_err = gh_call(cfg, "GET", path, params={"ref": args.get("branch")})
        if not is_err:
            try:
                sha = json.loads(existing).get("sha")
            except json.JSONDecodeError:
                pass
    body = {
        "message": args["message"],
        "content": base64.b64encode(args["content"].encode("utf-8")).decode("ascii"),
        "branch": args.get("branch"),
    }
    if sha:
        body["sha"] = sha
    return gh_call(cfg, "PUT", path, body=body)


def tool_search(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    kind = args["kind"]  # repositories | code | issues
    endpoint = {
        "repositories": "/search/repositories",
        "code": "/search/code",
        "issues": "/search/issues",
    }[kind]
    return gh_call(cfg, "GET", endpoint, params={
        "q": args["q"],
        "sort": args.get("sort"),
        "order": args.get("order"),
        "per_page": args.get("per_page", 30),
        "page": args.get("page", 1),
    })


def tool_list_orgs(accounts, args):
    name, cfg = resolve_account(accounts, _account_arg(args))
    return gh_call(cfg, "GET", "/user/orgs", params={
        "per_page": args.get("per_page", 100),
    })


# --------------------------------------------------------------------------- #
# 工具 schema 定义
# --------------------------------------------------------------------------- #

ACCOUNT_PROP = {
    "type": "string",
    "description": "要使用的账号名（来自 accounts.json 的 name）；省略则用 default 或首个账号",
}
PAGINATION = {
    "per_page": {"type": "integer", "description": "每页数量，默认 30", "minimum": 1, "maximum": 100},
    "page": {"type": "integer", "description": "页码，默认 1", "minimum": 1},
}

TOOLS = [
    {
        "name": "list_accounts",
        "description": "列出当前配置的所有 GitHub 账号名（不发起网络请求，不暴露 token）。多账号场景下先调用此工具确认可用账号名。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_me",
        "description": "查询指定账号的身份信息（GET /user），可用于验证 token 是否有效、确认当前登录的是哪个 GitHub 账号。",
        "inputSchema": {"type": "object", "properties": {"account": ACCOUNT_PROP}},
    },
    {
        "name": "github_request",
        "description": "通用 GitHub REST API 调用，覆盖所有未单独封装的接口。path 以 / 开头，如 /repos/owner/repo/commits。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"], "description": "HTTP 方法"},
                "path": {"type": "string", "description": "API 路径，以 / 开头"},
                "params": {"type": "object", "description": "URL 查询参数"},
                "body": {"type": "object", "description": "JSON 请求体（POST/PUT/PATCH）"},
                "raw": {"type": "boolean", "description": "为 true 时返回原始文本而非格式化 JSON"},
            },
            "required": ["method", "path"],
        },
    },
    {
        "name": "list_repos",
        "description": "列出账号的仓库；传 owner 则列指定用户/组织的公开仓库，省略则列当前账号可访问的仓库（含私有）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string", "description": "可选，指定用户名或组织名"},
                "type": {"type": "string", "enum": ["all", "owner", "member"], "description": "仓库类型，默认 all"},
                "sort": {"type": "string", "enum": ["created", "updated", "pushed", "full_name"], "description": "排序字段，默认 updated"},
                **PAGINATION,
            },
        },
    },
    {
        "name": "get_repo",
        "description": "获取单个仓库的详细信息。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string", "description": "仓库所有者"},
                "repo": {"type": "string", "description": "仓库名"},
            },
            "required": ["owner", "repo"],
        },
    },
    {
        "name": "list_issues",
        "description": "列出仓库的 issue（PR 也会出现在 GitHub issues 接口中）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "all"], "description": "默认 open"},
                "labels": {"type": "string", "description": "逗号分隔的标签"},
                "since": {"type": "string", "description": "ISO 8601 时间"},
                **PAGINATION,
            },
            "required": ["owner", "repo"],
        },
    },
    {
        "name": "create_issue",
        "description": "在指定账号下创建 issue。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "labels": {"type": "array", "items": {"type": "string"}},
                "assignees": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["owner", "repo", "title"],
        },
    },
    {
        "name": "list_pull_requests",
        "description": "列出仓库的 Pull Request。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "all"], "description": "默认 open"},
                "head": {"type": "string"},
                "base": {"type": "string"},
                **PAGINATION,
            },
            "required": ["owner", "repo"],
        },
    },
    {
        "name": "get_file_content",
        "description": "读取仓库中某个文件的内容，自动 base64 解码为 UTF-8 文本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "path": {"type": "string", "description": "仓库内文件路径"},
                "ref": {"type": "string", "description": "分支名或 commit sha"},
            },
            "required": ["owner", "repo", "path"],
        },
    },
    {
        "name": "create_or_update_file",
        "description": "在仓库中创建或更新文件；未传 sha 时会自动读取现有文件的 sha 以便更新。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "path": {"type": "string"},
                "content": {"type": "string", "description": "文件全文（UTF-8 文本）"},
                "message": {"type": "string", "description": "commit message"},
                "branch": {"type": "string", "description": "目标分支，默认仓库默认分支"},
                "sha": {"type": "string", "description": "更新已有文件时必填，可省略以自动获取"},
            },
            "required": ["owner", "repo", "path", "content", "message"],
        },
    },
    {
        "name": "search",
        "description": "搜索仓库、代码或 issue。q 支持 GitHub 搜索语法，可加 user:xxx / org:xxx 限定。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                "kind": {"type": "string", "enum": ["repositories", "code", "issues"]},
                "q": {"type": "string", "description": "搜索关键字"},
                "sort": {"type": "string"},
                "order": {"type": "string", "enum": ["asc", "desc"]},
                **PAGINATION,
            },
            "required": ["kind", "q"],
        },
    },
    {
        "name": "list_orgs",
        "description": "列出当前账号所属的组织。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": ACCOUNT_PROP,
                **PAGINATION,
            },
        },
    },
]

DISPATCH = {
    "list_accounts": tool_list_accounts,
    "get_me": tool_get_me,
    "github_request": tool_github_request,
    "list_repos": tool_list_repos,
    "get_repo": tool_get_repo,
    "list_issues": tool_list_issues,
    "create_issue": tool_create_issue,
    "list_pull_requests": tool_list_pull_requests,
    "get_file_content": tool_get_file_content,
    "create_or_update_file": tool_create_or_update_file,
    "search": tool_search,
    "list_orgs": tool_list_orgs,
}


# --------------------------------------------------------------------------- #
# MCP JSON-RPC 调度（stdio）
# --------------------------------------------------------------------------- #

def handle(msg, accounts):
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if msg_id is None:
        return None  # notification，无需响应

    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = DISPATCH.get(name)
        if fn is None:
            result = {
                "content": [{"type": "text", "text": f"未知工具: {name}"}],
                "isError": True,
            }
        else:
            try:
                text, is_err = fn(accounts, args)
                result = {"content": [{"type": "text", "text": text}], "isError": is_err}
            except Exception as e:  # noqa: BLE001
                result = {
                    "content": [{"type": "text", "text": f"工具执行失败: {type(e).__name__}: {e}"}],
                    "isError": True,
                }
    else:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def main():
    # Windows 下强制 UTF-8，避免中文路径/内容乱码
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        accounts = load_accounts()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[{SERVER_NAME}] 加载账号配置失败: {e}\n")
        accounts = {}

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            sys.stderr.write(f"[{SERVER_NAME}] 忽略非法 JSON 行\n")
            continue
        resp = handle(msg, accounts)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
