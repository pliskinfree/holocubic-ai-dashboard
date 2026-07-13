# Provider 与隐私说明

Mac 服务只读取当前 macOS 用户已经拥有的本地登录状态，不要求把 Provider token 粘贴到项目配置中。

## Claude

读取 Claude Desktop 的本地 OAuth 缓存，并通过 macOS Keychain 中的 `Claude Safe Storage` 密钥在本机解密，然后请求 Anthropic OAuth usage API。Claude Desktop 登录后无需持续打开；首次前台运行可能出现 Keychain 权限提示。

## Codex

读取 `~/.codex/auth.json` 中当前 Codex 登录的 access token，请求 ChatGPT/Codex usage API。没有登录时运行 `codex login` 或使用 Codex 客户端完成登录。

## Gemini / Antigravity

实验性可选 Provider，公开配置默认关闭。它从 Antigravity 的本地 DevTools 目标或日志定位本机 quota 服务，再使用本地 CSRF token 请求 Gemini Models 配额。当前 HoloCubic UI 不显示 Gemini；仅在自行扩展客户端时启用。Antigravity 关闭只影响该 Provider，不影响 Claude 和 Codex。

## Weather

使用 Open-Meteo geocoding 和 forecast API，不需要密钥。可配置城市名，或同时配置纬度与经度。

## Oracle Cloud Cost

可选功能。它通过 OCI Python SDK 读取标准 OCI profile，并请求 Usage API 的 Cost Analysis。安装时使用 `./scripts/setup-mac.sh --with-oracle`。缓存只保存金额、币种、周期和更新时间，不复制 OCI 私钥或完整配置。

## 隔离与退避

每个 AI Provider 独立调度。正常刷新间隔由 `usage.refresh_seconds` 控制，默认 1800 秒；失败从 60 秒开始指数退避，最大不超过正常刷新间隔。失败时保留最后成功数据并标记为 stale。

## 不会公开的内容

HTTP API 不包含：

- access token、refresh token、ID token 或 CSRF token；
- OCI private key、完整 OCI config；
- 邮箱、原始 Provider 错误；
- 本地文件路径、工作目录、PID；
- prompt、对话内容或 shell command。
