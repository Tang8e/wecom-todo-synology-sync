# -*- coding: utf-8 -*-
"""把官方 python:3.12-slim 打包成可离线导入群晖的 docker save 镜像包。

本机无需安装 Docker：通过镜像加速源读取 OCI 清单与层数据，按 docker save 格式
（manifest.json + repositories + <config>.json + <layer>/layer.tar）组装 tar。
产出：deploy/wecom-todo-runtime.tar
  - python:3.12-slim                    (linux/amd64，与 docker-compose.yml 完全一致)
  - wecom-todo-runtime:3.12-slim-arm64  (linux/arm64，供 ARM 群晖使用)
镜像仅含 Python 运行时，不含任何项目代码、配置、证书或聊天记录。
"""
import gzip
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "wecom-todo-runtime.tar"
REG = "https://docker.m.daocloud.io"
AUTH = "https://m.daocloud.io/auth/token?service=docker.m.daocloud.io&scope=repository:library/python:pull"
TAG = "3.12-slim"


def token() -> str:
    return json.load(urllib.request.urlopen(AUTH, timeout=30))["token"]


class _StopRedirect(urllib.request.HTTPRedirectHandler):
    """拦截 307，改由第二步向 CDN 签名地址发起无 Authorization 请求。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_StopRedirect)


def fetch(tk: str, path: str, accept: str = "") -> bytes:
    headers = {"Authorization": "Bearer " + tk}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(REG + path, headers=headers)
    try:
        with _OPENER.open(req, timeout=180) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if not loc or e.code not in (301, 302, 307, 308):
            raise
        cdn = urllib.request.Request(loc, headers={"User-Agent": "curl/8.0", "Accept": "*/*"})
        with urllib.request.urlopen(cdn, timeout=180) as r:
            return r.read()


def add_bytes(tf: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    tf.addfile(info, io.BytesIO(data))


def main() -> None:
    tk = token()
    idx = json.loads(fetch(tk, f"/v2/library/python/manifests/{TAG}",
                           "application/vnd.oci.image.index.v1+json").decode())
    targets = [
        ("amd64", "python:" + TAG),
        ("arm64", "wecom-todo-runtime:" + TAG + "-arm64"),
    ]
    manifest, repositories = [], {}
    tmp = Path(__file__).resolve().parent / ".image-parts"
    tmp.mkdir(exist_ok=True)

    with tarfile.open(OUT, "w") as tf:
        for arch, repo_tag in targets:
            digest = next(x["digest"] for x in idx["manifests"]
                          if x.get("platform", {}).get("architecture") == arch)
            m = json.loads(fetch(tk, f"/v2/library/python/manifests/{digest}",
                                 "application/vnd.oci.image.manifest.v1+json").decode())
            cfg_hex = m["config"]["digest"].split(":")[1]
            cfg = fetch(tk, f"/v2/library/python/blobs/{m['config']['digest']}")
            cfg_name = cfg_hex + ".json"
            add_bytes(tf, cfg_name, cfg)
            print(f"[{arch}] config {cfg_name} ({len(cfg)} bytes)")

            layers = []
            for layer in m["layers"]:
                hexid = layer["digest"].split(":")[1]
                gz = fetch(tk, f"/v2/library/python/blobs/{layer['digest']}")
                raw = gzip.decompress(gz)
                assert "sha256:" + hashlib.sha256(raw).hexdigest() in json.loads(cfg)["rootfs"]["diff_ids"], hexid
                name = hexid + "/layer.tar"
                add_bytes(tf, name, raw)
                layers.append(name)
                print(f"[{arch}] layer {hexid[:12]}  gzip={len(gz)//1024}KB  tar={len(raw)//1024}KB")

            repo, tag = repo_tag.split(":")
            manifest.append({"Config": cfg_name, "RepoTags": [repo_tag], "Layers": layers})
            repositories.setdefault(repo, {})[tag] = layers[-1].split("/")[0]

        add_bytes(tf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
        add_bytes(tf, "repositories", json.dumps(repositories, indent=2).encode("utf-8"))

    tmp.rmdir()
    print("\n已打包:", OUT, "大小: %.1f MB" % (OUT.stat().st_size / 1024 / 1024))
    print("导入群晖: sudo docker load -i " + str(OUT.name))


if __name__ == "__main__":
    main()
