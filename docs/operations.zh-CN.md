# H800 Atlas 部署与运行参考

## 集群访问与身份认证

团队共用部署在 H800-node11 的服务，每位同事通过内网或 VPN，用自己的 H800 SSH 账号登录。

1. 连上能访问 H800 的内网或 VPN，打开 [Atlas 域名登录页](https://atlas.int.mintibot.com/login)。也可以使用[原有 IP 入口](http://100.64.0.71:18771/login)或[节点 HTTPS 入口](https://h800-node1.int.mintibot.com:18770/)。
2. 输入**自己的 H800 SSH 用户名和密码**。在「登录节点」选择 node11 至 node16。Atlas 用所选节点的 SSH 服务验证身份，再以该 Linux 用户启动工作进程。右上角显示实际连接的主机名。退出登录可以重新选节点，浏览器会记住上次成功的选择。网页入口和 Tianji 上传服务部署在 node11。浏览器到服务器的 HTTP 连接会明文传输登录信息；需要加密时使用 HTTPS 或下面的 SSH 隧道。
3. 登录后，右上角会显示当前账号。「文件管理」「训练记录」和 checkpoint 使用该账号的权限，H800 数据集目录由团队共享；「集群看板」展示 Slurm 允许查看的全局作业，并高亮自己的任务。训练剩余时间仅对作业本人显示。
4. 点击右上角头像或用户名可打开[使用指南](http://100.64.0.71:18771/#guide)、编辑个人信息或查看名片。使用完毕，从此菜单选择「退出登录」。登录从验证成功起有效 24 小时，期间可以关闭页面并在同一浏览器重新打开。

**内网地址打不开，但可以 SSH 到 H800 时**，向维护者取得完整的 `client/` 目录。Windows 双击「打开工作台.cmd」，macOS 或 Linux 在该目录执行 `sh start.sh`。输入自己的 SSH 用户名，按终端提示认证，保持终端打开，再访问 [本机隧道入口](http://127.0.0.1:18769/) 并登录。脚本使用 OpenSSH 连接 `36.103.247.214:60011`，将本机 `18769` 转发到节点回环端口 `18768`，并用随包的 `known_hosts` 校验主机身份。隧道支持 SSH 密钥，网页登录仍使用账号密码。详见[客户端使用说明](../client/使用说明.txt)。

## 平台功能与数据来源

用户通过 H800 账号完成认证后，在「资源目录 → Checkpoints」里打开训练任务，点击「上传到 Tianji」即可。Atlas 使用公共账号 `user`，将推理所需文件保存到 `/WD/tianji/models/<训练目录名>/<checkpoint 名>/`。进度与 SHA-256 校验结果显示在个人操作记录中。若同名目录已有不同内容，页面会提示校验失败并保留已有文件。

Tianji 的 SSH 凭据只需由 Atlas 部署账号配置一次。发布脚本启用 `h800-atlas-tianji.socket`。每次上传由登录用户的进程打开 checkpoint，由服务端使用已验证的 SSH 主机密钥和部署账号的认证配置连接 Tianji。采用密码认证时，凭据文件为部署账号的 `~/.config/h800-atlas/tianji.password`，权限设为 `600`。

| 页面 | 常用操作 |
| --- | --- |
| 工作台 | 查看作业总数、运行中和排队中的作业、checkpoint 数量，以及各存储位置的余量。`/home` 使用当前用户的 30 GiB 配额计算。 |
| GPU 用量排行 | 按当前账号可见的 Slurm 记账记录，汇总近 7 天或 30 天实际分配 GPU 的作业，包含训练、推理、评测和其他用途。可按 GPU 卡时、时段内作业时长、作业数或 Slurm 作业完成率排序。个人名片单独展示训练结果。 |
| 个人头像 | 头像库提供 48 款黑白太空插画，分为探路者、深空航行、月面勘探三组。账号会获得固定的默认头像。在右上角头像菜单选择「编辑个人信息 → 更换头像」，可选择预设或上传照片，保存后会同步到工作台、用量排行和集群看板。网关账号在 `~/.local/share/h800-atlas/avatars/` 保存头像，可跨版本保留。上传照片需要网关的 Python 环境提供 Pillow。 |
| 个人名片 | 点击账号名，可查看头像、本人填写的简介、近 7 或 30 天的训练统计，以及 H800 数据集和 checkpoint 数量。所有名片显示同一份共享数据集数量。个人训练目录和 checkpoint 数量在该账号同步或按路径检索后更新。团队成员可查看简介和汇总数量，个人文件路径留在各自的资源目录。 |
| 文件管理 | 浏览、搜索自己的 Home、workspace、data、scratch 和已存在的 BodyPipeline 个人目录，查看文件信息并复制路径。 |
| 训练记录 | 查看 Slurm 作业、失败和重启记录、Step 进度和 epoch 分界。运行中的详情约每 10 秒同步。点击 loss、学习率、梯度范数或每步耗时等指标可放大曲线、查看采样点并调节平滑强度。 |
| 资源目录 | 按机器人和存储位置筛选数据集。H800 共享索引包含 /data/share/bodypipeline/runtime-gzqherry/data 及已有的四个补充数据目录，每五分钟采样。点击「按路径检索」可递归扫描当前 SSH 账号可读的训练目录，结果保存到个人索引。在 Checkpoints 子页按训练任务展开权重，查看已有的 step、epoch、loss 和 H800 / NAS 副本，复制路径。 |
| 集群看板 | 查看各节点的 GPU、CPU、用户、运行时长、申请时限和排队情况。运行中的任务显示已分配资源，排队任务显示申请资源；自己的训练有近期步速时，还会显示预计剩余时间。 |

曲线来自当前作业可读的 Slurm 输出、W&B 本地历史、OpenPI 导出和 SwanLab 标量记录。Atlas 会读取 Slurm 日志中 W&B 公布的 run 路径或 ID，在提交目录、日志目录和作业专属导出中查找，并在需要时后台索引个人 home、workspace、data 和 scratch 目录。索引按本地 run 元数据的 Slurm 作业号或已知 run ID 匹配。没有匹配或出现多个候选时，点击「关联 W&B run」选择候选或填写 run 目录、.wandb 文件的绝对路径。关联按登录账号和作业号保存在个人 home 中，可在训练详情更改。团队统一使用部署时安装的 W&B 读取器，训练环境无需额外安装 Atlas 依赖。首次部署读取器需要 Python venv、pip 以及可用的软件包源。运行节点私有磁盘上的 run 需要导出到登录节点可读的位置；如果训练关闭了相关元数据，可在该作业自己的 Slurm 日志中保留 W&B 初始化时输出的 run 路径。训练完成预估会随迭代速度变化。

「资源目录 → Checkpoints」按训练任务汇总 H800、NAS、Grus 和 Tianji，同一任务的同一步数只计一次。来源标签统计各位置覆盖了多少个 checkpoint，详情列出副本的实际路径、大小和校验状态。旧推理副本可根据唯一匹配的完整任务目录名归组，来源有歧义的条目保留在原目录。按任务展示旧副本不会赋予它“已上传”状态。

在「资源目录 → Checkpoints」打开某次训练，点击权重旁的「上传到 Grus」。Atlas 使用当前 H800 用户的 SSH 身份，将推理权重、配置和可用的 tokenizer 等配套文件写入 `/mnt/data0/arx_ckpts/<训练目录名>/<checkpoint 名>/`。提交前可核对来源和完整目标路径，修改训练任务目录名。新目录按来源账号和训练路径区分，节点本地 scratch 同时区分节点。已有但缺少来源记录的任务目录保留供读取，新上传请选择独立目录名。只有与来源及内容校验记录匹配的副本才显示为已上传。后台逐文件比对 SHA-256 后发布，进度、目标路径和错误显示在「Checkpoint 操作记录」。此副本用于推理，训练恢复所需的优化器和随机状态保存在 H800 或完整的 NAS 备份中。用户需在 H800 配置到 Grus 的 SSH 公钥和已核实的主机指纹，可在自己的 SSH 配置中为 Grus 的 IP 设置远端用户名。

### TensorBoard 和 metrics.log

在「训练记录」选择作业后，Atlas 会从 Slurm 提交目录和可读的作业日志目录查找指标。可以将输出放在 `runs/slurm-<作业号>/` 下，也可以在作业独占的提交目录写入含 `job_id` 的 `SUBMISSION.json`，再把指标写到其 `results/<实验名>/` 下。多人或多作业复用同一目录时，建议使用每个作业独立的子目录。保留分配后重启的训练可以用 `attempts/<次数>/` 隔离各次输出。

支持 TensorBoard event 标量、含 Global Step 和指标分区的表格型 `metrics.log`，以及每行包含 `step` 或 `global_step` 和数值指标的 JSON 日志。曲线保留各来源原始步号，环境奖励与评估奖励分别显示。「日志依据」列出实际读取的文件。TensorBoard 读取器随 Atlas 部署，训练用户无需单独安装。

## 初始部署

以下命令适用于当前 H800 环境，使用部署账号 `gzqherry` 在 **H800-node11** 上执行。源码示例目录是 `/workspace/gzqherry/src/H800-Atlas`，运行时发布目录是 `/workspace/gzqherry/h800-atlas-team`。更换部署账号或发布目录时，需要同步修改发布脚本和两个 service 文件中的绝对路径。

### 1. 检查节点环境

- 当前部署使用 Linux、Python 3.10、OpenSSH、`sshpass`、`curl`、`flock`、GNU coreutils 和用户级 systemd。前端静态文件随仓库提交，发布脚本直接组装页面。
- 节点需要能运行 `squeue`、`sacct`、`sinfo`、`scontrol` 等 Slurm 命令。登录用户需要能通过密码 SSH 到节点的 `127.0.0.1`，并能读取发布目录。
- 部署账号需要能写入发布目录及 `/scratch/gzqherry`。常驻运行依赖用户级 systemd；当前节点已为部署账号启用 linger，可用 `loginctl show-user "$USER" -p Linger` 核对。

### 2. 获取源码并发布

以下命令通过 HTTPS 获取公开源码，并在现有 H800 环境中发布服务。

```bash
mkdir -p /workspace/gzqherry/src
cd /workspace/gzqherry/src
git clone https://github.com/GzqHerry/H800-Atlas.git
cd H800-Atlas
sh publish.sh
```

发布脚本会校验 Python 源码、组装网页、创建版本目录并切换 `current`，然后启动登录网关和每 5 分钟一次的节点历史采样。成功时终端会输出 `H800 Atlas release <版本号>`。详见[发布脚本](../publish.sh)。

### 3. 配置团队直连入口

基础部署会监听 `127.0.0.1:18768`，可立即配合 SSH 隧道使用。团队内网 HTTP 入口由部署账号的 `~/.config/h800-atlas/http.json` 控制。当前节点使用以下配置。首次配置时先运行 `mkdir -p ~/.config/h800-atlas`，再将下列 JSON 保存到该文件。

```json
{"address": "100.64.0.71", "port": 18771}
```

团队域名在反向代理上终止 TLS，上游为 `http://100.64.0.71:18771`。代理传递 `Host: atlas.int.mintibot.com`（不带端口），并透传浏览器的 Origin。网关在 `gateway.py` 中按 Host 配对校验 POST 请求的 Origin：

| 上游收到的 Host | 允许的 Origin |
| --- | --- |
| `atlas.int.mintibot.com` | `https://atlas.int.mintibot.com` |
| `100.64.0.71:18771` | `http://100.64.0.71:18771` |

HTTPS 入口读取同目录下的 `https.json`，字段为 `address`、`port`、`hostname`、`cert` 和 `key`。后两项填写节点上证书链和私钥的绝对路径。客户端需要信任该证书，证书需覆盖访问域名。配置监听地址或证书后执行 `systemctl --user restart h800-atlas.service`，再向授权用户分发访问地址。

### 4. 验证服务

```bash
systemctl --user is-active h800-atlas.service h800-atlas-sample.timer
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18768/
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18768/api/overview
```

两个单元应当都是 `active`。首页应返回 `200`；未登录时访问个人接口应返回 `401`。最后用自己的账号从团队登录页进入，核对右上角用户名、个人目录和集群节点列表。

### 可选：启用 NAS 权重归档

资源目录区分两个 NAS：`NAS · datasets` 使用共享挂载 `/nfs/datasets`；`NAS · Orion` 对应 SSH 归档服务器 `172.30.80.1`。两个位置的副本、上传状态和队列分别显示。Orion 使用管理员确认的 `orion.known_hosts` 和当前 H800 用户自己的 SSH 身份，连接或授权失败会明确显示原因。历史上传记录仅用于定位，完整内容重新校验通过后才作为清理依据。

“一键备份 NAS”可选择 datasets 或 Orion，先预览当前账号全部已登记的 H800 checkpoint，确认后由一个后台进程依次完整备份。来源变化、所选目标已有匹配备份和已有操作会跳过。新归档按账号隔离，支持目录、分布式分片和单文件格式。Orion 的新备份位于 `/mnt/orion/data/public/atlas-checkpoints-<用户名>`，旧目录保留。

已有镜像可通过“核验已有 NAS 镜像副本”恢复关联。镜像相对路径或保存的输出路径只用于寻找候选；完整文件清单及内容校验通过后，才在当前账号的 `~/.local/share/h800-atlas/nas-receipts` 保存来源对应记录。目标或来源发生变化时记录失效。“清理已备份 Checkpoints”在用户确认后再次核验完整内容，再删除 H800 副本；上传、核验均不会自动删除本地文件。实现见 [NAS 模块](../nas.py)和[副本核验模块](../nas_reconcile.py)。

## 版本更新与回退

**维护者在开发机提交并推送改动后，还要到 H800 上执行发布。** 当前流程由 `publish.sh` 切换线上版本。只更新 README 时，推送到 GitHub 即可。

```bash
# 在 H800-node11 的源码目录执行
cd /workspace/gzqherry/src/H800-Atlas
git switch main
git pull --ff-only origin main
sh publish.sh
readlink -f /workspace/gzqherry/h800-atlas-team/current
```

已打开的可见标签页每 10 秒检查一次版本，从后台切回时也会检查。发现新版本后页面自动刷新，同事继续使用原网址即可。更新登录网关或重启服务会结束现有登录会话，需要重新登录。

若发布或登录异常，可用 `journalctl --user -u h800-atlas.service -n 80 --no-pager` 查看网关日志。节点历史缺失时，查看 `systemctl --user status h800-atlas-sample.service`。需要恢复旧版程序时，在源码目录检出已验证的提交并再次运行 `sh publish.sh`；下次正常更新前切回 `main`。
