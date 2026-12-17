# 阶段一：构建 Vue3 代码
FROM node:20-alpine AS builder
WORKDIR /app

# 固定 pnpm 主版本，避免构建时自动升级导致依赖差异。
RUN npm install -g pnpm@9

# 利用 Docker 缓存层，先复制 package.json 和 pnpm-lock.yaml
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

# 复制源码并打包
COPY . .
RUN pnpm run build

# 阶段二：使用 Nginx 部署静态文件
FROM nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY default.conf /etc/nginx/conf.d/default.conf

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
