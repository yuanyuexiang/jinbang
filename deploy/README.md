# 生产部署

部署使用 `root@112.2.90.246:40022`，网站为 `http://112.2.90.246:40080`，部署目录为 `/opt/jinbang`。
网关将公网 `40022` 转发到主机 `22`，将公网 `40080` 转发到主机 `80`。
生产使用独立的 `compose.prod.yml`，网页容器将容器端口 `80` 发布到主机 `80`。
API、worker、PostgreSQL 和 Redis 使用 Compose 内部网络；
当前附件使用共享 uploads 卷，未使用的 MinIO、PDF 转换和 LLM 网关不在本次部署中启动。

## 首次配置

1. 确保目标主机已安装 Docker Compose 插件、Python 3、flock 和 curl，且主机 `80` 可供金榜使用。
   CD 会自动执行 `init-production.sh`，也可在目标主机以 root 手动执行。
   它创建 `/opt/jinbang/.env`，生成随机数据库密码、令牌密钥和管理员初始密码，权限为 600；
   已存在的文件保持不变。变量说明见 `production.env.example`。
   `JB_ADMIN_PASSWORD` 仅用于空库首次创建 admin；后续修改此变量不会重置现有账号。
2. 镜像使用阿里云容器镜像服务 ACR，默认仓库地址为 `registry.cn-hangzhou.aliyuncs.com`，
   命名空间为 `yuanyuexiang`，需创建私有仓库 `jinbang-api` 和 `jinbang-web`。
   以 ACR 控制台提供的公网登录地址为准；若与默认值不同，在 GitHub `production` 环境
   Variables 中设置 `REGISTRY`（仅主机名，不含协议），命名空间可用 `REGISTRY_NAMESPACE` 覆盖。
   新版个人实例地址通常为 `crpi-xxx.cn-<region>.personal.cr.aliyuncs.com`。
   确保 runner 和部署机能访问该仓库。runner 从 Docker Hub 拉取 `pgvector/pgvector:pg15`
   和 `redis:7-alpine`，以镜像 ID 生成标签并同步至 `jinbang-api` 仓库，部署机统一从 ACR 拉取。
3. 在 GitHub 仓库 Settings → Environments 创建 `production`，添加下列 Secrets：

   | Secret | 内容 |
   | --- | --- |
   | `DEPLOY_HOST` | 目标服务器 IP：`112.2.90.246` |
   | `DEPLOY_USER` | SSH 用户：`root` |
   | `DEPLOY_SSH_KEY` | 可登录目标主机 root 的完整 SSH 私钥 |
   | `REGISTRY_USERNAME` | ACR 控制台「访问凭证」中的登录用户名 |
   | `REGISTRY_PASSWORD` | ACR「访问凭证」中设置的镜像仓库登录密码 |

   在 `production` 环境的 Variables 中设置 `DEPLOY_PORT` 为 `40022`。SSH 未配置端口时使用 `22`。
   在仓库级 Actions Variables 中设置 `DEPLOY_WEB_URL` 为 `http://112.2.90.246:40080`。

   镜像推送和部署拉取均使用上述 ACR 凭据。`REGISTRY_PASSWORD` 是独立设置的仓库密码，
   不是阿里云控制台账号登录密码；无需 GitHub Packages 写入权限。

   `deploy/known_hosts` 固定目标主机的 SSH 公钥，非默认端口使用 `[主机地址]:端口` 格式。
   主机重装后需核对并更新公钥。
   本地 `ci-cd.md` 含私钥，已加入 Git 忽略；Docker 构建上下文使用白名单，排除凭据和客户样本。
4. 将工作流及配套部署文件推送至 `main`。首次 CI 通过后自动部署；也可在 Actions → CI/CD 手动运行 main。
   其他分支和 PR 只执行检查，不部署。CI 同时校验部署脚本语法、生产 Compose 和主机公钥记录。
   缺少 Secrets 时，部署任务会明确报出对应名称；私钥需完整保留 BEGIN/END 行，且不带口令。

## 发布过程

企业资料通过官方公开查询入口和原件导入补全。API 和 worker 共用一个镜像。Poppler 提取 PDF 文字层，
扫描页和图片由本地 MinerU 4.5.7 Basic 识别，识别失败或质量检查发现问题时再调用 Standard。
导入企业登记原件前先预览候选字段，确认创建时再保存档案和附件。

### 本地 OCR 运行环境

镜像将 MinerU 安装在独立的 `/opt/mineru` 环境，`JB_MINERU_BIN` 指向其中的 `mineru-kit`。
构建时以应用用户下载 ONNX 小模型和 llama.cpp 视觉模型，断网校验后保存在镜像内的
`/home/appuser/.mineru`。首次构建需要访问模型仓库。本地 Linux arm64 镜像中的模型文件约占 1.6 GiB，
独立 Python 环境约占 687 MiB。Standard 处理密集表格时占用更多 CPU 和内存，调高 worker 并发前请在目标主机测量峰值。
运行时使用本地模型并关闭遥测和更新检查。不要用空卷覆盖 `MINERU_HOME`。

模型来源默认为自动选择。若构建网络只能访问 ModelScope，可在仓库根目录执行以下命令。

```bash
docker compose build --build-arg MINERU_DOWNLOAD_SOURCE=modelscope jb-api jb-worker
```

可在已启动的服务内独立校验两档模型。以下命令适用于本地 Compose，生产环境请使用对应的发布配置。

