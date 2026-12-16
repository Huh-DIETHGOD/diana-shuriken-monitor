# Diana 当选市长提醒

**只有官方换届结果确认新一届市长是 Diana 时，才向方糖 Server酱发起一次推送。** 上届也是 Diana 时，按新届次再发一次。是否带有神话节特权不影响当选通知。消息会标明神话节状态，尽量附带 Extremely Real Shuriken（`FAKE_SHURIKEN`）的即时行情。

Diana 当部长、候选人领先、Jerry 轮换、换成其他市长、价格变动、节后接回、每日状态和网络故障都不会发微信。首次安装、升级到本版、配置 SendKey 及手动预览均不主动发测试消息。首次成功识别市长只记录当前届次。

## 在 Alibaba Cloud Linux 4 LTS 64 位上安装

使用交互式 SSH 或阿里云终端，账号需要 root 或 sudo 权限。ECS 需运行 systemd、保持时间同步并能出站访问 HTTPS，个人电脑可关机。程序使用系统 Python 3.9 以上的标准库。无需游戏账号、Hypixel Key、大模型服务、Docker 或额外入站端口。

1. 在 [Server酱 Turbo](https://sct.ftqq.com/) 设置微信服务号渠道，按[官方说明](https://sct.ftqq.com/docs/getting-started/sendkey/)获取 SendKey。不要把它写进代码、命令行或仓库。已分享过的密钥建议先重置。
2. 在 ECS 终端执行以下命令。下载和校验成功后，检查安装脚本并在交互终端运行。系统组件缺失时安装程序使用 dnf 补齐。

```bash
(
  set -e
  work=$(mktemp -d)
  cd "$work"
  base=https://github.com/Huh-DIETHGOD/diana-shuriken-monitor/releases/download/v1.1.0
  for f in diana-ecs.tar.gz diana-ecs.tar.gz.sha256; do
    curl -fL --retry 2 -o "$f" "$base/$f"
  done
  sha256sum -c diana-ecs.tar.gz.sha256
  tar -xzf diana-ecs.tar.gz
  cat diana-ecs/install.sh
  sudo bash diana-ecs/install.sh </dev/tty
)
```

3. 首次安装出现提示时粘贴 SendKey，输入时不回显。程序只校验格式并保存，不测试送达。回车留空或非交互安装时，默认仅写日志。可用 `sudo /usr/local/bin/diana-shuriken --setup` 配置或更换密钥。
4. GitHub 下载不便时，可上传两个发布附件到 ECS 同一目录，在该目录从 `sha256sum` 开始执行。重复安装保留用户配置、行情及已记录的届次。

## 检查是否在运行

```bash
sudo systemctl list-timers --all diana-shuriken.timer
sudo /usr/local/bin/diana-shuriken --status
sudo /usr/local/bin/diana-shuriken --check
sudo journalctl -u diana-shuriken.service -n 30 --no-pager
```

- `--status` 查看最近行情、通知通道、最近本地分析和换届推送状态。通道应是 `serverchan`。`log` 表示只记日志。通道名称只代表已配置，无法证明手机可收到微信。
- `--check` 只读预览，不发送微信也不写入届次。正式检查由定时器运行。单次服务结束后显示 inactive 属于正常情况，定时器应为 active。
- 常规换届相隔 **124 小时（5 天 4 小时）**。每两小时在北京时间奇数点的第 25 分钟记录行情。按[换届日历](https://hypixelskyblock.minecraft.wiki/w/Mayor_Election)增加核对时间，正常情况下在换届后第 2、5、10、20、25 分钟核对，已确认时提前结束。其他日期的额外定时唤醒只做本地时间判断。
- 只在换届后 30 分钟内、有上一届或更早的基线、官方已更新届次且市长姓名为 Diana 时允许推送。首次识别、错过时段、选举数据过期或时钟异常均不补发。行情不可用时仍会发送已确认的 Diana 当选结果。
- 每届发起至多一次推送。先持久化届次再请求方糖，避免进程重启或网络超时导致重复。若请求失败或进程在发送前意外退出，可能错过本届通知。可查日志及方糖控制台。请勿删除状态文件。

## 本地交易分析

以下结果仅记录在 ECS，可用上述命令查阅。交易条件本身不会触发微信。程序不登录游戏，也不自动下单。

| 时机 | 触发条件 |
|---|---|
| 选前 | 选举有至少一万票，Diana 带神话节特权并领先后一名至少 10%，即买价不高于参考价。部长必须实际带有该特权。若选情反转或正式落选，建议撤掉基于该预期的订单。 |
| 节中 | 以卖一低 0.1 估计挂卖价。扣税后与参考接回价的差额达到最低要求，且计划批量的即卖均价不低于买一的 98%，提示小批量挂卖。 |
| 风险与尾段 | 相对首个参考挂卖价上下变动至少 12% 时分别检查一次。结束前 24 小时复核。若有明确连开迹象则暂缓尾段提示。 |
| 节后 | 结束后 6–72 小时检查接回。前 12 小时要求双倍最低价差。48 小时后仍不满足时提示暂缓，之后符合条件仍可收到一次接回信号。连续开启的常规任期按一轮库存处理。 |
| Jerry | 仅在当届 Perkpocalypse 轮到 Diana 且即卖也满足价差时提示。缺失可靠排班则跳过。 |

每届每类本地信号做持久化去重。程序常规按两小时采样，短暂行情可能错过。以上阈值是可调整的交易假设，不能保证价格回落或挂单成交。本地分析列出买一、卖一、盘口深度、预计税后每千枚差额及中止条件。行情以 Coins 计，1M 为 100 万。每千枚净差使用“实际或假设卖价扣税后减接回价，再乘 1,000”计算，不含滑点。

用 `sudoedit /etc/diana-shuriken/config.json` 编辑非密钥参数。保留现有 `notify` 对象。每次启动读取最新配置，无需重启定时器。

| 字段 | 默认值 | 含义 |
|---|---:|---|
| position_units | 0 | 本轮起始持仓枚数。0 表示未知，不根据资产估值猜数量。 |
| rotation_pct | 25 | 每轮最多建议轮换的百分比。 |
| batch_size | 250 | 盘口试算及首批建议上限。 |
| tax_pct | 1.25 | 常规卖出税百分比，识别到 QUAD TAXES 特权时按四倍估算。实际税费以游戏内为准。 |
| min_gap | 8000 | 每枚最低税后价差。 |
| fallback_rebuy | 70000 | 选前历史样本不足时的假设接回价，需随行情调整。 |
| sales | {} | 本人已成交的任期记录。没有记录时，接回分析明确使用假设价。 |

例如在第 530 届分批卖出共 500 枚，税前实际平均成交价为 89,000，可以只把 `sales` 的值改成下面的对象。示例数值仅用于演示。键是官方 `mayor.election.year`，总数量及加权均价需要自己更新。若为连开，分别记录每届实际成交。

```json
{"530": {"quantity": 500, "price": 89000}}
```

## 数据与隐私

- [Hypixel 选举](https://api.hypixel.net/v2/resources/skyblock/election)与 [Bazaar 盘口](https://api.hypixel.net/v2/skyblock/bazaar)是主数据。任期与时钟不符时跳过判断。盘口过期或为空时仅跳过交易分析。选举时间按[游戏历法](https://hypixelskyblock.minecraft.wiki/w/Mayor_Election)计算。
- [skyblock.bz](https://api.skyblock.bz/api/all) 用于交叉核价。[Coflnet](https://sky.coflnet.com/api/bazaar/FAKE_SHURIKEN/history/week) 补充近七天两小时报价和前任信息。参考接回价取当届开始前 168 至 93 小时的即买中位数，少于 6 个样本时使用配置值。短时轮换参考[社区 Wiki](https://hypixelskyblock.minecraft.wiki/w/Candidate_Jerry/Perkpocalypse)。选举及 API 规则若改变，需相应更新代码。
- 程序安装在 `/opt/diana-shuriken/`，使用无登录权限的独立用户运行。密钥保存在 `/etc/diana-shuriken/config.json`，文件权限 0640。状态和本地信号保存在 `/var/lib/diana-shuriken/` 下的 `state.json` 和 `alerts.jsonl`。只将通知内容和必要的 SendKey 发往对应的 Server酱接口。微信消息内容可能包含你在配置中录入的持仓和交易信息。
- [Server酱返回成功](https://sct.ftqq.com/docs/integrations/python/)表示受理，手机送达取决于通道设置。遇到 HTTP 429 请查看[限流说明](https://sct.ftqq.com/docs/getting-started/faq/)。
- 若没有消息，先看 `--status` 和 journal。检查 ECS 是否有公网出站能力、CA 证书和时钟是否正常，以及微信接收渠道和推送额度。不要关闭 HTTPS 校验。

## 暂停、恢复、测试和卸载

```bash
sudo systemctl disable --now diana-shuriken.timer
sudo systemctl enable --now diana-shuriken.timer
```

在源码目录运行 `python3 -B -m unittest discover -v` 可执行离线测试。运行 `sudo bash uninstall.sh` 可停用定时器并移除程序、服务单元和管理命令。为便于恢复，卸载会保留专用用户、配置和历史。若服务器转交他人，请先在 Server酱后台重置密钥，并妥善清理这些私有数据。
