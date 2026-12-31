# Outlory（公开测试版）

<img src="docs/assets/outlory-mark.svg" alt="Outlory 标识" width="72">

**不只看任务运行，更验收真实结果。**

有时 AI 或脚本显示成功，报告却不存在或没有更新。Outlory 结合本地
输出验收和独立截止时间观察。不需要账户、模型 API 或第三方运行依赖。
这是 v0.1.0-beta.1 首个公开测试版本。建议先在非敏感任务上试用。

## 一条命令体验

从仓库下载源码 ZIP 并解压，在源码目录中打开终端（需要 Python）：

```sh
python3 -m outlory demo
```

打开新建目录中的 `outlory-demo/dashboard.html`。演示会真实运行一个
本地合成任务，同时展示正常输出、静态检查、文件未更新和任务未执行
四种情况。不覆盖已有目录；再次体验用 `--directory another-demo`。

## 检查自己的报告

```sh
python3 -m outlory check-file "/absolute/output-directory/report.md"
```

默认按扩展名选择 JSON、Markdown 或普通文件规则，时效 24 小时。
可以用 `--max-age-seconds` 调整规则，结果默认不显示文件名、路径、正文、
哈希或精确修改时间。不会创建契约或数据库，也不会执行原任务。

如需持续监控，在自己的可写目录配置真实契约和独立观察器。
详见 [接入指南](docs/ONBOARDING.md) 和 [安全说明](SECURITY.md)。
静态 OBSERVED_PASS 不证明任务执行、报告准确或实际交付。
电脑离线时本地观察器无法发出告警，目前不包含云端服务和付费功能。

## 便携版本

```sh
python3 scripts/build_zipapp.py
python3 dist/outlory.pyz demo --directory portable-demo
```

源码校验：

```sh
python3 scripts/verify_source.py .
```

我们建议测试用户在 Linux 或 macOS 上使用 Python 3.11 或 3.13。
请在 GitHub Actions 中查看对应提交的测试结果。Windows 尚未验证。
校验和可以帮助你发现文件变化，不能证明发布者身份。

## 异常结果怎么处理

如果程序在读取文件时无法确认原始状态，且验收依赖前后变化，结果可能是
`UNKNOWN`。系统时钟回拨后，看板仍会保留已记录的逾期状态。遇到时钟错误，
请先校准系统时间，再重试提交结果。新建的数据库和导出的看板在 Linux 和
macOS 上默认只允许所有者读写。旧文件保留原权限。

JSON 自定义契约还可以检查任务声明的完成状态、记录总数和源数据时间。
这些检查不证明数据真实或消息已送达。参见 [JSON 验收规则](docs/JSON_ACCEPTANCE.md)。

Copyright 2026 Jingtian Wang。采用 [Apache-2.0](LICENSE) 开源许可。
