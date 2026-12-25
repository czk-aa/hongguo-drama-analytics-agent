"""公开元数据采集：红果短剧官网（hongguoduanju.com）的剧集目录与详情。

边界说明（与 ingest 层保持一致的约定）：
- 只采集官网 SSR 页面里已经公开渲染的元数据：剧名、题材、标签、集数、
  上线时间、演员、备案号、评级等；
- 不使用任何账号、Cookie、登录态，不调用需要签名或设备指纹的客户端接口；
- 不下载视频流、不解析播放地址、不碰付费内容。

产出是符合 ingest/ods_contract.yaml 的 ods_drama / ods_episode CSV，
交给 ``python -m ingest.cli load`` 落湖，再走原有 transform 链路。
"""

from __future__ import annotations
