<h1 align="center">H800 Atlas</h1>

<details name="atlas-readme-language">
<summary><kbd>ZH</kbd> <strong>简体中文</strong></summary>

<p align="center">面向 Slurm 集群的训练监测、GPU 资源核算与 checkpoint 来源追踪</p>

## 系统概述

Slurm 作业记录资源分配的起止时间，训练过程则产生指标序列与 checkpoint。一次资源分配中可以发生多次训练尝试，同一 checkpoint 也可以保存在不同的存储系统。H800 Atlas 将作业、训练记录与权重副本关联，使研究人员能够从每日 GPU 卡时追溯到具体作业，检查训练指标，并定位指定步数的权重文件。

![深色工作台，展示作业数量、checkpoint 清单及四个存储卷的可用容量](docs/images/atlas-dark.png)

*图 1　个人工作台。上方汇总当前账号的作业与 checkpoint，下方展示各存储卷的可用容量。两版配图取自相同界面并使用相同数据。图 1–3 和图 5 使用演示数据，图 4 为集群实测快照。*

## 训练过程分析

训练视图按 Slurm 作业号关联日志与标量序列，支持 TensorBoard、Weights & Biases、SwanLab 以及符合格式的文本或 JSON 日志。各序列保留原始训练步数或 epoch 坐标。选中指标后可放大曲线、检查采样点并调节平滑强度。若同一次资源分配包含多次有记录的训练尝试，详情页分别展示各次尝试的结果与 Slurm 作业终态。

![训练损失放大视图，同一步数同时显示原始采样值和平滑值](docs/images/atlas-training.png)

*图 2　训练损失的逐点检查。在第 3,440 步，原始损失为 0.3762，平滑估计为 0.3809，二者可在同一采样位置对照。*

## 集群监测与 GPU 资源核算

Atlas 每五分钟采集一次 Slurm 节点状态。空闲窗口热图覆盖最近十二小时，每个单元格取相应小时内的最后一次采样。个人 GPU 用量按自然日统计。每项作业对当天卡时的贡献，等于分配的 GPU 数乘以分配时段与当天重叠的小时数。例如，8 张 GPU 连续分配 2 小时，计入 16 卡时。

作业用途的判断依据包括作业名、关联的训练记录、提交脚本名，以及脚本中可识别的程序入口。证据不足的作业归入「用途待识别」，其卡时仍计入总量。点击图中色块可查看该项统计包含的作业号。

![节点空闲卡数热图及按工作负载用途分组的每日 GPU 卡时](docs/images/atlas-accounting.png)

*图 3　左图给出各节点在采样时刻的空闲 GPU 数。右图给出训练、评测、测试、推理及用途待识别作业的每日分配卡时。*

### 调度策略、节点分配与待调度作业

以下三个面板来自同一次集群采样，采样时间为北京时间 2026 年 11 月 21 日 13:03。账号名与作业名在公开配图中以代号展示。

![Slurm 调度策略面板，展示回填调度、多因子优先级权重和 train 分区](docs/images/atlas-cluster-policy-zh.png)

*图 4a　调度策略。等待时间、公平份额与 QoS 的配置权重均为 1,000。分区选择器用于查看该分区内待调度作业的优先级排名。*

![六个 H800 节点的 GPU 与 CPU 分配、运行作业、逐卡利用率及显存用量](docs/images/atlas-cluster-nodes-zh.png)

*图 4b　节点资源分配。采样时 node11 尚有 1 张未分配的 GPU，其余五个节点的 GPU 均已分配。逐卡读数展示分配期间的利用率和显存用量。*

![待调度作业列表，展示分区、资源请求、申请时限及排队原因](docs/images/atlas-cluster-queue-zh.png)

*图 4c　排队明细。图中展示当时 18 个待调度作业中的前 5 个。排队原因列可区分等待资源、依赖未完成和用户暂停等情况。*

## Checkpoint 目录与存储管理

