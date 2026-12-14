#!/bin/bash
# Run on Alibaba Cloud Linux 4 with sudo bash install.sh.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022

fail() { printf '%s\n' "$*" >&2; exit 1; }
(( EUID == 0 )) || fail '请使用 sudo bash install.sh 安装。'
[[ -d /run/systemd/system ]] || fail '需要正在运行 systemd 的 Linux 主机。'
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
name=diana-shuriken
app=/opt/$name
conf=/etc/$name
state=/var/lib/$name
units=/etc/systemd/system
cli=/usr/local/bin/$name
modules=(monitor.py notify.py strategy.py)
for f in "${modules[@]}" config.example.json "systemd/$name.service" "systemd/$name.timer"; do
    [[ -s $f ]] || fail "安装包缺少文件 $f"
done
for f in "$app" "$conf" "$conf/config.json" "$state" "$cli" "$units/$name.service" "$units/$name.timer"; do
    [[ ! -L $f ]] || fail "目标是符号链接，请检查 $f"
done
if [[ -e $conf/config.json && ! -f $conf/config.json ]]; then
    fail "$conf/config.json 已存在且不是普通文件。"
fi

if [[ ! -x /usr/bin/python3 ]] || ! command -v runuser >/dev/null ||
   ! command -v useradd >/dev/null || ! rpm -q ca-certificates >/dev/null; then
    dnf -y install python3 ca-certificates shadow-utils util-linux
fi
command -v runuser >/dev/null || fail '未找到 runuser，请检查 util-linux。'
/usr/bin/python3 -I -B -c 'import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)' ||
    fail '需要 /usr/bin/python3 版本 3.9 或更高。'
/usr/bin/python3 -I -B - "${modules[@]}" <<'PY'
import json, pathlib, sys
json.loads(pathlib.Path("config.example.json").read_text(encoding="utf-8"))
for file in sys.argv[1:]:
    compile(pathlib.Path(file).read_bytes(), file, "exec")
PY

if id "$name" >/dev/null 2>&1; then
    [[ $(id -u "$name") != 0 && $(id -gn "$name") == "$name" &&
       $(getent passwd "$name" | cut -d: -f6,7) == "$state:/sbin/nologin" ]] ||
        fail "已有同名用户 $name，请检查是否为此服务专用账号。"
else
    getent group "$name" >/dev/null || groupadd --system "$name"
    useradd --system --no-create-home --home-dir "$state" --gid "$name" --shell /sbin/nologin "$name"
fi
if [[ -f $units/$name.timer ]]; then
    systemctl stop "$name.timer" "$name.service"
fi
install -d -m 0755 -o root -g root "$app"
install -d -m 0750 -o root -g "$name" "$conf"
install -d -m 0700 -o "$name" -g "$name" "$state"
first_install=0
if [[ ! -e $conf/config.json ]]; then
    install -o root -g "$name" -m 0640 config.example.json "$conf/config.json"
    first_install=1
else
    chown root:"$name" "$conf/config.json"
    chmod 0640 "$conf/config.json"
fi
install -m 0644 -o root -g root "${modules[@]}" "$app/"
install -m 0644 -o root -g root "systemd/$name.service" "systemd/$name.timer" "$units/"
mkdir -p /usr/local/bin
install -m 0755 -o root -g root /dev/stdin "$cli" <<'CLI'
#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
if [[ $# != 1 ]] || [[ $1 != --setup && $1 != --status && $1 != --check && $1 != --test-notify ]]; then
    echo '用法  sudo /usr/local/bin/diana-shuriken --setup | --status | --check | --test-notify' >&2
    exit 2
fi
cd /opt/diana-shuriken
cmd=(/usr/bin/python3 -E -s -B -X utf8 /opt/diana-shuriken/monitor.py "$1")
if [[ $1 == --setup ]]; then
    if (( EUID != 0 )); then
        echo '请用 sudo 执行通知设置。' >&2
        exit 1
    fi
    exec "${cmd[@]}"
elif (( EUID == 0 )); then
    exec runuser -u diana-shuriken -- "${cmd[@]}"
elif [[ $(id -un) == diana-shuriken ]]; then
    exec "${cmd[@]}"
else
    echo '请用 sudo 执行此命令。' >&2
    exit 1
fi
CLI
if command -v restorecon >/dev/null; then
    restorecon -R "$app" "$conf" "$state" "$cli" "$units/$name.service" "$units/$name.timer"
fi
if (( first_install )); then
    if [[ -t 0 && -t 1 ]]; then
        "$cli" --setup || echo "微信设置未完成，稍后请执行 sudo $cli --setup 重试。" >&2
    else
        echo "非交互安装默认仅记录日志，请执行 sudo $cli --setup 配置微信通知。"
    fi
fi
systemctl daemon-reload
systemctl enable --now "$name.timer"
systemctl start --no-block "$name.service"
systemctl is-enabled --quiet "$name.timer"
systemctl is-active --quiet "$name.timer"
echo '已启用定时器，并提交首次检查。北京时间每天 01:25、03:25 至 23:25 自动运行。'
echo "微信设置  sudo $cli --setup"
echo "检查首次运行日志  sudo journalctl -u $name.service -n 30 --no-pager"
echo "测试通知  sudo $cli --test-notify"
