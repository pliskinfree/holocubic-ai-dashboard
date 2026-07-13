# HTTP API

Mac 服务提供只读 schema version 1。默认监听 `0.0.0.0:8788`。

## `GET /health`

无需鉴权：

```json
{
  "ok": true,
  "service": "holocubic-ai-dashboard",
  "schema_version": 1
}
```

## `GET /v1/status`

配置 `server.access_token` 后，请求必须包含：

```http
Authorization: Bearer <token>
```

响应示意：

```json
{
  "ok": true,
  "schema_version": 1,
  "updated_at": "2026-07-11T20:00:00+08:00",
  "service": {"status": "running"},
  "usage": {
    "claude": {
      "status": "ok",
      "five_hour_percent": 80,
      "weekly_percent": 65,
      "five_hour_resets_at": "2026-07-12T01:30:00+08:00",
      "weekly_resets_at": "2026-07-16T08:00:00+08:00",
      "updated_at": "2026-07-11T20:00:00+08:00",
      "stale": false,
      "plan_type": "max"
    },
    "codex": {},
    "gemini": {}
  },
  "oracle_cost": {},
  "weather": {}
}
```

`five_hour_percent` 和 `weekly_percent` 表示剩余额度，不是已用额度。对应的 `*_resets_at` 是带时区的 ISO 8601 重置时间。稳定状态值为 `ok`、`stale`、`waiting`、`error`。

服务从原子写入的本地状态文件生成响应，并再次应用字段白名单。状态文件缺失或不可读时返回 `503 status_unavailable`；token 缺失或错误时返回 `401 unauthorized`。

## `GET /v1/activity`

Claude 与 Codex 生命周期活动使用独立的快速接口。鉴权规则与 `/v1/status` 相同：

```json
{
  "ok": true,
  "schema_version": 1,
  "revision": 42,
  "state": "working",
  "source": "codex",
  "event": "tool_start",
  "tool_kind": "shell",
  "project": null,
  "updated_at": "2026-07-13T01:10:00+08:00",
  "active_sessions": 2,
  "sources": {
    "claude": {
      "state": "thinking",
      "source": "claude",
      "event": "prompt",
      "tool_kind": null,
      "project": null,
      "updated_at": "2026-07-13T01:09:59+08:00",
      "active_sessions": 1
    },
    "codex": {
      "state": "working",
      "source": "codex",
      "event": "tool_start",
      "tool_kind": "shell",
      "project": null,
      "updated_at": "2026-07-13T01:10:00+08:00",
      "active_sessions": 1
    }
  }
}
```

`sources.claude` 与 `sources.codex` 可以同时处于活动状态。顶层字段选择当前优先级最高的会话，供旧客户端兼容。`state` 只允许 `idle`、`thinking`、`working`、`waiting`、`complete` 和 `error`。接口不会返回 prompt、命令、工作目录、transcript 路径、原始 session ID 或 tool input。活动文件不存在、无效或事件已过期时仍返回 `200`，两个 source 都为 `idle`。