资源目录以训练任务和步数组织 checkpoint。同一步数在 H800、NAS、Grus、Tianji 和 AGX 上存在多个副本时，目录中合并为一个条目，详情页列出各物理位置。NAS 完整备份 checkpoint 目录或单文件权重，支持原生分布式和 Orbax 等格式。Grus、Tianji 和 AGX 支持推理文件与原生训练 checkpoint 原样上传；上传无需格式转换，与特定推理程序的兼容性单独说明。各目标按钮始终可见，并说明格式或连接不可用的原因。当前远端上传仍需从 node11 登录发起，跨节点支持尚未开放。共享传输服务通过该用户已认证的 SSH 会话，以其 Linux 身份读取所选节点的文件，并流式写入目标，无需暂存整份权重或分发服务端 SSH 凭据；发布副本前核对源文件稳定性及目标文件哈希。各目标独立排队，新副本按账号和来源区分。操作记录提供目标路径和校验结果；清理 H800 本地权重前，系统要求先核验完整的 NAS 副本。

![按训练任务分组的 H800 权重存储占用矩形树图](docs/images/atlas-checkpoints.png)

*图 5　示例中的六个训练任务在 H800 上共占用 424 GiB。每个矩形的面积与该任务已统计的 checkpoint 容量成正比。切换存储位置可查看 NAS 上的分布。*

## 外观与皮肤

右上角账号菜单 → 设置先选择「整体主题」：Atlas 经典或 Liquid Glass。后者是独立的全站主题，使用原版 Liquid Glass UI 的折射引擎、液态选择器、按钮、分段筛选、搜索框与开关。下方四组「个性化细节」默认折叠，按需展开，可继续自由搭配：

| 类别 | 当前选项 |
| --- | --- |
| 整体背景 | 默认、星空 |
| 组件风格 | 默认、iOS 玻璃（背景清晰度可选清晰或模糊，默认清晰，记住当前浏览器的选择） |
| Atlas 场景 | 月球基地、火星雪原、星际穿越（深空中的永恒号空间站，仅切换封面贴图） |
| 天气特效 | 无、大雪（可搭配任意场景） |

每组都有预览，点击即生效，设置保存在当前浏览器。浅色、深色和跟随系统外观继续独立设置。旧版的星空与城市选择会保留；旧版「大雪·火星」自动迁移为「火星雪原＋大雪」，之后场景与天气分别保存。新浏览器默认使用 Atlas 经典、经典背景、实色组件、月球基地和无天气特效。切换整体主题保留个人背景、封面、天气和经典组件偏好；Liquid Glass 接管组件语言，材质分组保留清晰度选择。「恢复经典默认」重置整体主题与这四组，不更改深浅外观与城市选择。构建方式与验收见 [Liquid Glass 主题说明](docs/liquid-theme.md)。

星空朝北、仰角约 32°，使用 5,044 颗 XHIP 恒星的 J2000 坐标，按设备当前时间与所选城市计算位置。默认北京，可切换上海、杭州、深圳、广州、成都、武汉或西安。星光随太阳高度渐隐或显现，月亮只在当前视野内绘制；每 30 秒更新。不模拟天气、光污染、岁差或自行，属于装饰性天文估算。

大雪天气提供「飘雪动画」和「组件积雪」独立开关，可清除已积雪。松散雪粉逐渐压实，在组件内部形成最多 30 像素的局部沉积，主体为实色，以细颗粒、冷色压实层和窄接触阴影呈现体积；按组件实际圆角贴合，封面与统计区的内部接缝不积雪。雪层在导航下方，额外避让菜单、标题和小型控件，不拦截点击；同一组件重绘后保留当前积雪。关闭飘雪或系统启用减少动态效果时停止动画，保留所选基地场景和已有雪层；后台页面暂停绘图，关闭大雪天气后取消动画帧。组件在不支持背景模糊或开启减少透明效果时使用实色回退。

积雪材质的参考、实现与验收见 [雪层渲染说明](docs/snow-rendering.md)。

星际穿越场景采用 1920×1440 黑底永恒号特写，保存为 `dist/interstellar-cover.webp`（[图片来源与处理记录](docs/interstellar-cover-source.md)），可搭配无天气或大雪。用深色留白突出右侧空间站的完整轮廓，不再使用粉色虫洞背景。主体等比显示，仅用 CSS 处理黑底融合与窄屏排版，不重新绘制或补画。图片随页面内嵌，不依赖外部图片服务。

