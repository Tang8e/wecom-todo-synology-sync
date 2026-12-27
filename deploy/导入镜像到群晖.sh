#!/bin/sh
# 在群晖 SSH 中运行（把整个 deploy/ 目录上传到群晖后执行），离线导入运行时镜像。
# 导入后可直接使用 docker-compose.yml（默认 image: python:3.12-slim）。
# ARM 架构群晖：先把 docker-compose.yml 中 image 改为 wecom-todo-runtime:3.12-slim-arm64。
DIR=$(cd "$(dirname "$0")" && pwd)
sudo docker load -i "$DIR/wecom-todo-runtime.tar"
echo "--- 已导入镜像 ---"
sudo docker images | grep -E "python|wecom-todo-runtime"
