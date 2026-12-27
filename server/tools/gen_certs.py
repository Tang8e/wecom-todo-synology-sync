# -*- coding: utf-8 -*-
"""一键生成双向 TLS（mTLS）证书并登记客户端指纹白名单。

依赖：本机或群晖上的 openssl 命令（Python 仅用标准库）。
生成的全部文件都保存在映射目录 server/certs/ 内，并自动分发客户端证书到
pc-client/certs/ 与 android-client/certs/（含 Android assets）。

用法：
    python server/tools/gen_certs.py --nas-ip 192.168.1.100 --dns your-nas.example.com --password 你的证书口令 --force
    # 需要重新签发时加 --force（会覆盖已有证书并重置白名单）
    # Windows 下若自动定位失败，可显式指定：
    #   python server/tools/gen_certs.py --openssl "C:\\Program Files\\Git\\usr\\bin\\openssl.exe" ...
"""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # 项目根目录
SERVER = ROOT / "server"
CERTS = SERVER / "certs"
CONFIG = SERVER / "config" / "clients.json"
PC_CERTS = ROOT / "pc-client" / "certs"
PHONE_CERTS = ROOT / "android-client" / "certs"
PHONE_ASSETS = ROOT / "android-client" / "android" / "app" / "src" / "main" / "assets"

OPENSSL = "openssl"                                  # 由 find_openssl() 在 main() 中赋值


def find_openssl(explicit: str = "") -> str:
    """定位 openssl：--openssl > OPENSSL_EXE > PATH > git 安装目录 > Windows 常见路径。"""
    for c in (explicit, os.environ.get("OPENSSL_EXE", "").strip()):
        if not c:
            continue
        p = Path(c)
        if p.is_file():
            return str(p)
        found = shutil.which(c)
        if found:
            return found
        raise SystemExit("指定的 openssl 不存在: %s" % c)

    found = shutil.which("openssl")
    if found:
        return found

    # Windows：借 git --exec-path 反推 PortableGit / Git for Windows 的 usr/bin
    git = shutil.which("git")
    if git:
        try:
            exec_path = subprocess.run([git, "--exec-path"], capture_output=True,
                                       text=True, timeout=5).stdout.strip()
            if exec_path:
                base = Path(exec_path)
                for rel in ("../../usr/bin/openssl.exe", "../../../usr/bin/openssl.exe",
                            "../usr/bin/openssl.exe", "../../mingw64/bin/openssl.exe"):
                    p = (base / rel).resolve()
                    if p.is_file():
                        return str(p)
        except Exception:
            pass

    roots = [Path(os.environ[v]) for v in ("ProgramFiles", "ProgramFiles(x86)",
                                           "LOCALAPPDATA", "USERPROFILE")
             if os.environ.get(v)]
    patterns = (
        "Git/usr/bin/openssl.exe",
        "Git/bin/openssl.exe",
        "Programs/Git/usr/bin/openssl.exe",
        ".workbuddy/binaries/PortableGit/usr/bin/openssl.exe",
        ".workbuddy/binaries/PortableGit/*/usr/bin/openssl.exe",
        "Programs/WorkBuddy/versions/*/resources/vendor/PortableGit/usr/bin/openssl.exe",
        "Programs/WorkBuddy/versions/*/resources/vendor/PortableGit/*/usr/bin/openssl.exe",
    )
    for root in roots:
        for pat in patterns:
            for p in sorted(root.glob(pat)):
                if p.is_file():
                    return str(p)

    raise SystemExit(
        "未找到 openssl。请安装 Git for Windows，或用 --openssl 指定 openssl.exe 的完整路径；"
        "也可在 Git Bash / 群晖 SSH 中运行本脚本。"
    )


def run(cmd: list, quiet: bool = False) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("命令失败: %s\n%s" % (" ".join(cmd), (r.stderr or r.stdout).strip()))
    return (r.stdout or "").strip()


def gen_key(out: Path) -> None:
    if out.exists():
        return
    run([OPENSSL, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(out)])


def fingerprint_der(cert_pem: Path) -> str:
    der = subprocess.run([OPENSSL, "x509", "-in", str(cert_pem), "-outform", "DER"],
                         capture_output=True, check=True).stdout
    return subprocess.run([OPENSSL, "dgst", "-sha256", "-r"], input=der,
                          capture_output=True, check=True).stdout.decode().split()[0]


def sign_cert(cname: str, key: Path, csr: Path, crt: Path, ext_file: Path, days: int = 3650) -> None:
    run([OPENSSL, "req", "-new", "-key", str(key), "-out", str(csr), "-subj", "/CN=" + cname])
    run([OPENSSL, "x509", "-req", "-in", str(csr), "-CA", str(CERTS / "ca.crt"),
         "-CAkey", str(CERTS / "ca.key"), "-CAcreateserial", "-out", str(crt),
         "-days", str(days), "-sha256", "-extfile", str(ext_file)])
    run([OPENSSL, "verify", "-CAfile", str(CERTS / "ca.crt"), str(crt)])


def export_p12(name: str, password: str) -> None:
    p12 = CERTS / (name + ".p12")
    # 使用兼容性最好的 pbeWithSHA1And3-KeyTripleDES-CBC + sha1 MAC：
    # PBES2/AES-256-CBC 在部分 Android 机型 / 旧版 Java keystore 上导入会失败，
    # 且 OpenSSL 3 的 -legacy provider 在 Windows 上常常不可用。
    run([OPENSSL, "pkcs12", "-export", "-inkey", str(CERTS / (name + ".key")),
         "-in", str(CERTS / (name + ".crt")), "-certfile", str(CERTS / "ca.crt"),
         "-name", name, "-out", str(p12), "-passout", "pass:" + password,
         "-keypbe", "PBE-SHA1-3DES", "-certpbe", "PBE-SHA1-3DES", "-macalg", "sha1"])


