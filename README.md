# HoloCubic AI Dashboard

一个不依赖 MiraBox 硬件的完整桌面 AI 状态方案：独立 Mac 服务读取本机已有的 Claude 与 Codex 登录状态和 CLI 生命周期事件，生成经过隐私过滤的只读 HTTP API；HoloCubic 通过局域网显示双机器人活动、剩余额度、重置时间，以及可选的 Oracle Cloud 费用和天气。

项目版本：`0.3.9`。

```text
Claude Code / Codex CLI hooks + Claude / Codex usage
                         │
             optional OCI / Open-Meteo
                         ▼
          holocubic-dashboard Mac service
          http://your-mac.local:8788
                         │  read-only JSON
                         ▼
              HoloCubic AI Dashboard
```

## 能力

Mac 端：

- 通过 Claude Code 和 Codex 生命周期 hooks 分别生成 `thinking`、`working`、`waiting`、`complete` 活动状态。
- 独立采集 Claude、Codex 余量，一个 Provider 失败不会拖累另一个；保留默认关闭的实验性 Gemini Provider。
- 正常刷新间隔默认 30 分钟；失败按 Provider 独立指数退避。
- 可选 Open-Meteo 天气和 Oracle Cloud 月累计/昨日费用。
- 提供 `/health` 和 `/v1/status`，只返回 HoloCubic 展示所需的白名单字段。
- 支持 Bearer token、原子状态文件和 macOS LaunchAgent 登录自启动。
- 不依赖 StreamDock SDK、HID、Pillow 或任何 MiraBox 设备。

HoloCubic 端：

- AI Activity：首页可使用 Clawd 和 Code Default 两个独立动画角色，分别反馈 Claude 和 Codex 的思考、工具调用和完成状态；缺少本地动画资源时自动回退到内置像素机器人。
- 聚焦 Claude 和 Codex，移除较少使用的 Gemini 卡片并放大关键信息。
- 5H 显示距离重置的剩余时间，7D 显示下次重置日期和时间。
- AI Usage：Claude、Codex 的 5 小时和 7 天剩余额度。
- Cost & Weather：Oracle 昨日/月累计费用和天气。
- Connection：服务地址、HTTP 状态、schema 版本和连续失败次数。
- `LEFT` / `RIGHT` 翻页，`UP` 立即刷新，`HOME` 退出。

## Claude 与 Codex 活动 hooks

活动动画与额度采集是两条独立数据流。Claude Code 与 Codex 将生命周期事件通过 stdin 交给同一个 `scripts/codex-activity-hook.py`，脚本通过 `source` 分开保存会话，只保留归一化状态，不保存 prompt、命令、工作目录、transcript 路径、模型名或原始 session ID。

当前监听以下事件：

- `UserPromptSubmit` → `thinking`
- `PreToolUse` → `working`
- `PostToolUse` → `thinking`
- `PermissionRequest` → `waiting`
- `Stop` → `complete`，8 秒后自动回到 `idle`

Claude 还会区分 Notification 类型：`permission_prompt` / `elicitation_dialog` → `waiting`，`idle_prompt` → `idle`；无关通知不会覆盖当前活动状态。`PostToolUseFailure` / `StopFailure` → `error`。Claude 的 hook command 追加 `--source claude`；Codex 不传该参数时默认使用 `codex`。

使用管理脚本安全合并 Claude Code 与 Codex CLI 的用户级 hooks；它不会覆盖已有事件，重复执行也不会产生重复项：

```bash
./scripts/manage-activity-hooks.py install
./scripts/manage-activity-hooks.py status
```

卸载时只删除本项目安装的 command，不影响用户自己的 hooks：

```bash
./scripts/manage-activity-hooks.py uninstall
```

