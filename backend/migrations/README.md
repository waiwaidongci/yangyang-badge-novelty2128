# 数据库初始化

`bootstrap.py` 按 SQLAlchemy 模型初始化 v1 表结构。后端启动时执行，worker 在后端健康后启动。演示台账与账号使用自然键补齐，后续更新数据时通过导入建立独立快照。

当班误叫回额度保存在 `shift_budgets`（每班一行，记录上限与已用），逐件预扣保存在 `quota_reservations`（`run_id + part_id` 唯一）。运行行记录 `shift`、`trial_key`（同一次试算的重试键）与已保留/已退额度。新增列只随 `create_all` 建立，旧库升级需自行补充。 