```bash
docker compose exec jb-api sh -c '"$JB_MINERU_BIN" models verify --tier standard'
docker compose exec jb-worker sh -c '"$JB_MINERU_BIN" models verify --tier standard'
```

Standard 的校验同时覆盖 Basic 所用的小模型。若校验失败，请检查镜像构建日志、模型目录和文件权限。
向第三方提供在线服务时请在产品界面或公开文档中显著标明使用 MinerU。商用门槛和分发要求见
[MinerU 许可协议](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)，以对应安装包附带的版本为准。
镜像包含 [ONNX 小模型](https://www.modelscope.cn/models/OpenDataLab/MinerU-4.5_models_onnx)
和 [MinerU2.5-Pro 的 GGUF 量化权重](https://www.modelscope.cn/models/jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF)。
向客户分发镜像前请核实第三方 GGUF 量化权重的再分发授权，并保留软件、模型及依赖的许可和版权声明。

### 发布与校验

CI 完整通过 → 在 GitHub Linux runner 构建 amd64 镜像 → 将应用和依赖镜像推送阿里云 ACR →
SSH 上传本次 Compose 和镜像引用 → 从 ACR 拉取镜像 → 停止 API/worker → 备份数据库 → 执行 Alembic →
启动并等待容器健康 → 从主机端口 `80` 检查首页及 `/api/health` → 更新 `current` 和 `previous` 链接 →
由 GitHub Actions 通过公网地址复查首页及 `/api/health`。

应用发布期间会有短暂不可用。主分支发布串行执行，服务器另用 flock 防止并发部署。
worker 默认并发为 1，可通过服务器 `.env` 中的 `JB_WORKER_CONCURRENCY` 调整。
worker 探针只通过 broker 向本容器发送 Celery ping，不导入解析和数据库业务模块；
启动宽限期为 60 秒，单次探针上限 30 秒，应用启动等待上限为 360 秒。
Secrets 不写入镜像或发布文件；业务环境变量始终从目标主机 `/opt/jinbang/.env` 读取。
部署通过 SSH 标准输入传入镜像仓库密码，使用独立的临时 Docker 配置目录，
部署结束后删除；不会覆盖服务器已有 Docker 登录配置。
日后手动拉取私有镜像需另行登录 ACR，或重新运行工作流；本地已有镜像的回退不需要登录。

## 故障与恢复

- Actions 通过 `deploy/ci-ssh.sh` 分两次建立 SSH 连接。构建前，工具检查和环境初始化在同一会话完成。
  构建后，创建发布目录、上传文件和启动部署共用另一条连接。两阶段各自结束时关闭连接。
- 如果日志在 `SSH connected` 之前出现 `Connection closed`、连接重置、拒绝连接或超时，
  仅建连会在 5 秒、10 秒后各重试一次。仍失败时，按 Actions 日志的 UTC 时间核对网关转发和服务器 sshd 日志。
  公钥认证或主机密钥校验失败时立即停止，检查对应的部署密钥和已核验的主机公钥。
- 连接建立后，远端命令和上传均只执行一次。若在 `Starting remote deployment` 后断线，
  先检查服务器上的部署进程、`current` 指向、容器状态和数据库迁移进度，再决定是否重跑。
- 镜像拉取失败：不停止现有应用。
- 备份或迁移失败：应用保持停止，发布返回失败；先检查迁移状态和备份，再决定恢复。
- 容器或主机 HTTP 检查失败：有旧版本时自动恢复旧应用镜像，工作流仍返回失败；首次发布则停止应用。
- GitHub Actions 的公网检查失败时，工作流报错，主机上已通过本地检查的版本继续运行。
- 失败时先输出容器状态、OOM 标志和健康检查历史，再执行恢复或停止。
  同时输出失败步骤（容器启动、API、首页）、退出码、主机内存和 memory/I/O pressure。
  主机上的 API 和首页探测各有 300 秒重试预算，单次请求最多 15 秒。
  若 worker 已打印 `ready` 但探针启动超时，检查主机可用内存、CPU 和 I/O；
  共享主机资源耗尽仍可能导致发布失败，延长等待时间不能替代容量调整。
- 自动恢复**不回退数据库结构**。迁移必须保持上一版本应用兼容；破坏性迁移需要单独维护窗口。
- 数据库备份在 `/opt/jinbang/backups/<release>.dump`。备份不含 uploads 附件，附件卷应另行备份。
- 发布目录、数据库备份和旧镜像暂不自动清理，需定期按保留策略维护。

检查当前服务：

```bash
cd /opt/jinbang
docker compose --env-file .env --env-file current/release.env -f current/compose.prod.yml ps
docker compose --env-file .env --env-file current/release.env -f current/compose.prod.yml logs --tail 100
```

若新版本发布成功后需要回退，确认数据库兼容后，使用 `previous` 的 Compose 和 release.env
执行 `up -d --no-build --pull never --wait`，验证首页和 API 后再调整 current 链接。
若发生迁移失败或备份恢复，先停 API/worker，并由维护者确认对应备份及数据损失范围；
不要直接运行 `down -v`，也不要盲目降级数据库。

配置依据：[Compose 端口映射](https://docs.docker.com/reference/compose-file/services/#ports)、
[Compose 健康等待](https://docs.docker.com/reference/cli/docker/compose/up/)。

镜像认证依据：[阿里云 ACR 访问凭证](https://www.alibabacloud.com/help/en/acr/user-guide/configure-access-credentials)。
