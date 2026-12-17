# 数据目录

Docker Compose 默认使用以下目录：

- `xingxun/`：应用配置、字典、插件、截图和临时文件。
- `mongodb-xingxun/`：MongoDB 数据文件。
- `rabbitmq-xingxun/`：RabbitMQ 数据文件。
- `icp/`：ICP 查询数据和日志。

这些目录由服务运行时创建和写入。不要在服务运行时复制 MongoDB 或 RabbitMQ 目录，也不要让多个实例同时使用同一个目录。
