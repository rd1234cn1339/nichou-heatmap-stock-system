## 变更摘要

<!-- 简述本 PR 做了什么、影响哪些平台/模块 -->

## 口径一致性检查

- [ ] `ios/engine` 与 `desktop/engine` 已同步（若修改引擎）
- [ ] 引擎自检通过：`cd ios/engine && python3 -c "from engine import selftest; selftest.run_selftest()"`
- [ ] 前端内联 JS 语法检查通过
- [ ] 未提交 `api_key`、`settings.json`、`offline/` 或任何用户数据

## 关联 Issue

<!-- Closes #... -->
