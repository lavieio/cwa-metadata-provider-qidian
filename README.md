# cwa-metadata-provider-qidian

为 [Calibre-Web-Automated](https://github.com/crocodilestick/Calibre-Web-Automated) 提供的 **起点中文网** 元数据获取插件。

## 支持字段

- 书名 (`title`)
- 作者 (`authors`)
- 书籍链接 (`url`)
- 高清封面 (`cover`，默认 `600px`，支持切换 `300px` / `180px` / 原图)
- 简介 (`description`，自动清洗 `<br>` 与全角缩进)
- 出版社 (`publisher`：固定为 `起点中文网`)
- 日期 (`publishedDate`，格式 `YYYY-MM-DD`)
- 语言 (`languages`：`["zh"]`)
- 标签 (`tags`：主分类、子分类、详情页标签、完结/连载状态，自动去重)
- 标识符 (`identifiers`：`{"qidian": "<book_id>"}`)

## 检索方式

- **关键词搜索**：默认仅请求一次移动端 SSR 页面（`m.qidian.com/search`），速度快且不易触发风控。
- **书号 / 链接直查**：直接输入纯数字起点书号（如 `1010868264`）或书籍链接（`book.qidian.com/info/<bid>`、`m.qidian.com/book/<bid>`），直接抓取详情页元数据。

## 安装方式

### 方式一：通过自定义仓库索引安装

将本仓库推送到 `https://github.com/lavieio/cwa-metadata-provider-qidian` 后，可在 CWA 中使用本仓库生成的 `index.json`。

### 方式二：手动放入插件目录

将 [providers/qidian/provider.py](providers/qidian/provider.py) 复制到 CWA 的 `/config/metadata_providers/qidian.py`，或在 Settings > Metadata 中启用社区插件。

## 配置项（Settings > Metadata 小扳手）

| 配置项 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `limit` | `choice` | `"10"` | 每次搜索最大返回条数（`5` / `10` / `20`） |
| `cover_size` | `choice` | `"600"` | 封面清晰度：`600`、`300`、`180`、`0`（原图） |
| `fetch_details` | `bool` | `False` | 是否并发拉取命中书籍的详情页以补充更多标签、简介与上架日期 |

支持后台 **Test connection** 测试，可识别网络超时及 HTTP 202 反爬校验。

## 本地校验与测试

```bash
python scripts/run_tests.py
```

Linux / CI 环境也可使用官方流程：

```bash
scripts/make_stub.sh /tmp/stub
PYTHONPATH=/tmp/stub python scripts/build_index.py --check
PYTHONPATH=/tmp/stub:providers/qidian python -m pytest -q providers/qidian
```

## 许可

GPL-3.0-or-later，与 Calibre-Web-Automated 保持一致。