def main():
    global OPENSSL
    ap = argparse.ArgumentParser(description="生成群晖协同版 mTLS 证书")
    ap.add_argument("--nas-ip", default="192.168.1.100", help="群晖 NAS 的局域网 IP（写入服务端证书 SAN）")
    ap.add_argument("--dns", default="", help="群晖的连接域名，多个用逗号分隔（写入 SAN）")
    ap.add_argument("--password", default="YOUR_CERT_PASSWORD", help="客户端 p12 证书口令（同时需写入两端配置）")
    ap.add_argument("--days", type=int, default=3650, help="证书有效期天数")
    ap.add_argument("--openssl", default="", help="openssl.exe 的完整路径（Windows 自动定位失败时使用）")
    ap.add_argument("--force", action="store_true", help="强制重新生成全部证书")
    args = ap.parse_args()
    OPENSSL = find_openssl(args.openssl)
    print("使用 openssl: %s" % OPENSSL)

    CERTS.mkdir(parents=True, exist_ok=True)
    if args.force:
        for f in CERTS.glob("*"):
            if f.is_file() and f.name != ".gitkeep":
                f.unlink()

    # 1) 根 CA
    ca_key, ca_crt = CERTS / "ca.key", CERTS / "ca.crt"
    if not ca_crt.exists() or not ca_key.exists():
        gen_key(ca_key)
        ext = CERTS / "ca.ext"
        ext.write_text("basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n"
                       "subjectKeyIdentifier=hash\n", encoding="utf-8")
        ca_csr = CERTS / "ca.csr"
        run([OPENSSL, "req", "-new", "-key", str(ca_key), "-out", str(ca_csr),
             "-subj", "/CN=WeComTodo-Local-CA"])
        run([OPENSSL, "x509", "-req", "-in", str(ca_csr), "-signkey", str(ca_key),
             "-out", str(ca_crt), "-days", str(args.days), "-sha256", "-extfile", str(ext)])
        print("已生成根 CA: ca.crt / ca.key（ca.key 务必保管好，不要外发）")
    else:
        print("已存在根 CA，跳过生成")

    sans = ["DNS:localhost", "IP:127.0.0.1"]
    ip = args.nas_ip.strip()
    if ip:
        sans.append("IP:" + ip)
    for d in [x.strip() for x in args.dns.split(",") if x.strip()]:
        sans.append("DNS:" + d)
    san_line = "subjectAltName=" + ",".join(sans)

    # 2) 服务端证书
    ext_srv = CERTS / "server.ext"
    ext_srv.write_text(
        "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n" + san_line + "\n", encoding="utf-8")
    srv_key, srv_csr, srv_crt = CERTS / "server.key", CERTS / "server.csr", CERTS / "server.crt"
    if not srv_crt.exists() or args.force:
        gen_key(srv_key)
        sign_cert("wecom-todo-server", srv_key, srv_csr, srv_crt, ext_srv, args.days)
        print("已生成服务端证书: server.crt（SAN: %s）" % san_line)

    # 3) 客户端证书：电脑端、手机端、管理员
    ext_cli = CERTS / "client.ext"
    ext_cli.write_text(
        "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=clientAuth\n", encoding="utf-8")
    clients = {
        "pc-client": "pc-client",
        "phone-client": "phone-client",
        "admin": "wecom-todo-admin",
    }
    for name, cname in clients.items():
        key, csr, crt = CERTS / (name + ".key"), CERTS / (name + ".csr"), CERTS / (name + ".crt")
        if not crt.exists() or args.force:
            gen_key(key)
            sign_cert(cname, key, csr, crt, ext_cli, args.days)
        export_p12(name, args.password)
        print("已生成客户端证书: %s.crt / %s.p12" % (name, name))

    # 4) 登记客户端证书指纹到白名单
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    if not isinstance(cfg, dict):
        cfg = {}
    cfg["enforce_allowlist"] = True
    cfg["allowed_fingerprints"] = {
        fingerprint_der(CERTS / (name + ".crt")): label
        for name, label in clients.items()
    }
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已登记 %d 个客户端证书指纹到 server/config/clients.json" % len(cfg["allowed_fingerprints"]))

    # 5) 分发证书到客户端目录
    for d in (PC_CERTS, PHONE_CERTS, PHONE_ASSETS):
        d.mkdir(parents=True, exist_ok=True)
    for fname in ("ca.crt", "pc-client.crt", "pc-client.key", "pc-client.p12"):
        shutil.copy2(CERTS / fname, PC_CERTS / fname)
    for fname in ("ca.crt", "phone-client.crt", "phone-client.key", "phone-client.p12"):
        shutil.copy2(CERTS / fname, PHONE_CERTS / fname)
    # Android 打包用：CA 与手机端 p12 放入 assets（不含任何私钥 .key）
    shutil.copy2(CERTS / "ca.crt", PHONE_ASSETS / "ca.crt")
    shutil.copy2(CERTS / "phone-client.p12", PHONE_ASSETS / "phone-client.p12")
    print("已分发证书到 pc-client/certs/、android-client/certs/ 与手机端 assets/")
    print("证书口令：%s（请同步修改两端配置文件中的证书口令）" % args.password)
    print("提示：服务端证书 SAN 需覆盖你实际使用的群晖 IP/域名；更换 IP 后请加 --nas-ip 重新生成。")


if __name__ == "__main__":
    main()
