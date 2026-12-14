#!/bin/bash
# Remove this monitor only. Keep the private configuration, user and history.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if (( EUID != 0 )); then
    echo '请使用 sudo bash uninstall.sh 卸载。' >&2
    exit 1
fi
name=diana-shuriken
units=/etc/systemd/system
app=/opt/$name
if [[ -f $units/$name.timer ]]; then
    systemctl disable --now "$name.timer"
fi
if [[ -f $units/$name.service ]]; then
    systemctl stop "$name.service"
fi
rm -f -- "$units/$name.timer" "$units/$name.service" "/usr/local/bin/$name"
if [[ -d $app && ! -L $app ]]; then
    rm -f -- "$app/monitor.py" "$app/notify.py" "$app/strategy.py"
    rmdir --ignore-fail-on-non-empty "$app"
fi
systemctl daemon-reload
echo "监控已卸载。已保留专用账号、/etc/$name/ 配置及 /var/lib/$name/ 历史。"
