---
id: docs-deployment-container-non-root-evaluation
kind: decision
status: current
owner: operations maintainers
scope: 容器非 root 运行(08-M5,票 #60 评估项 → 票 #83 落地):backend 镜像 runtime 阶段与生产/内网 compose 的 gateway、workflow-worker 已改为非 root 运行(默认 uid/gid 10001,部署脚本可解析/迁移);评估期的三项阻碍(CLI 凭据挂载路径、宿主 bind mount 属主迁移、DooD socket 访问)已全部落地对应改造;真实内网/aio 运行时验证(卷属主、凭据可读、沙箱拉起)仍待内网环境执行
last-verified: 2026-10-15
verified-against: 票 #83 变更集(backend/Dockerfile、docker/docker-compose*.yaml、scripts/deploy*.sh)与 backend/tests/unit/scripts/test_container_non_root.py、真实 `docker compose config` 输出
---

# 容器非 root 运行(08-M5,Issue #60 评估 → Issue #83 落地)

状态:**部署链改造已落地;真实内网运行时验证遗留** — `backend/Dockerfile` runtime 阶段以专用用户
`ideer`(默认 uid/gid 10001,构建参数 `IDEER_UID`/`IDEER_GID` 可改)运行,生产(`docker-compose.yaml`)
与内网(`docker-compose.intranet.yaml`)compose 的 gateway、workflow-worker 以
`user: ${IDEER_UID:-10001}:${IDEER_GID:-10001}` 启动。评估期记录的三项阻碍已按前置条件逐一落地(见下),
本文件保留原评估证据与阻碍分析,供审计追溯。

## 已落地(2026-10-15,票 #83)

评估文档列出的三项前置条件与对应落点:

1. **CLI 凭据挂载移出 `/root`,并入 opt-in overlay(08-M5 剩余项)**:生产基础 compose 不再默认挂载
   `~/.claude`、`~/.codex`;凭据只经 `docker-compose.cli-auth.yaml` overlay 挂载,目标改为
   `${IDEER_CLI_AUTH_HOME:-/home/ideer}/.claude|.codex`——凭据加载器按 `$HOME` 解析
   (`$HOME/.claude/.credentials.json`、`$HOME/.codex/auth.json`),非 root HOME 下自然生效;
   ACP 适配器在容器内运行的 claude/codex CLI 同样读 `$HOME`。dev compose(root,HOME=/root)需设
   `IDEER_CLI_AUTH_HOME=/root`(overlay 头部已注明)。
2. **数据目录属主迁移 + 运行时 UID/GID 参数**:`scripts/deploy.sh` 与 `scripts/deploy-intranet.sh`
   解析运行时身份(显式 env → 采用 IDEER_HOME 现有非 root 属主 → 默认 10001:10001),属主不一致时
   一次性 `chown -R` 迁移(root 直接执行;非 root 操作员经本地可用镜像的一次性 helper 容器),无法迁移
   时 fail-closed 并给出手工命令。deploy-only 密钥文件(`.better-auth-secret`、`.internal-auth-token`、
   内网 `.super-admin-password`)在迁移后恢复调用者属主,避免容器身份获得读取权。内网部署把身份固化进
   `env.intranet`(`IDEER_UID`/`IDEER_GID`),status/logs/stop 等命令插值同一身份。镜像内 uv/npm 缓存
   重定向到 `/tmp`(`UV_CACHE_DIR`/`NPM_CONFIG_CACHE`),任意运行时 uid 无需可写 HOME。
3. **DooD socket 访问策略定型**:`docker-compose.dood.yaml` 为 gateway/workflow-worker 增加
   `group_add: ["${DEER_FLOW_DOCKER_GID:-0}"]`;三个部署脚本(deploy.sh、docker.sh、deploy-intranet.sh)
   在追加 overlay 的 aio 分支用 `stat -c %g` 读取 socket 属组并导出 `DEER_FLOW_DOCKER_GID`。默认 0 在
   socket 不可探测(Docker Desktop)时需运维显式设置——已在 overlay 头部记录。

`IDEER_HOME` 之外的运行时写入面核查结论维持评估判断:extensions_config.json(生产 rw 挂载,迁移含它)、
`/tmp`(1777)、IDEER_HOME 内全部数据(sqlite、threads、skills views、lark 凭据树);runtime 镜像内
`uv run --no-sync`、clang-tidy/cppcheck、node/npx、lark-cli、healthcheck(python urllib)均非特权可用;
沙箱链路不受影响(ideer-sandbox 镜像自带降权启动,`local_backend.py` 以 cap-drop + no-new-privileges 运行)。

## 遗留阻塞:真实内网/aio 运行时验证

票 #83 验收第一条(「真实内网/aio 环境验证非 root 运行 + 凭据可读」)本地无法闭环,需在真实交付环境
执行一次完整容器 smoke 并留档:

- `deploy-intranet.sh up` 后:`docker compose exec gateway id`(非 0)、IDEER_HOME 卷内新文件属主为
  运行时身份、gateway/workflow-worker 健康检查通过;
- aio 模式:DooD socket 可读(沙箱容器能拉起),`check-intranet.sh` 全绿;
- opt-in cli-auth overlay 挂载后,凭据文件容器内可读(非 root 身份);
- 升级路径:对既有 root 属主数据目录部署一次,确认 chown 迁移与健康启动。

两个已知的可读性边界(bind mount 保留宿主属主/权限,部署脚本不改动用户凭据与手工配置的权限),
留待内网验证时一并确认:

- cli-auth 凭据:宿主 `~/.claude`/`~/.codex` 通常为属主 0700,容器身份(10001)读不到;需把运行时身份
  固化为凭据属主(`IDEER_UID`/`IDEER_GID`,deploy.sh 对全新非 root 部署自动采用)或放宽源目录权限
  (cli-auth overlay 头部已注明)。
- 内网 `runtime/extensions_config.json`(ro 挂载):保持默认 0644 可读;若操作员手工收紧为 0600,
  容器身份将不可读——请保持该文件对运行时身份可读,或把 `IDEER_UID` 固化为该文件属主。

## 评估期证据(2026-10-11,票 #60,留存备查)

- `backend/Dockerfile` 此前三个 stage 均无 `USER` 指令,production gateway 与 workflow-worker 以 root
  运行 uvicorn(dev 阶段保持 root:启动期 `uv sync` 需写挂载的 .venv,不在非 root 范围)。
- 监听端口均非特权:gateway 8001、frontend 3000(上游 node 镜像)、nginx 2026(独立 nginx 容器);
  端口不构成非 root 障碍。nginx/frontend 为上游镜像,不在本次改造范围。
- runtime 镜像内 docker CLI 连接宿主 socket(DooD);`AioSandboxProvider` 本地模式经
  `local_backend.py` 以 subprocess 调 docker CLI 拉起沙箱容器,读 `/var/run/docker.sock`。
- root 容器曾在宿主 bind mount 目录(`IDEER_HOME`)下创建 root 属主的 `data/deerflow.db(-shm/-wal)`;
  既有部署的数据目录因此普遍为 root 属主,升级后由部署脚本的一次性迁移收编(见上)。
- 收益/成本评估当时判定「本轮不改」;默认部署面最大的「root 等价宿主控制」暴露已由 08-H2
  (socket 默认不挂 + dood overlay 显式 opt-in)关闭,本次非 root 落地补齐纵深防御
  (应用层 RCE 后容器内提权受限)并消除凭据挂载对 `/root` 的路径依赖。