Codex 首次加载新增或变化的 hook 时会要求审查和信任。hook 固定使用 2 秒超时且始终 fail-open，状态采集失败不会阻断 agent。完整事件结构参考 [Codex Hooks 官方文档](https://developers.openai.com/codex/hooks) 和 [Claude Code Hooks 文档](https://code.claude.com/docs/en/hooks)。活动动画针对 Claude Code 与 Codex CLI；桌面客户端是否触发用户 hooks 取决于上游客户端，目前不作为保证能力。额度采集不受此限制。

## 系统要求

- macOS 和 Python 3.10 或更高版本。
- Mac 与 HoloCubic 位于同一可信局域网。
- HoloCubic 运行 Cubic Lua + LVGL，并已安装 DevTools。
- 需要显示哪个 Provider，就先在同一个 macOS 用户下登录对应应用或 CLI。

## 1. 安装 Mac 服务

如果系统中还没有 Python 3.10+，可先安装：

```bash
brew install python@3.12
```

```bash
./scripts/setup-mac.sh --install-hooks
```

脚本会创建 `.venv`、安装项目、从 [mac/config.example.json](mac/config.example.json) 创建本地 `mac/config.json`，并安全合并 Claude Code/Codex CLI hooks。本地配置已被 Git 忽略。
脚本会自动寻找 `python3.13` 至 `python3.10`；也可通过 `PYTHON_BIN=/path/to/python` 显式指定。

如果需要 Oracle Cloud 费用：

```bash
./scripts/setup-mac.sh --with-oracle
```

编辑 `mac/config.json` 后检查配置：

```bash
./.venv/bin/holocubic-dashboard check-config --config mac/config.json
```

前台运行，便于首次确认 Keychain 权限和 Provider 状态：

```bash
./.venv/bin/holocubic-dashboard serve --config mac/config.json
```

另开终端检查：

```bash
curl http://localhost:8788/health
curl http://localhost:8788/v1/status
```

确认正常后安装为登录自启动服务：

```bash
./.venv/bin/holocubic-dashboard install-service --config mac/config.json
```

也可以在首次安装时一次完成环境、hooks 和登录自启动：

```bash
./scripts/setup-mac.sh --install-hooks --install-service
```

卸载服务：

```bash
./.venv/bin/holocubic-dashboard uninstall-service
```

LaunchAgent 运行在当前用户的 Aqua 登录会话中，因此可以读取 Claude 的 macOS Keychain 项。日志和安全状态快照默认位于 `~/Library/Application Support/HoloCubic AI Dashboard/runtime/`。

## 2. 配置 Mac 服务

核心配置示例：

```json
{
  "usage": {
    "refresh_seconds": 1800,
    "claude_enabled": true,
    "codex_enabled": true,
    "gemini_enabled": false
  },
  "weather": {
    "enabled": false,
    "location": "",
    "latitude": null,
    "longitude": null,
    "refresh_seconds": 1800
  },
  "oracle_cost": {
    "enabled": false,
    "config_file": "~/.oci/config",
    "profile": "DEFAULT",
    "currency": "USD",
    "refresh_hour": 0
  },
  "server": {
    "host": "0.0.0.0",
    "port": 8788,
    "access_token": ""
  }
}
```

天气启用后必须设置城市名，或同时设置经纬度。Oracle 启用前需安装 `oracle` 可选依赖并准备标准 `~/.oci/config`。Provider 的凭据来源和限制见 [Provider 与隐私说明](docs/PROVIDERS.md)。

## 3. 配置并部署 HoloCubic

### 可选：准备 Petdex 动画角色

Claude 使用 [Clawd](https://petdex.dev/pets/clawd-3)，Codex 使用 [Code Default](https://petdex.dev/pets/code-default)。先安装 Pillow，再在本机下载并转换素材：

```bash
python3 -m pip install Pillow
./scripts/prepare-petdex-assets.py
```

生成的 GIF 位于 `package/pets/`，部署脚本会自动上传。该目录被 Git 忽略：Petdex 的程序源码采用 MIT，但宠物素材版权属于各投稿者；这两个素材包没有声明许可证，因此生成文件仅用于本地设备，不属于本项目 MIT 发布内容。公开分发前应取得作者许可。

创建设备配置：

```bash
cp package/config.example.json package/config.json
```

编辑 `package/config.json`：

```json
{
  "service_url": "http://your-mac.local:8788",
  "access_token": "",
  "poll_seconds": 5
}
```

`access_token` 必须与 Mac 的 `server.access_token` 一致。然后通过 HoloCubic DevTools 部署：

```bash
./scripts/deploy.sh \
  --device http://your-holocubic.local \
  --config package/config.json \
  --launch
```

后续只更新应用代码、不覆盖设备配置：

```bash
./scripts/deploy.sh --device http://your-holocubic.local
```

部署脚本不会删除设备文件，也不会在未指定 `--config` 时覆盖设备端 `config.json`。

## HTTP API

- `GET /health`：无需鉴权，只返回服务名和 schema。
- `GET /v1/status`：返回 AI 余量、费用和天气；配置 token 后要求 `Authorization: Bearer ...`。
- `GET /v1/activity`：返回经过白名单过滤的 Claude/Codex 生命周期状态，缺少活动时返回 `idle`。
- `/v1/activity` 的 `sources.claude` 与 `sources.codex` 独立更新；顶层状态保留为向后兼容的最高优先级聚合。
- 其他路径返回 `404`，非 GET 方法返回 `405`。
- 所有响应使用 `Cache-Control: no-store`。

完整字段和安全边界见 [HTTP API 文档](docs/HTTP_API.md)。

## 安全说明

- Claude/Codex token、Antigravity CSRF token 和 OCI 私钥永远不会进入 HTTP payload。
- API 使用字段白名单，不返回原始错误、邮箱、PID、工作目录或凭据路径。
- Activity hook 不保存 prompt、命令、tool input、transcript 或原始 session ID；活动文件权限固定为 `0600`。
- `mac/config.json`、`package/config.json`、运行状态和日志均被 Git 忽略。
- token 留空只适用于可信家庭或办公网络；不要向公网转发服务端口或 HoloCubic DevTools。
- Provider 集成为非官方实现，上游应用或接口变更后可能需要更新。

## 开发与验证

```bash
python -m unittest discover -s tests
python -m compileall -q src tests scripts
bash -n scripts/setup-mac.sh scripts/deploy.sh
```

## 项目结构

```text
src/holocubic_dashboard/  Mac 采集、调度、HTTP 和 LaunchAgent
mac/                      Mac 配置模板
package/                  HoloCubic 应用包
scripts/setup-mac.sh      Mac 环境安装
scripts/manage-activity-hooks.py  安装、检查和卸载 CLI 活动 hooks
scripts/deploy.sh         HoloCubic 部署
scripts/prepare-petdex-assets.py  本地下载并转换可选动画角色
tests/                    Mac 服务测试
```

## License

[MIT](LICENSE)。本项目与 Anthropic、OpenAI、Google、Antigravity、Oracle 或 HoloCubic 官方无隶属关系。
