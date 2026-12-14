"""真实数据接入：按 ODS 契约校验 CSV/JSON 导出文件并落湖。

边界说明：这里只做"导出文件 → ODS"的导入与校验，不包含爬虫、不处理登录态。
导入后的分层加工、指标、看板与 Agent 与仿真数据完全共用同一条链路。
"""

from __future__ import annotations
