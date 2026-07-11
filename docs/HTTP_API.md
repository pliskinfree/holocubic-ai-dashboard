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

`five_hour_percent` 和 `weekly_percent` 表示剩余额度，不是已用额度。稳定状态值为 `ok`、`stale`、`waiting`、`error`。

服务从原子写入的本地状态文件生成响应，并再次应用字段白名单。状态文件缺失或不可读时返回 `503 status_unavailable`；token 缺失或错误时返回 `401 unauthorized`。
