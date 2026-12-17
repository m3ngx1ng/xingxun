FROM python:3.8-slim-bullseye AS app-builder

WORKDIR /build

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# 编译工具和开发头文件只存在于构建阶段，不进入最终镜像。
RUN echo "deb https://mirrors.tuna.tsinghua.edu.cn/debian bookworm main contrib non-free non-free-firmware" > /etc/apt/sources.list && \
    echo "deb https://mirrors.tuna.tsinghua.edu.cn/debian-security bookworm-security main contrib non-free non-free-firmware" >> /etc/apt/sources.list && \
    apt-get update -o Acquire::Retries=10 && \
    apt-get install -y --no-install-recommends -o Acquire::Retries=10 \
        ca-certificates wget unzip bzip2 gcc g++ make automake autoconf libtool \
        libffi-dev libssl-dev python3-dev libxml2-dev libxslt1-dev zlib1g-dev && \
    rm -rf /var/lib/apt/lists/*

# 安全工具不在镜像内下载编译：由平台「工具库」在启动后按需安装，镜像只保留运行库。

# 预编译 Python wheel，最终镜像无需 gcc 和各类 -dev 依赖。
COPY backend/requirements.txt /build/requirements.txt
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_FALLBACK_INDEX_URL=https://pypi.org/simple
RUN pip wheel --wheel-dir /wheels \
        -r /build/requirements.txt \
        -i "${PIP_INDEX_URL}" || \
    pip wheel --wheel-dir /wheels \
        -r /build/requirements.txt \
        -i "${PIP_FALLBACK_INDEX_URL}"

COPY backend/xingxun-npoc /build/xingxun-npoc
RUN pip wheel --no-deps --wheel-dir /wheels /build/xingxun-npoc


FROM node:20-alpine AS node-deps

WORKDIR /build/xingxun-tools

# 仅保留 Puppeteer 运行依赖，不将 npm 缓存复制到最终镜像。
COPY backend/app/tools/package.json backend/app/tools/package-lock.json ./
RUN npm config set registry https://registry.npmmirror.com/ && \
    npm ci --omit=dev && \
    npm cache clean --force


FROM python:3.8-slim-bullseye

WORKDIR /code/backend

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    LANG=en_US.UTF-8 \
    DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/code/backend/xingxun-npoc:/code/backend \
    NODE_PATH=/usr/local/lib/node_modules \
    PATH=/usr/local/bin:$PATH

# 最终镜像只安装扫描和 Python 扩展所需的运行库。
RUN echo "deb https://mirrors.tuna.tsinghua.edu.cn/debian bookworm main contrib non-free non-free-firmware" > /etc/apt/sources.list && \
    echo "deb https://mirrors.tuna.tsinghua.edu.cn/debian-security bookworm-security main contrib non-free non-free-firmware" >> /etc/apt/sources.list && \
    apt-get update -o Acquire::Retries=10 -o Acquire::Check-Valid-Until=false && \ 
    apt-get install -y --no-install-recommends -o Acquire::Retries=10 --fix-missing \
        ca-certificates fontconfig chromium nodejs \
        fonts-wqy-zenhei fonts-wqy-microhei \
        libffi7 libssl1.1 libstdc++6 libxml2 libxslt1.1 zlib1g && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

COPY --from=node-deps /build/xingxun-tools/node_modules /usr/local/lib/node_modules

COPY backend/requirements.txt ./
COPY --from=app-builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels \
        -r requirements.txt && \
    pip install --no-cache-dir --no-index --find-links=/wheels xing && \
    rm -rf /wheels

COPY backend/ ./
COPY mcp_plugin/ /code/mcp_plugin/
COPY docker-compose.yml /code/
COPY updater/ /code/updater/

RUN cp wait-for-it.sh /usr/bin/wait-for-it.sh && \
    chmod +x /usr/bin/wait-for-it.sh wait-for-it.sh init_data.sh start_web_prod.sh start_worker_prod.sh start_agent_prod.sh && \
    test "$(dpkg --print-architecture)" = "amd64" && \
    chmod +x app/tools/massdns app/tools/wih/wih && \
    chromium --version >/dev/null && \
    node -e "require('puppeteer-core')"

EXPOSE 5000

CMD ["/bin/bash"]
