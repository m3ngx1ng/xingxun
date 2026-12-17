# ICP 备案查询服务

该目录是醒巡引擎的内部 ICP 备案查询服务，由 `docker-compose` 使用本地源码构建。服务直接查询工信部备案平台，并将结果返回给醒巡引擎 Worker；查询任务和资产数据由主后端保存到 MongoDB。

## 支持类型

| 类型 | 说明 |
|---|---|
| `web` | 网站备案 |
| `app` | APP 备案 |
| `mapp` | 小程序备案 |
| `kapp` | 快应用备案 |

## 内部接口

```text
GET /query/{type}?search={关键词}
POST /query/{type}
```

POST 请求示例：

```json
{
  "search": "深圳市腾讯计算机系统有限公司",
  "pageNum": 1,
  "pageSize": 26
}
```

未指定 `pageNum` 和 `pageSize` 时自动查询全部分页。工信部接口单页最大支持 26 条。

## 部署

根目录执行：

```bash
docker-compose build icp_query
docker-compose up -d icp_query
```

Compose 默认不向宿主机发布 `16181` 端口，仅允许项目内部容器通过以下地址访问：

```text
http://icp_query:16181
```

日志和验证码失败图片目录挂载到：

```text
./data/icp
```

## 配置

配置文件为 `config.yml`，支持请求超时、验证码识别、代理池、本地 IPv6 池、并发详情查询和日志配置。具体字段参见 [自定义配置.md](自定义配置.md)。
