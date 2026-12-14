# Diana 神话节飞镖提醒

在阿里云 ECS 上跟踪 Hypixel SkyBlock 的 **Extremely Real Shuriken**（`FAKE_SHURIKEN`）。每两小时检查一次，只有关键交易条件发生变化时才通过方糖 Server酱提醒。安装成功后，个人电脑关机不影响运行。程序不登录游戏、不自动下单，不需要 Minecraft 账号、Hypixel API Key 或大模型服务。

## 在 Alibaba Cloud Linux 4 LTS 64 位上安装

准备一台启用 systemd 的 ECS，使用可执行 sudo 的账号登录。服务器需要能解析域名、访问外部 HTTPS 网站并保持时间同步。无需新增入站端口。程序使用系统 Python 3.9 及以上的标准库，不需要 pip 或 Docker。

1. 在 [Server酱 Turbo](https://sct.ftqq.com/) 设置好微信服务号接收渠道，按[官方说明](https://sct.ftqq.com/docs/getting-started/sendkey/)获取以 `SCT` 开头的 SendKey。以 `sctp` 开头的是 Server酱³ App 密钥。
2. 在 **ECS 终端** 下载并安装。先阅读下载的 `install.sh`，确保信任来源。安装程序会在缺少系统组件时调用 dnf。

```bash
curl -fL --retry 3 -o diana-ecs.tar.gz https://github.com/Huh-DIETHGOD/diana-shuriken-monitor/releases/download/v1.0.0/diana-ecs.tar.gz
tar -xzf diana-ecs.tar.gz
cd diana-ecs
sudo bash install.sh
```

3. 首次交互安装会提示输入 SendKey，输入过程中不显示字符。回车提交后会发一条测试消息。接口受理后才保存设置，仍需确认微信收到。**请勿把 SendKey 写到代码、命令行、工单或 GitHub。**
4. 按回车留空、非交互安装或测试未成功时，首次安装将只记日志。稍后可以在 ECS 中运行 `sudo /usr/local/bin/diana-shuriken --setup` 设置或更换密钥。重复安装保留已有配置。
5. 已有压缩包时，可直接把它上传到 ECS，从解压命令开始。解压 GitHub 自带的 Source code 时，请进入实际解压出的项目目录执行安装脚本。

## 检查是否在运行

```bash
sudo systemctl list-timers --all diana-shuriken.timer
sudo /usr/local/bin/diana-shuriken --status
sudo /usr/local/bin/diana-shuriken --check
sudo journalctl -u diana-shuriken.service -n 30 --no-pager
```

- `--status` 查看最近成功检查时间、行情、通知渠道和最近信号。确认渠道为 `serverchan`，`log` 只保存在服务器。
- `--check` 只读预览，既不发送微信消息，也不消耗信号。没有新信号时仅显示行情和状态。
- `sudo /usr/local/bin/diana-shuriken --test-notify` 单独测试推送。测试会消耗一次额度。
- `sudo systemctl start diana-shuriken.service` 立即正式检查一次，有新信号时会发出提醒。
- 定时器在北京时间每天 01:25、03:25、05:25 至 23:25 运行，安装时也会立即检查一次。主机离线后，systemd 在下次开机时补一次错过的检查。单次服务结束后显示 inactive 属于正常情况，定时器应为 active。若定时器输出显示 UTC，北京时间为 UTC 加 8 小时。

## 交易规则与可调项

| 时机 | 触发条件 |
|---|---|
| 选前 | 选举有至少一万票，Diana 带神话节特权并领先后一名至少 10%，即买价不高于参考价。部长必须实际带有该特权。若选情反转或正式落选，提醒撤掉基于该预期的订单。 |
| 节中 | 以卖一低 0.1 估计挂卖价。扣税后与参考接回价的差额达到最低要求，且计划批量的即卖均价不低于买一的 98%，提示小批量挂卖。 |
| 风险与尾段 | 相对首个参考挂卖价上下变动至少 12% 时分别检查一次。结束前 24 小时复核。若有明确连开迹象则暂缓尾段提醒。 |
| 节后 | 结束后 6–72 小时检查接回。前 12 小时要求双倍最低价差。48 小时后仍不满足时提示暂缓，之后符合条件仍可收到一次接回信号。连续开启的常规任期按一轮库存处理。 |
| Jerry | 仅在当届 Perkpocalypse 轮到 Diana 且即卖也满足价差时提示。缺失可靠排班则跳过。 |

每届每类信号做持久化去重。程序按两小时采样，短暂行情可能错过。以上阈值是可调整的交易假设，不能保证价格回落或挂单成交。提醒列出买一、卖一、盘口深度、预计税后每千枚差额及中止条件。行情以 Coins 计，1M 为 100 万。每千枚净差使用“实际或假设卖价扣税后减接回价，再乘 1,000”计算，不含滑点。

用 `sudoedit /etc/diana-shuriken/config.json` 编辑非密钥参数。保留现有 `notify` 对象。每次启动读取最新配置，无需重启定时器。

| 字段 | 默认值 | 含义 |
|---|---:|---|
| position_units | 0 | 本轮起始持仓枚数。0 表示未知，不根据资产估值猜数量。 |
| rotation_pct | 25 | 每轮最多建议轮换的百分比。 |
| batch_size | 250 | 盘口试算及首批建议上限。 |
| tax_pct | 1.25 | 常规卖出税百分比，识别到 QUAD TAXES 特权时按四倍估算。实际税费以游戏内为准。 |
| min_gap | 8000 | 每枚最低税后价差。 |
| fallback_rebuy | 70000 | 选前历史样本不足时的假设接回价，需随行情调整。 |
| sales | {} | 本人已成交的任期记录。没有记录时，接回提醒明确使用假设价。 |

例如在第 530 届分批卖出共 500 枚，税前实际平均成交价为 89,000，可以只把 `sales` 的值改成下面的对象。示例数值仅用于演示。键是官方 `mayor.election.year`，总数量及加权均价需要自己更新。若为连开，分别记录每届实际成交。

```json
{"530": {"quantity": 500, "price": 89000}}
```

## 数据与隐私

- [Hypixel 选举](https://api.hypixel.net/v2/resources/skyblock/election)与 [Bazaar 盘口](https://api.hypixel.net/v2/skyblock/bazaar)是主数据。任期与时钟不符、盘口过期或为空时停止该次判断。选举时间按[游戏历法](https://hypixelskyblock.minecraft.wiki/w/Mayor_Election)计算。
- [skyblock.bz](https://api.skyblock.bz/api/all) 用于交叉核价。[Coflnet](https://sky.coflnet.com/api/bazaar/FAKE_SHURIKEN/history/week) 补充近七天两小时报价和前任信息。参考接回价取当届开始前 168 至 93 小时的即买中位数，少于 6 个样本时使用配置值。短时轮换参考[社区 Wiki](https://hypixelskyblock.minecraft.wiki/w/Candidate_Jerry/Perkpocalypse)。选举及 API 规则若改变，需相应更新代码。
- 程序安装在 `/opt/diana-shuriken/`，使用无登录权限的独立用户运行。密钥保存在 `/etc/diana-shuriken/config.json`，文件权限 0640。状态和已发信号保存在 `/var/lib/diana-shuriken/` 下的 `state.json` 和 `alerts.jsonl`。只将通知内容和必要的 SendKey 发往对应的 Server酱接口。微信消息内容可能包含你在配置中录入的持仓和交易信息。
- [Server酱返回成功](https://sct.ftqq.com/docs/integrations/python/)表示受理，手机送达取决于通道设置。发送失败不会记为已发，下一轮按最新行情重新判断。定时推送遇 HTTP 429 后自动暂停发送 24 小时，期间避免手动测试，详见[限流说明](https://sct.ftqq.com/docs/getting-started/faq/)。
- 若没有消息，先看 `--status` 和 journal。检查 ECS 是否有公网出站能力、CA 证书和时钟是否正常，以及微信接收渠道和推送额度。不要关闭 HTTPS 校验。

## 暂停、恢复、测试和卸载

```bash
sudo systemctl disable --now diana-shuriken.timer
sudo systemctl enable --now diana-shuriken.timer
```

在源码目录运行 `python3 -B -m unittest discover -v` 可执行离线测试。运行 `sudo bash uninstall.sh` 可停用定时器并移除程序、服务单元和管理命令。为便于恢复，卸载会保留专用用户、配置和历史。若服务器转交他人，请先在 Server酱后台重置密钥，并妥善清理这些私有数据。
