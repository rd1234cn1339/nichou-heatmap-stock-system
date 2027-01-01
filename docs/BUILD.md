# 各平台构建说明

## 通用前置

- Python 3.9+（引擎仅依赖标准库）；可用环境变量 `NICHOU_PYTHON` 指定解释器。
- `NICHOU_DATA_DIR` 可覆盖运行时数据目录。
- 引擎默认监听 `0.0.0.0:8765`，端口被占自动顺延 8766..8774。

## macOS / Windows / Linux（Electron）

```bash
cd desktop
npm ci
npm run dist:mac          # macOS arm64: dmg + zip（需 macOS）
npm run dist:win-portable # Windows x64 免安装版（跨平台可构建，无需 wine）
npm run dist:win          # Windows NSIS 安装包（建议在 Windows 或安装 wine 的主机上构建）
npm run dist:linux        # Linux x64 AppImage
```

打包配置在 `desktop/package.json` 的 `build` 字段，`extraResources` 将 `desktop/engine` 整体复制到 `Resources/engine`。三桌面端共用同一份引擎与 HTML。

代码签名：仓库不含 Developer ID / Windows 证书，未签名包首次启动需系统放行；正式分发请配置 `CSC_LINK` / `CSC_KEY_PASSWORD` 或在 GitHub Actions Secrets 中配置。

## GitHub Actions 自动构建

仓库内提供 `docs/build-desktop.workflow.yml.example`（三平台 matrix：`macos-latest` / `windows-latest` / `ubuntu-latest`，推送 `v*` 标签时自动构建并上传产物到对应 Release）。
首次创建仓库时使用的 OAuth token 未包含 `workflow` scope，无法直接提交 `.github/workflows/` 下的文件；在 GitHub 网页端把该 example 文件内容新建为 `.github/workflows/build-desktop.yml` 即可启用自动构建（网页端使用会话鉴权，具备完整权限）。

## 引擎自检

```bash
cd desktop/engine
python3 -c "from engine import selftest; selftest.run_selftest()"
```
