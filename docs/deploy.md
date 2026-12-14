# 部署与回滚

生产环境：一台 Ubuntu 云服务器，代码在 `/opt/apps/ai-interview`，用仓库根目录的 `docker-compose.yml` 运行。
对外入口是共享 Caddy 网关（容器 `hiremate-caddy`，配置在 HireMate 仓库的 `Caddyfile`，服务器上的其他站点也走它）。
**部署 AI-Interview 时不要重启或重建这个网关。**

## 拓扑

```
浏览器 ──HTTPS──> hiremate-caddy（shared_gateway 网络）
   interview 域名:  /api/* /uploads/* /client/* /backoffice/* → ai-interview-app:8001
                    其他路径                                  → ai-interview-frontend:80
   admin 域名:      同上 API 路径                              → ai-interview-app:8001
                    其他路径                                  → ai-interview-admin:80

ai-interview-app / celery-worker / celery-beat ──ai-private──> postgres, redis
```

Postgres 数据在 `./volumes/postgres`，Redis 在 `./volumes/redis`，上传文件在 `./ai-interview-backend/uploads`。
API、用户端、后台只在 `127.0.0.1` 上开了本地端口（18001 / 13000 / 13001），供服务器上排障用。

## 首次部署

```bash
git clone https://github.com/YiyuZh/ai-interview.git /opt/apps/ai-interview
cd /opt/apps/ai-interview
cp .env.example .env && chmod 600 .env    # 填好所有 <占位符>
docker network inspect shared_gateway >/dev/null || docker network create shared_gateway
docker compose build
docker compose up -d                      # migrate 服务会先跑 alembic upgrade head
docker compose exec -T app python scripts/create_first_admin.py
```

## 发布新版本

每次发布用提交号做镜像 tag，旧镜像保留下来用于回滚。

```bash
cd /opt/apps/ai-interview
PREV=$(docker inspect ai-interview-app --format '{{.Config.Image}}' | cut -d: -f2)   # 记下当前 tag

# 1. 备份数据库
mkdir -p ../ai-interview-release-backups
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > ../ai-interview-release-backups/pg-$(date +%Y%m%d-%H%M%S).dump

# 2. 更新代码并构建
git fetch origin && git checkout --detach origin/main
export IMAGE_TAG=$(git rev-parse --short HEAD)
docker compose build app frontend admin

# 3. 先跑迁移，再替换应用容器
docker compose up -d migrate
docker compose up -d app celery-worker celery-beat frontend admin

# 4. 检查
docker compose ps
curl -fsS http://127.0.0.1:18001/api/v1/config/health
```

`docker compose` 只会重建配置变化了的服务；Postgres、Redis 和网关都不会被动到。

## 回滚

```bash
cd /opt/apps/ai-interview
IMAGE_TAG=$PREV docker compose up -d app celery-worker celery-beat frontend admin
```

如果新版本带了数据库迁移，先确认迁移是否可逆（`alembic downgrade -1`），不可逆时用第 1 步的备份恢复：

```bash
docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' \
  < ../ai-interview-release-backups/<备份文件>.dump
```

## 从 2026-10-19 的发布方式切换过来

那次发布用了 `/opt/apps/ai-interview-releases/mobile-3200645/` 里的构建目录，并在
`/opt/apps/ai-interview/docker-compose.override.yml` 里把镜像固定成 `mobile-3200645`。
第一次按本文发布前：

1. 把 `docker-compose.override.yml` 改名备份（例如 `docker-compose.override.yml.mobile-3200645`），否则它会覆盖 `IMAGE_TAG`。
2. 回滚到旧版本时用 `IMAGE_TAG=mobile-3200645`，镜像仍在本机。
3. 旧的 `ai-interview-portal` 容器已不在 compose 里，也没有网关路由指向它，确认无用后执行
   `docker compose up -d --remove-orphans` 或 `docker rm -f ai-interview-portal` 清掉。

## 环境变量

见 [`.env.example`](../.env.example)。`ENV=production` 时后端会在启动时校验：CORS 和前端地址不能是占位符或 localhost，
`SECRET_KEY` 至少 32 位，Postgres / Redis 密码和 `DEEPSEEK_API_KEY` 必须已设置，否则直接拒绝启动。
