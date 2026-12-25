# 公开元数据采集（collect）

从红果短剧官网 `hongguoduanju.com` 采集**已经公开渲染**的剧集元数据，
输出符合 `ingest/ods_contract.yaml` 的 CSV，交给 `ingest.cli` 落湖。

## 边界（和 ingest 层约定一致，不做的事）

| 不做 | 原因 |
| --- | --- |
| 登录 / Cookie / 账号态 | 只用匿名请求官网 SSR 页面 |
| 客户端接口与签名 | 不逆向 `x-bogus` 一类签名，不用设备指纹 |
| 视频流下载、play_url 解析 | 涉及版权与平台协议 |
| 伪造时长、出品方、付费节点 | 缺失字段留空，**不编造**，避免污染下游指标 |

## 数据来源

官网是 Next.js SSR，页面数据内联在 `<script>_ROUTER_DATA = {...}</script>`。
`collect.fetcher` 用括号配平切出该 JSON（正则会在字符串里的花括号处截断）。

- `/category?page=N` → `loaderData.category_page.recommendList`（每页 24 条）
  - 字段：`series_id` `series_name` `episode_cnt` `tags` `series_intro`
    `series_cover` `rating` `series_like_count` `series_favorite_count`
    `hot_score_data` `celebrities` `vid_list` `record_number`
  - `pagination.totalPages` 用于翻页终止
- `/detail?series_id=X` → `loaderData.detail_page.seriesDetail`
  - 字段：`first_visible_time`（Unix 秒，按时区 UTC+8 取自然日）
    `record_number` `series_episode_info.series_status` `tags` `celebrities`

## 用法

```bash
# 预览一页（24 部），不写文件
python -m collect.cli --pages 1 --dry-run

# 抓 5 页并生成 CSV
python -m collect.cli --out data/inbox --pages 5 --delay 1.2

# 抓完全部页（约 34 页 / 800 部）并直接落湖
python -m collect.cli --out data/inbox --pages 0 --load --lake data/lake
```

Windows 下等价命令：

```powershell
pwsh scripts/dev.ps1 collect
```

## 输出与字段映射

### `ods_drama`（剧集维表）

| 契约字段 | 来源 |
| --- | --- |
| `drama_id` | `series_id`（19 位，**全程按字符串处理**） |
| `drama_name` | `series_name` |
| `genre` | `tags[0]`（官网标签从粗到细排列，首项是大类） |
| `episode_cnt` | `episode_cnt`（详情优先，列表兜底） |
| `online_date` | `first_visible_time` → UTC+8 自然日 |
| `producer` | **官网不公开，留空** |
| `lead_actor` | `celebrities` 前两位真正演员（跳过 `is_label` 条目） |

### `ods_episode`（分集维表）

| 契约字段 | 来源 |
| --- | --- |
| `episode_id` | `sha1(drama_id:episode_no)` 取 15 位，**确定性派生** |
| `drama_id` | 同上 |
| `episode_no` | 1..`episode_cnt` |
| `duration_sec` | **官网不公开，全部留空** |
| `is_pay_node` | 仅 `vid_list` 覆盖到的前几集给 `0`，其余留空 |

`episode_id` 由哈希派生而不是抓来的，是为了保证**同剧同集重跑得到同一主键**，
否则 `ods_episode` 每次导入都会因主键漂移被判重复。

## 已知局限（重要）

1. **官网只公开前几集 `vid_list`（通常 5 条）**，没有逐集时长和付费节点，
   所以 `ods_episode` 是"集号骨架"而不是完整分集数据。
2. **`producer` 恒为空**，出品方维度在本数据源下不可用。
3. 契约里 13 张表有 11 张是**经营数据**（播放事件、订单、会话、投放），
   属于平台内部埋点，外部抓不到。本次采集只能填 `ods_drama` / `ods_episode` 两张维表。
   要把看板指标跑起来，那 11 张仍需按契约导出。
4. 官网结构随时可能变化。解析失败会抛 `CrawlError` 并以退出码 2 结束，
   不会静默产出空数据。

## 测试

```bash
python -m pytest tests/test_collect.py -q
```

测试全部离线（假 session），覆盖：括号配平解析、5xx 重试 / 404 不重试、
**19 位 ID 精度**、时间戳越界丢弃、契约字段完全对齐、CSV 经 `ingest load` 落湖。
