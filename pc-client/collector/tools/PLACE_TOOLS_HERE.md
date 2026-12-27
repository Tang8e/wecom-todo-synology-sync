# 上游采集工具放置目录（本目录在开源版中默认为空）

本目录原本包含 48 个来自第三方项目的微信/企业微信本地数据库解密脚本。
上游仓库 `https://github.com/kenchikuliu/wechat-local-backup-search` **未声明开源许可证**，
其 README 仅写明「仅用于学习和研究目的」，因此本项目开源版不再随仓库分发这些文件。

**版本信息**：该上游仓库无 tag / release，按 commit 追踪；参考主线最新提交
`53fbdd51ea036a170698cea751b8bcba7e311f5f`（2026-06-22，"Add Codex skill for local backup search"）。
本项目采集链最初基于该仓库的 48 文件工具集；自行获取时建议固定到上述 commit 或自行核对兼容性。

## 需要自行获取的最小文件集

从上游仓库获取以下文件并放进本目录（保持文件名不变）：

| 文件 | 被本项目调用的位置 |
|---|---|
| `find_wxwork_keys.py` | `pc-client/fetch_all.bat`、`pc-client/client.py`（`--refresh-keys`） |
| `key_scan_common.py` | `find_wxwork_keys.py` 依赖 |
| `wxwork_crypto.py` | `find_wxwork_keys.py`、`decrypt_wxwork_db.py` 依赖 |
| `decrypt_wxwork_db.py` | `pc-client/client.py`、`pc-client/collector/incremental_watch.py` |
| `key_utils.py` | `decrypt_wxwork_db.py` 依赖 |
| `export_wxwork_messages.py` | `pc-client/collector/auto_watch.py`、`pc-client/collector/refresh_export.bat`（旧导出链） |

依赖包及版本：`pycryptodome>=3.19,<4`、`zstandard>=0.22,<1`（`fetch_all.bat` 会自动检查/安装）；
上游工具集自身的 `requirements.txt` 还可能包含 `protobuf>=4.25,<6` 等可选依赖，请按上游说明安装。

## 配置路径说明

- 用户只需编辑 `pc-client/config.json` 的 `collect` 段；
- 运行 `client.py` 时 `config.py:sync_tools_config()` 会自动在本目录生成兼容副本 `config.json`，
  并把根配置中的相对路径加 `../../` 前缀（如根配置 `data/wxwork_keys.json` → 本目录 `../../data/wxwork_keys.json`）；
- 本目录不存在时会自动创建，但**脚本文件必须由用户自行放置**，否则采集链会报“找不到文件”。

关于许可证与合规，请自行阅读上游仓库说明并确认授权；本项目仅用于个人合法数据的本地整理。
