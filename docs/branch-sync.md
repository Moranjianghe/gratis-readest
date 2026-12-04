# 上游同步与发布

## 主线与发布

- `main` 是 Gratis 产品主线，包含品牌、数据目录、更新地址、签名和 Linux CEF/Arch 打包定制。
- 上游来源固定为 `readest/readest:main`；同步保留 Git merge 历史。
- `gratis` 是旧发布分支，仅供历史参考；新 nightly 和正式版均从 `main` 构建。
- GitHub Actions 每天检查上游，能干净合并时直接推送到 `main`，不创建 PR、不等待 CI，也不区分敏感文件。上游代码、依赖和工作流未经审核即可进入主线，后续构建或发布可能执行这些代码并接触仓库密钥。

## 上游同步配置

同步工作流使用内置 `GITHUB_TOKEN`，只在同步任务中请求 `contents: write`，不需要候选 fork、GitHub App 或专用密钥。`main` 必须允许该令牌直接推送；分支保护或规则集如果禁止直接推送，同步会失败。

内置令牌推送一般不会触发其他监听 `push` 的工作流，因此不会立即启动 push 触发的 Nightly 或检查；它们的定时和手动触发不受影响。GitHub 是否允许该令牌推送包含 `.github/workflows` 变更的合并尚未验证，如被拒绝须人工处理权限或合并，不会跳过这些文件。手动启动 Nightly 或 Release 时，选择 `main`。

## 每夜版

- 普通 `main` 推送及每天 22:00 UTC（台湾时间 06:00）构建；由内置 `GITHUB_TOKEN` 推送的上游同步不会触发 push 构建。
- 版本计算和所有平台工作固定在同一完整 commit SHA。
- 提供 Android、Linux x86_64/aarch64、Windows x86_64/aarch64 和 Linux x86_64 pacman 套件。Actions artifacts 保留 14 天；每夜版沿用现有 Android 与 Tauri 签名密钥。
- Arch 套件可由 pacman 安装，但没有 pacman OpenPGP 签章；nightly 套件与 stable 套件互斥。

## 正式版

- 每天 23:30 UTC 检查上游最新的正式 release。只有该 tag 的提交已合入 `main`，且 `main` 中的 app 版本精确匹配该 tag 时，才为它创建 Gratis draft release。
- Release job 固定源码 SHA 和 fork tag；建置、签名、updater manifest 与资产验证全数成功后才公开 Release 并设为 Latest。失败会留下 draft，不会把不完整的更新 manifest 推给现有用户。
- 首次启用只追上游当前最新正式版本，不自动补发历史版本。GitHub tag 使用 `gratis-vX.Y.Z`。
- 稳定发布包含 Android、Linux x86_64/aarch64、Windows x86_64/aarch64 与 Linux x86_64 Arch 包。macOS 尚未纳入，因为仓库没有可确认可用的 Apple 签章/公证配置；R2 不是发布前提。

## 人工处理

- 同步遇到合并冲突或推送被拒绝时会失败，不会强推。检查 Actions 日志，手动解决冲突或权限问题；如果 `main` 在运行期间前进，可重跑以基于最新提交重新合并。
- 查看近期运行：Actions → Sync upstream、Nightly Readest、Release Gratis Readest。Stable release 建置失败时，确认该 tag 对应草稿和资产后再重跑；不要移动或覆盖已发布 tag。
- `.gradle`、`target`、`.next`、`node_modules` 和 Android 生成目录是构建产物，不要暂存提交。处理合并时先检查 `git status` 和 `git diff --name-only --diff-filter=U`；不要用 `git reset --hard` 或整体覆盖文件来消除冲突。
