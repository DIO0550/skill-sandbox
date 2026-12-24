"""Launch an isolated, single-use session from macOS, Windows or Linux."""
import argparse
import contextlib
import ipaddress
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

from inputs import snapshot

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MODE = "com.docker.network.bridge.gateway_mode_ipv4"
HARDEN = ["--rm", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
          "--log-driver=none", "--ulimit=core=0:0", "--label=skill-sandbox.isolated=true"]


def docker(*args, data=None):
    result = subprocess.run(["docker", *args], input=data, stdout=subprocess.PIPE, check=True)
    return result.stdout.decode().strip()


def check_engine(gvisor):
    version = json.loads(docker("version", "--format", "{{json .Server}}"))
    if version["Os"] != "linux" or int(version["Version"].split(".")[0]) < 28:
        raise RuntimeError("Docker Engine 28 以降の Linux コンテナが必要です")
    if gvisor and "runsc" not in json.loads(docker("info", "--format", "{{json .Runtimes}}")):
        raise RuntimeError("runsc が未登録のため起動を中止します")


def build(service):
    return docker("build", "--quiet", str(ROOT / ".devcontainer" / service)).splitlines()[-1]


def proxy_env(url=""):
    # Override Docker CLI's implicit proxy variables (including proxy passwords).
    flags = []
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "FTP_PROXY"):
        value = url if name in ("HTTP_PROXY", "HTTPS_PROXY") else ""
        for key in (name, name.lower()):
            flags += ["--env", f"{key}={value}"]
    return flags


def cleanup(*args):
    result = subprocess.run(["docker", *args], stdout=subprocess.DEVNULL)
    if result.returncode:
        print("削除状態を確認してください", *args, file=sys.stderr)


def start(stack, name, flags, image, *cmd):
    stack.callback(cleanup, "rm", "-f", name)
    docker("run", "-d", "--name", name, *HARDEN, *flags, image, *cmd)
    config = json.loads(docker("inspect", name))[0]
    host = config["HostConfig"]
    if (not config["State"]["Running"] or host["Privileged"] or not host["ReadonlyRootfs"]
            or "ALL" not in (host.get("CapDrop") or [])
            or not any(o in ("no-new-privileges", "no-new-privileges=true", "no-new-privileges:true")
                       for o in host.get("SecurityOpt") or [])
            or host.get("CapAdd") or host.get("PortBindings") or host.get("Binds")
            or any(m["Type"] != "tmpfs" for m in config["Mounts"])):
        raise RuntimeError("コンテナの隔離設定を確認できません")
    return config


def network(stack, name, internal):
    options = ["--internal", "--opt", MODE + "=isolated"] if internal else []
    docker("network", "create", "--ipv6=false", *options, name)
    stack.callback(cleanup, "network", "rm", name)
    info = json.loads(docker("network", "inspect", name))[0]
    if info["EnableIPv6"] or info["Internal"] != internal or info["Driver"] != "bridge":
        raise RuntimeError("ネットワーク設定が想定と異なります")
    if internal and info["Options"].get(MODE) != "isolated":
        raise RuntimeError("isolated gateway が無効です")


def start_proxy(stack, name, client, image):
    private, outside, proxy = name + "-internal", name + "-egress", name + "-proxy"
    network(stack, private, True)
    network(stack, outside, False)
    flags = ["--network", outside, "--user=proxy", "--pids-limit=128", "--cpus=1",
             "--memory=256m", "--tmpfs=/tmp:size=32m,nosuid,nodev,noexec,mode=1777",
             "--env", "ISOLATED_CLIENT=" + client, *proxy_env()]
    start(stack, proxy, flags, image)
    docker("network", "connect", private, proxy)
    nets = json.loads(docker("inspect", proxy))[0]["NetworkSettings"]["Networks"]
    address = ipaddress.IPv4Address(nets[private]["IPAddress"])
    gateway = ipaddress.IPv4Address(nets[outside]["Gateway"])
    for _ in range(30):
        if docker("exec", proxy, "sh", "-c", "test -s /tmp/squid.pid && echo ready || true"):
            return private, f"http://{address}:3128", str(gateway)
        time.sleep(1)
    raise RuntimeError("プロキシが起動しませんでした")


def worker_flags(net, url, gvisor):
    flags = ["--network", net, "--user=1000:1000", "--pids-limit=512", "--cpus=2",
             "--memory=4g", "--memory-swap=4g", "--workdir=/workspace", *proxy_env(url),
             "--env=DISABLE_ERROR_REPORTING=1", "--env=ENABLE_CLAUDEAI_MCP_SERVERS=false",
             "--env=CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
             "--env=DO_NOT_TRACK=1", "--env=DISABLE_TELEMETRY=1"]
    for path, size in (("/workspace", 1024), ("/tmp", 512), ("/home/claude", 512)):
        flags += ["--tmpfs", f"{path}:size={size}m,uid=1000,gid=1000,mode=0700,nosuid,nodev,noexec"]
    if gvisor:
        flags.append("--runtime=runsc")
    return flags


def launch(args):
    # Redirected Windows streams may default to a code page without Japanese.
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    check_engine(args.gvisor)
    folders = [name for name in ("project", "skills") if getattr(args, name)]
    files = snapshot(ROOT / "workspace", folders)
    name = "skill-once-" + secrets.token_hex(6)
    print(f"隔離セッション {name} （最長 2 時間）", flush=True)
    image = build("sandbox")
    with contextlib.ExitStack() as stack:
        net, url, gateway = "none", "", ""
        if args.client != "offline":
            net, url, gateway = start_proxy(stack, name, args.client, build("proxy"))
        config = start(stack, name, worker_flags(net, url, args.gvisor), image, "sleep", "7200")
        print(f"Docker runtime: {config['HostConfig']['Runtime']}", flush=True)
        if args.gvisor and config["HostConfig"]["Runtime"] != "runsc":
            raise RuntimeError("runsc の起動を確認できません")
        nets = config["NetworkSettings"]["Networks"]
        if set(nets) != {net} or nets[net].get("Gateway") or nets[net].get("IPv6Gateway"):
            raise RuntimeError("外部経路の可能性があるため中止します")
        print(docker("exec", "-i", name, "node", "-", args.client, gateway, data=(HERE / "verify.cjs").read_bytes()))
        if not args.check and args.client != "offline":
            login = ["claude", "auth", "login"] if args.client == "claude" else ["codex", "login", "--device-auth"]
            subprocess.run(["docker", "exec", "-it", name, *login], check=True)
        docker("exec", "-i", name, "sh", "-eu", "-c", (HERE / "import.sh").read_text(encoding="utf-8"), data=files)
        if args.check:
            return 0
        if args.client != "offline":
            print(f"ログイン済みです。シェルで {args.client} を実行してください。", flush=True)
        return subprocess.call(["docker", "exec", "-it", name, "bash", "--noprofile", "--norc"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=("offline", "claude", "codex"), nargs="?", default="offline")
    parser.add_argument("--gvisor", action="store_true", help="require the runsc runtime")
    parser.add_argument("--check", action="store_true", help="verify without starting a shell")
    for folder in ("project", "skills"):
        parser.add_argument("--" + folder, action="store_true", help="copy workspace/" + folder)
    try:
        return launch(parser.parse_args())
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
