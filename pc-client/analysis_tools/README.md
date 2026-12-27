# 数据库结构分析工具与依赖

企业微信客户端升级后，用于分层定位「密钥 / 加密 / 表结构 / 内容编码」变化。全部脚本只读，不打印消息正文。

## 目录内容

| 文件 / 目录 | 作用 |
|---|---|
| `schema_baseline.json` | 当前版本所有解密库的表结构基线（采集于升级前） |
| `schema_snapshot.py` | 生成新快照 / 与基线对比，输出新增或改动的表、列、索引、行数 |
| `inspect_header.py` | 检查加密库文件头是否仍为 wxSQLite3 AES-128，并校验 raw key |
| `inspect_db.py` | 查看单个解密库的表结构、行数、列取值分布（不输出正文） |
| `requirements.txt` | Python 依赖清单 |
| `deps\` | 离线 wheel 安装包：`pycryptodome`、`zstandard`、`protobuf` |
| `python_installer\` | Python 3.12.10 官方 64 位安装包（离线备用） |
| `install_deps.bat` | 双击即可从 `deps\` 离线安装全部依赖 |

## 升级后的排查顺序

1. **先跑一次 `..\fetch_all.bat`**，看卡在哪一步。
2. **密钥层**：若第 2 步失败，先跑 `py -3 ..\tools\find_wxwork_keys.py --scan-bare-hex`。
3. **加密层**：`py -3 inspect_header.py`，看是否出现 `UNKNOWN` 或 `KEY_MISMATCH`。若加密方式变化，需对照 `..\tools\wxwork_crypto.py` 调整页解密逻辑。
4. **表结构层**：`py -3 schema_snapshot.py --compare schema_baseline.json`，直接看改了哪张表哪一列；再按提示调整 `..\tools\export_wxwork_messages.py` 中的 `_MESSAGE_TABLES` 与字段映射。
5. **内容编码层**：`py -3 inspect_db.py message.db --sample content_type` 看消息类型分布；若 `content` 是 Protobuf，用 `protobuf` 或 `protoc --decode_raw` 分析。

## 常用命令

```bash
py -3 schema_snapshot.py                              # 打印当前结构摘要
py -3 schema_snapshot.py --save schema_new.json       # 升级后另存新快照
py -3 schema_snapshot.py --compare schema_baseline.json
py -3 inspect_header.py
py -3 inspect_db.py message.db --sample content_type
```

## 离线重装环境

1. 双击 `python_installer\python-3.12.10-amd64.exe`，安装时勾选 **Add Python to PATH**。
2. 双击 `install_deps.bat`（或 `py -3 -m pip install --no-index --find-links deps -r requirements.txt`）。

## 注意

完整的分层诊断流程与环境基线见根目录 `..\README.md`。

`..\data\` 中的明文密钥、解密数据库与导出消息属于敏感数据，仅留本机，不要上传或分享。