空间站贴图默认绕圆环自身的投影中心旋转，每 60 秒一圈。用十二个舱段中心估计投影椭圆（原图中心约 947×702，短长轴比 .815，短轴角度 15.4°），通过投影矩阵与其逆矩阵包裹旋转，保持圆环倾角固定，舱段沿椭圆轨迹运动。「封面场景 → 星际穿越 → 空间站旋转」可暂停或继续，经典与 Liquid Glass 主题均支持；选择保存在当前浏览器。后台标签页及系统减少动态效果时暂停，不影响独立天气与场景选择。这是静态照片的透视近似，不能还原真实三维遮挡变化。

`dist/appearance.js` 的分组注册表负责皮肤种类与选项，新增款式在所属组扩展，不耦合其他组。`dist/appearance.css` 负责组件材质和主题，`dist/sky.js` 与 `dist/snow.js` 负责独立背景和季节效果，`dist/mars-snow-cover.webp` 是火星雪景封面（内置 ImageGen 生成，[生成提示词](docs/mars-snow-prompt.txt)）。`publish.sh` 将脚本、样式、封面和星表嵌入页面，无外部 CDN 请求。星表与 SunCalc 的授权文件位于 `dist/vendor/`。

## 系统架构与访问

浏览器通过网关连接所选 H800 节点的 SSH 服务完成身份认证。工作进程以该 Linux 账号的身份读取 Slurm 记录、日志和配置范围内的文件。集群视图展示当前账号可见的调度数据。存储用量排行通过 node11 的存储接口获取 `/home`、`/workspace` 和 `/data` 的目录用量，NAS 统一使用共享挂载点 `/nfs/datasets`，按登录账号的 Linux 权限访问，不再依赖额外的 SSH 密钥；NAS 排行统计与账号同名的目录。容量卡片直接读取 `/data` 原卷，并单独展示 NAS，不随个人目录的软链接改变统计目标。

