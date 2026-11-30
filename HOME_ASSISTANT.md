# TP-Link Smart Home (TPAP)

这个自定义集成的域名是 `tplink_tpap`。它基于树莓派当前的
[Home Assistant Core 2026.11.2 TP-Link Smart Home](https://github.com/home-assistant/core/tree/2026.11.2/homeassistant/components/tplink)，
保留原集成的配置流程、设备平台、服务和默认轮询逻辑。TPAP 支持来自
[python-kasa PR #1592](https://github.com/python-kasa/python-kasa/pull/1592)，
以来自上游的代码提供。依赖位于自定义集成的命名空间内，可与官方 `tplink` 并存。

<!-- tpap-release-source -->
依赖基于 python-kasa `0.13.0` 和 TPAP PR #1592 的提交 `8aa83923ee875a3b7e71c50e614af4f4b1ef7ba8`。
<!-- /tpap-release-source -->

## 从 Marketplace 安装

1. 在 Pi 的 Home Assistant 中打开 **设置 → Marketplace → 从链接添加**。
2. 输入 `https://github.com/lingchen4/python-kasa`。如果 Marketplace 询问类型，
   选择 **Integration**，再安装 **TP-Link Smart Home (TPAP)**。
3. 按提示重启 Pi 上的 Home Assistant，然后在 **设备与服务 → 添加集成**
   搜索 **TP-Link Smart Home (TPAP)**。

## 手动安装到树莓派

1. 从 `ha-tplink-tpap` 分支打包集成，再把 ZIP 传到 Pi 的 SSH 用户主目录。已有安装 ZIP 时，可以直接运行第二条命令。

   ```bash
   git archive --format=zip --output=ha-tplink-tpap.zip HEAD custom_components/tplink_tpap
   scp ha-tplink-tpap.zip dukchen@pi:~/
   ```

2. 在 Pi 的 SSH 会话中执行。确认 `docker exec homeassistant hass --version`
   显示 `2026.11.2`。以下命令只添加新的目录，发现同名目录时停止。

   ```bash
   kasa_unpack=$(mktemp -d) &&
   python3 -m zipfile -e "$HOME/ha-tplink-tpap.zip" "$kasa_unpack" &&
   sudo test ! -e /home/pi/ha-config/custom_components/tplink_tpap &&
   sudo install -d /home/pi/ha-config/custom_components &&
   sudo cp -R "$kasa_unpack/custom_components/tplink_tpap" /home/pi/ha-config/custom_components/ &&
   docker restart homeassistant
   ```

3. 在 Pi 的 Home Assistant 中打开 **设置 → 设备与服务 → 添加集成**，
   搜索 **TP-Link Smart Home (TPAP)**。建议先手动输入一台 TPAP 设备的 IP 测试。
   这个域名会创建自己的实体和设备记录。若同一设备已经在其他 TP-Link
   集成中配置，避免同时添加，以免出现重复实体和轮询。

## 更新并发布

需要 Python 3、Git、uv，以及对该 GitHub fork 有写入权限的账号。脚本会使用 `GH_TOKEN` 或 Git 凭据管理器登录 GitHub。在 `tpap-custom` 分支中的仓库根目录运行：

```bash
# 拉取上游稳定版和 TPAP PR，测试并打包，然后发布到 GitHub Releases。
python3 devtools/release_tpap.py --publish

# 预检更新和 ZIP，方便检查生成的内容。
python3 devtools/release_tpap.py
```

脚本会输出独立的工作目录。遇到合并冲突时，在该目录解决冲突并完成合并提交，再运行 `python3 devtools/release_tpap.py --resume <工作目录> --publish`。发布前会校验 ZIP 的版本、内容、TPAP 导入以及 GitHub 返回的 SHA-256。

## 验证和许可证

包内提供英文配置界面翻译。已检查 Python 语法、依赖命名空间隔离、
TPAP 连接参数的序列化及 transport 选择。尚未在 Pi 的 HA 进程或真实
设备上运行。上游 TPAP 实现可能以可逆编码保存认证数据，请把 HA
配置备份视为包含凭据。

Home Assistant 源文件采用 Apache-2.0，python-kasa 源文件采用
GPL-3.0-or-later。上游许可证随包提供。对上游源文件的修改主要是
隔离库导入、使用新集成域名、调整服务目标和生成英文翻译文件。
