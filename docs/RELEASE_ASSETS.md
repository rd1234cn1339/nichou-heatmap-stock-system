# v1.0.4 发布资产说明

发布资产通过 GitHub Release 附件分发（超过 GitHub 单文件 100 MB 的仓库限制，故不提交进 git）：

| 文件 | 平台 | 说明 |
|---|---|---|
| `NiChou-iOS-unsigned.ipa` | iOS arm64 | 内嵌 CPython 3.15 引擎；未签名，重签安装需包含全部 69 个 framework，首次启动需允许「本地网络」 |
| `NiChou-1.0.4-mac-arm64.dmg` | macOS arm64 | 已实测启动并拉起内嵌引擎；未签名 |
| `NiChou-1.0.4-win-x64-portable.zip` | Windows x64 | 免安装版，含完整引擎；未签名、未写 exe 图标元数据 |
| `NiChou-1.0.4-linux-x86_64.AppImage` | Linux x86_64 | 含完整引擎；需要 FUSE 或 `--appimage-extract-and-run` |
| `NiChou-Desktop-Source.zip` | 通用 | 自包含桌面构建源码（含 `engine/`），用于在本机生成带签名的平台安装包 |
| `SHA256SUMS.txt` | 通用 | 上述资产的 SHA-256 校验和 |

校验方式（macOS / Linux）：

```bash
shasum -a 256 -c SHA256SUMS.txt
```

> 资产文件名中的版本号取自 `desktop/package.json` 的 `version`，与 Release 标签、iOS `Info.plist`、引擎 `__version__` 保持一致（当前 `1.0.4`）。iOS IPA 的 `CFBundleShortVersionString` 为 `1.0.4`、`CFBundleVersion` 为 `5`。