源码仓库公开。访问已部署的工作台需要接入团队内网或 VPN，并使用获授权的 H800 账号。可直接通过 SSH 访问节点的用户也可使用隧道客户端。[工作台登录入口](https://atlas.int.mintibot.com/login) · [SSH 隧道客户端](client/)

## 部署与实现

参考部署环境采用 Linux、Python 3.10、Slurm 命令行工具、OpenSSH 和 systemd 用户服务。发布脚本组装前端资源、校验 Python 源码并启用对应版本。在其他环境部署前，需核对安装路径、主机配置及存储系统的接入方式。

[访问网关](gateway.py) · [用户工作进程](server.py) · [资源统计与训练序列](charts.py) · [发布脚本](publish.sh) · [部署与运行参考](docs/operations.zh-CN.md)

</details>

<details name="atlas-readme-language" open>
<summary><kbd>EN</kbd> <strong>English</strong></summary>

<p align="center">Experiment monitoring, GPU accounting, and checkpoint provenance for Slurm clusters</p>

## Overview

A Slurm job records a resource allocation. A training run produces a sequence of measurements and checkpoints. These records can diverge when training restarts within an allocation or when a checkpoint is copied to another storage system. H800 Atlas links the three records so that a researcher can trace a GPU-hour total to its contributing jobs, inspect the underlying training metrics, and locate each replica of a checkpoint.

![Dark workspace with job counts, checkpoint inventory, and free capacity on four volumes](docs/images/atlas-dark-en.png)

*Figure 1. Personal workspace. The upper panel summarizes the account’s jobs and checkpoints. The lower panel reports available storage on each volume. Both editions use matching data and views. Figures 1–3 and 5 use demonstration data. Figure 4 records a cluster snapshot. English interface labels are localized for this documentation.*

## Training analysis

The training view associates Slurm job IDs with logs and scalar histories from TensorBoard, Weights & Biases, SwanLab, and supported text or JSON logs. Each series retains its original step or epoch coordinates. Selecting a metric opens a larger plot with point inspection and optional smoothing. When an allocation contains multiple recorded attempts, the detail view distinguishes their outcomes from the final Slurm state.

![Expanded loss curve showing recorded and smoothed values at the same training step](docs/images/atlas-training-en.png)

*Figure 2. Inspection of a training-loss series. At step 3,440, the recorded loss is 0.3762 and the smoothed estimate is 0.3809. Both remain available at the selected point.*

## Cluster monitoring and GPU accounting

Atlas samples Slurm node state every five minutes. The availability heatmap displays the last sample in each hourly bin over a twelve-hour window. The personal usage chart aggregates GPU allocations by calendar day. For each job, Atlas multiplies the number of allocated GPUs by the hours that its allocation overlaps the day. An eight-GPU allocation spanning two hours contributes 16 GPU-hours.

Purpose labels use the job name, associated training records, submitted script name, and program entry points identifiable in that script. Jobs with insufficient evidence remain unclassified and still contribute to total GPU-hours. Selecting a segment reveals its contributing job IDs.

![Node availability heatmap alongside daily allocated GPU-hours grouped by workload](docs/images/atlas-accounting-en.png)

*Figure 3. The left panel reports free GPUs at sampled times. The right panel reports allocated GPU-hours for training, evaluation, testing, inference, and unclassified work.*

### Scheduling policy, node allocation, and pending jobs

The following panels share a single snapshot taken on 21 November 2026 at 13:03 CST (UTC+8). Account and job names are replaced by aliases.

![Slurm policy showing backfill scheduling, multifactor priority weights and the train partition](docs/images/atlas-cluster-policy-en.png)

*Figure 4a. Scheduling policy. Age, fair share, and QoS each have a configured weight of 1,000. The partition selector scopes the priority ranking to pending jobs in the selected partition.*

![Six H800 nodes with GPU and CPU allocations, running jobs, per-device utilization and memory readings](docs/images/atlas-cluster-nodes-en.png)

*Figure 4b. Node allocation. At capture time, node11 had one unallocated GPU and the other five nodes had none. The per-device readings show utilization and memory use within an allocation.*

![Pending jobs with partition, resource requests, time limits, and scheduling reasons](docs/images/atlas-cluster-queue-en.png)

*Figure 4c. Queue detail. Five of the 18 pending jobs are shown. The reason column distinguishes resource waits, dependencies, and user holds.*

## Checkpoint catalog and storage

The catalog groups checkpoints by training run and step. A step with replicas on H800, NAS, Grus, Tianji, and AGX appears once, with the physical locations available in its detail view. NAS supports full checkpoint backups. Grus, Tianji, and AGX accept both inference artifacts and unchanged native training checkpoints. Uploading does not require format conversion; compatibility with a particular inference runtime is a separate concern. NAS archives retain complete directories or individual weight files, including native distributed and Orbax checkpoints. Destination controls remain visible and explain unsupported payloads or unavailable connections. Remote uploads stream from the selected node through the user’s authenticated SSH session, using a shared transfer service; remote uploads currently require a node11 login, but users do not need the service account’s SSH credentials. Source files are read under the authenticated account. Transfers are hashed at source and verified again at the destination before publication. Each target has an independent queue and source-bound namespace. Transfer records expose destination paths and verification results, and local cleanup requires a verified full NAS copy.

![Treemap of H800 checkpoint storage grouped by training run](docs/images/atlas-checkpoints-en.png)

*Figure 5. The six example runs occupy 424 GiB on H800. Tile area is proportional to the recorded size of each run’s checkpoints. The storage selector also exposes the NAS inventory.*

## Architecture and access

The browser connects to a gateway that authenticates the user over SSH on the selected H800 node. A worker running under that Linux account reads Slurm records, logs, and files within the configured roots. Cluster-wide views reflect the scheduler data visible to the account. The storage ranking reads shared-volume measurements for `/home`, `/workspace`, and `/data` from the storage API on node11. NAS is the shared `/nfs/datasets` mount, accessed using the authenticated Linux account without separate SSH credentials. Its ranking measures account-named directories. Capacity cards read `/data` itself and show NAS separately; personal-directory symlinks do not change the volume being measured.

The repository is public. The deployed workspace requires access to the team network or VPN and an authorized H800 account. An SSH tunnel is available when the node is reachable directly. [Workspace sign-in](https://atlas.int.mintibot.com/login) · [Tunnel client](client/)

## Deployment and implementation

The reference installation uses Linux, Python 3.10, Slurm command-line tools, OpenSSH, and systemd user services. The release script assembles the browser assets, validates the Python sources, and activates a versioned release. For another installation, review the deployment paths, host configuration, and storage integrations before running the script.

[Gateway](gateway.py) · [Per-user worker](server.py) · [Accounting and training series](charts.py) · [Release script](publish.sh) · [Deployment and operations reference (Chinese)](docs/operations.zh-CN.md)

</details>
