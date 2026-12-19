# 发布与版本管理

SIM-Monitor 使用 SemVer 版本号。稳定版本使用 `v主版本.次版本.修订版本`，例如 `v1.0.0`；预发布版本可以使用 `v1.1.0-rc.1`。

## 版本规则

- 修订版本：修复问题，不改变现有功能使用方式，例如 `v1.0.1`。
- 次版本：增加向后兼容的功能，例如 `v1.1.0`。
- 主版本：包含不兼容变更，例如 `v2.0.0`。
- 根目录 `VERSION` 保存当前发布基线。标签的基础版本必须与它一致；`v1.1.0-rc.1` 允许匹配 `VERSION=1.1.0`。

## 发布前检查

在 Windows PowerShell 中执行：

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend/tests

Push-Location frontend
npm ci
npm run build
Pop-Location

docker compose config
docker build --build-arg SIM_APP_VERSION=1.0.0 -t sim-monitor:version-check .
```

确认 `CHANGELOG.md` 已记录本次版本变化，并将 `VERSION` 改为要发布的基础版本。提交后再创建标签。

## 创建正式版本

```powershell
git switch main
git pull --ff-only
git status
git add VERSION CHANGELOG.md README.md docs .github Dockerfile docker-compose.prod.yml .env.example
git commit -m "Prepare release v1.0.0"
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin main
git push origin v1.0.0
```

推送标签后，GitHub Actions 会重新执行测试，构建 `linux/amd64` 镜像，同时发布 Docker Hub、GHCR 和 GitHub Release。正式版本会生成：

```text
1.0.0
1.0
1
latest
```

预发布标签，例如 `v1.1.0-rc.1`，会发布带预发布后缀的镜像和 GitHub 预发布版本，不会更新 `latest`。

## 生产升级

生产环境通过 `.env` 中的版本变量固定镜像：

```env
SIM_IMAGE=lsj9651/sim-monitor
SIM_IMAGE_TAG=1.0.0
```

升级到新版本：

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps
curl http://127.0.0.1:8000/health
```

也可以临时切换版本：

```bash
SIM_IMAGE_TAG=1.0.1 docker compose -f docker-compose.prod.yml pull
SIM_IMAGE_TAG=1.0.1 docker compose -f docker-compose.prod.yml up -d
```

回滚时把 `SIM_IMAGE_TAG` 改回上一个已验证版本，再执行相同的 `pull` 和 `up -d` 命令。数据库位于挂载的 `data/` 目录，升级和回滚前应保留备份。

## 发布后检查

- GitHub Release 状态为已发布，预发布版本状态符合预期。
- Docker Hub 和 GHCR 都存在对应版本标签。
- `/health` 返回目标版本号。
- 页面、账户查询、定时任务和通知设置正常。
- 生产日志没有启动错误，容器健康检查为 healthy。

## GitHub Actions Secrets

仓库需要配置以下 Secrets：

- `DOCKERHUB_USERNAME`：Docker Hub 用户名。
- `DOCKERHUB_TOKEN`：Docker Hub Access Token。

GHCR 使用 GitHub Actions 自动提供的 `GITHUB_TOKEN`，不需要额外保存凭据。
