# 上游同步与发布

## 主线与发布

- `main` 是 Gratis 产品主线，包含品牌、数据目录、更新地址、签名和 Linux CEF/Arch 打包定制。
- 上游来源固定为 `readest/readest:main`。同步保留 Git merge 历史。
- 优先维护 Gratis 的同步、打包、签名和发布。应用通用问题留给上游，减少下一次合并需要处理的改动。
- `gratis` 是旧发布分支，仅供历史参考；新 nightly 和正式版均从 `main` 构建。
- GitHub Actions 每天检查上游，能干净合并时直接推送到 `main`，不创建 PR、不等待 CI，也不区分敏感文件。上游代码、依赖和工作流未经审核即可进入主线，后续构建或发布可能执行这些代码并接触仓库密钥。

## 上游同步配置

同步工作流使用仓库 secret `UPSTREAM_SYNC_PAT`，不需要候选 fork 或 GitHub App。创建 fine-grained personal access token 时，只选择本产品仓库并授予 Contents 和 Workflows 读写权限；令牌所有者必须有权直接推送 `main`。在 GitHub Actions secrets 中保存令牌，不要提交到仓库或粘贴到聊天中，并在到期前轮换。

PAT 推送会触发匹配的 `push` 工作流。启用同步前，先确认远端已包含所需的触发器设置；上游工作流未经审核即可合入并运行，可能接触仓库 secrets。分支保护或规则集如果禁止该身份直接推送，同步会失败；不要为此随意降低保护。手动启动 Nightly 或 Release 时，选择 `main`。

## 每夜版

- 推送到 `main` 或手动触发时直接构建。每天 22:15 UTC 检查上游，合并推送也会触发构建。
- 每天 22:45 UTC（台湾时间 06:45）补查。只有同一提交在过去 12 小时内已有成功的 Nightly，且同一版本的 13 份产物都存在、非空、未过期，才跳过定时构建。查询失败时照常构建。
- 版本计算和所有平台工作固定在同一完整 commit SHA。
- 提供 Android、Linux x86_64/aarch64、Windows x86_64/aarch64 和 Linux x86_64 pacman 套件。Actions artifacts 保留 14 天；每夜版沿用现有 Android 与 Tauri 签名密钥。
- Arch 套件可由 pacman 安装，但没有 pacman OpenPGP 签章；nightly 套件与 stable 套件互斥。

## 正式版

- 每天 23:30 UTC 检查上游最新的正式 release。只有该 tag 的提交已合入 `main`，且 `main` 中的 app 版本精确匹配该 tag 时，才为它创建 Gratis draft release。
- `prepare-release.sh` 固定源码 SHA 和标签。已发布的版本直接跳过。空草稿只有在原标签的版本及提交历史均符合条件时才续跑，产品仍从该标签的提交构建。发现已有资产的草稿时，新运行停止。
- 各平台仅上传自己的软件包和签名。全部平台、插件及扩展成功后，`finalize_release.py` 统一生成 `latest.json`，避免并行写入。它检查 13 套更新包和签名文件、签名中的文件名与密钥 ID、Arch 包及四个插件和扩展，并为 18 个更新入口提供 URL 和签名。元数据检查不能替代客户端对下载文件的验签。
- 发布前重新读取 `latest.json` 和 `release-notes.json`，比对内容、草稿 ID、标签指向和资产列表。任一检查失败都会保留草稿。只有通过检查才会按草稿 ID 公开并设为 Latest。
- 首次启用只追上游当前最新正式版本，不自动补发历史版本。GitHub tag 使用 `gratis-vX.Y.Z`。
- 稳定发布包含 Android、Linux x86_64/aarch64、Windows x86_64/aarch64 与 Linux x86_64 Arch 包。macOS 尚未纳入，因为仓库没有可确认可用的 Apple 签章/公证配置；R2 不是发布前提。

## 验证和重跑

- 在仓库根目录运行 `bash .github/scripts/test-automation.sh`。需要 Bash、Git、jq、Python 3 和 Node.js 24。测试使用临时仓库、模拟 GitHub 接口和测试数据，无需发布权限。推送到 `main` 和 PR 的 `Sync and release tests` 运行同一组检查。
- 正式版和每夜版共用 `.github/scripts/` 下的 Android、Windows 便携版及 Arch 打包脚本。Android 建置结束会清理临时签名文件。APK 和便携版的更新签名在单独步骤生成，上传步骤不接收私钥。桌面安装包仍由 Tauri 在构建时签名。
- 正式版部分任务失败时，在原运行中核对标签和 SHA，使用 **Re-run failed jobs**。同次运行的 Arch 包名保持稳定。若只有最后的发布任务失败，它只补传缺失的元数据，已有文件必须逐字节一致。若内容有差异，请先检查草稿和日志，不要删除资产或移动标签来绕过校验。

## 人工处理

- 同步遇到合并冲突或推送被拒绝时会失败，不会强推。检查 Actions 日志，手动解决冲突或权限问题；如果 `main` 在运行期间前进，可重跑以基于最新提交重新合并。
- 在 Actions 中查看 Sync upstream、Nightly Readest、Release Gratis Readest 的运行记录。不要移动或覆盖已发布的 tag。
- `.gradle`、`target`、`.next`、`node_modules` 和 Android 生成目录是构建产物，不要暂存提交。处理合并时先检查 `git status` 和 `git diff --name-only --diff-filter=U`；不要用 `git reset --hard` 或整体覆盖文件来消除冲突。
