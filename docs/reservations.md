# 节点预约看板

节点预约在工作台四宫格下方独占一行。四宫格原位置显示「CKPTS 权重分布」，
使用原 `weightDistributionPanel()` / `storageMap()`，保留 H800 / NAS 切换与详情入口。

## 数据与口径

- 登录后的 `/api/reservations` 通过当前用户的 SSH worker 只读执行
  `scontrol -o show reservation`、`scontrol -o show node`、`squeue`，缓存 25 秒。
  使用 Slurm 展开节点列表，不根据节点状态或预约名称推测受益人。
- 显示 ACTIVE / INACTIVE 预约、Users、Accounts、Groups、起止时间、分区。
  Users 的负号表示排除名单，界面明确显示「除以下用户」。
- 当前使用者来自节点上已分配的作业；与该 reservation 不关联的作业单独提示。
  Slurm 查询失败保留上次数据并标记过期，首次失败不显示空列表。
- 「覆盖 GPU」是 ACTIVE 预约涉及节点的物理 GPU 总数，重叠节点只计一次，
  不是部分节点预约获准使用的 GPU 配额。
- 「已分配」读取节点 AllocTRES，优先取非类型 GPU 汇总，避免重复计算。
- 实时利用率来自现有 `/api/gpu-live` 的物理 GPU 忙碌度，包括空闲卡。
  均值按实际观测卡加权；没有或超过 75 秒的样本留空，不当作 0。
  全部和逐节点的样本覆盖数在不完整时显示。它不表示某个用户的独占利用率。
- 每 30 秒更新；隐藏页面不轮询。保留刷新按钮，分别标明预约与 GPU 采样时间。
  本组件不创建、修改或取消预约。

Slurm 访问控制依据：[scontrol 预约参数](https://slurm.schedmd.com/scontrol.html#SECTION_RESERVATIONS---SPECIFICATIONS-FOR-CREATE-AND-UPDATE-COMMANDS)。

## 验证

`python -m unittest test_reservations` 覆盖共享节点、排除名单、类型 TRES
去重、缺失作业、缺失节点、无预约、ALL 节点、失败后缓存过期标识。
前端通过生产 CSP 下的浏览器测试，真实采样快照验证深浅色、默认与 Liquid
主题的 1440 / 820 / 390 宽度，无采样、失败、空预约状态和旧图表代码保留。

增量发布只替换 charts.js / charts.css 的内联内容，在当前线上 server.py
增加单个只读路由，并新增 reservations.py；不会回退线上其他后端改动。
publish.sh 也已包含新模块，供后续完整发布使用。

## 24 小时趋势

复用 `/api/gpu-efficiency` 的 30 秒物理 GPU 去重样本，每节点返回 288 个
5 分钟均值、覆盖率、整个 24 小时有效样本均值及低于 10% 的卡时占比。
与实时利用率并列展示；不以当前作业或当前 GPU 分配反推历史。
缺测处断线，覆盖不足 90% 的区间在图底标记。支持悬停、触屏点按、键盘方向键读数。
预约开始时间由 Slurm worker 转为 Unix 时间，避免浏览器时区改变边界；窗口内
开始点用虚线标记，之前区域灰显。24h 汇总仍对应完整窗口，不伪称为预约后的专属指标。
历史缓存按既有 60 秒刷新，实时与预约按 30 秒刷新。

`python -m unittest test_reservations test_reservation_trends` 验证采样去重、5 分钟
分桶、无采样与真实零值、覆盖率、低利用占比，并保留原小时统计。
