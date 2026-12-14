"""AI 智能体包：自然语言问数 → 指标取数 / 临时取数 → 图表 spec + 自检。

模块分工（按数据流顺序）：
    slots    中文槽位抽取（时间/维度/筛选/TopN），规则优先
    router   意图路由（指标查询 / 临时取数 / 口径问答 / 拒答）
    semantic 语义层取数：用指标模板的分子分母重新聚合，保证口径正确
    nl2sql   LLM 生成 SQL + 报错回灌自修复
    predict_tool 爆款预测工具：加载 predict 包的模型给新剧打分
    sqlguard AST 级只读校验（白名单表、禁 DML、强制 dt、LIMIT 上限、禁笛卡尔积）
    chart    按结果形态选图表并产出 Vega-Lite spec
    critic   数值合理性 / 样本量 / 口径一致性自检
    graph    LangGraph 状态机编排
    cli      命令行问答入口
"""
