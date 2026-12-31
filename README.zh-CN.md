<p align="center"><img src="docs/assets/outlory-mark.svg" alt="Outlory" width="72"></p>

<h1 align="center">Outlory — 确认 AI 任务真的完成</h1>
<p align="center"><a href="https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip"><strong>下载便携测试版</strong></a> · <a href="docs/QUICKSTART.md#中文快速开始">详细操作</a> · <a href="README.md">English</a></p>

AI Agent 说日报生成成功，但文件还是昨天的。一个计划任务根本没启动，却没有任何提醒。Outlory 检查本地输出文件和独立的任务截止时间，不只看程序有没有报错。它适合经常运行 AI 助手、脚本和定时自动化的开发者。

**免费开源（Apache-2.0），本地优先。** 下载后只需 Python，不需要安装依赖、注册账户或调用付费 API。本版本为实验性质的公开 Beta，请先使用非敏感数据。

## 体验真实演示

1. [下载便携 ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip)并解压。
2. 在包含 `outlory.pyz` 的目录打开终端。建议 macOS/Linux 使用 Python 3.11 或 3.13。Windows 用户可在 PowerShell 中使用 Python 3.11，将下文命令里的 `python3` 替换为 `py -3.11`。
3. 执行：

```sh
python3 outlory.pyz demo
```

打开 `outlory-demo/dashboard.html` 即可查看本地看板，无需启动服务器。演示会使用自己生成的模拟报告，故意触发两条告警，不会修改你的真实工作流。再次运行可使用 `--directory another-demo` 避免覆盖旧目录。

| 演示场景 | 实际结果 |
| :--- | :--- |
| 本地命令生成新报告，验收成功 | VERIFIED |
| 静态检查已有报告 | OBSERVED_PASS |
| 命令正常退出，文件内容没更新 | FAILED |
| 注册任务错过截止时间，未开始执行 | MISSED_START |

[查看本次真实演示导出的看板](docs/assets/demo-dashboard.html)。在 GitHub 文件页面点击 **Download raw file**，下载后用浏览器打开。页面为模拟数据的静态快照，不是客户案例。

## 检查你自己的输出

先检查演示报告：

```sh
python3 outlory.pyz check-file outlory-demo/report.md
```

然后替换成你的非敏感文件：

```sh
python3 outlory.pyz check-file "/你的路径/report.md" --max-age-seconds 86400
```

默认检查时效为 24 小时，并按文件类型检查相关规则。检查过程只读，不执行原任务、不创建数据库或契约。正常结果不显示正文、文件名、路径、哈希或精确修改时间。

## 接入真实自动化

- [详细上手指南](docs/QUICKSTART.md#中文快速开始)：下载、验证文件、排查常见问题。
- [工作流接入](docs/ONBOARDING.md)：对可信命令进行前后验收并保留本地记录。
- [定时监控](docs/SCHEDULES.md)：在独立进程中观察任务截止时间。
- [JSON 验收](docs/JSON_ACCEPTANCE.md)：检查完成声明、记录数量和时间是否符合规则。

Outlory 不是调度器、云端监控或事实核查工具。通过静态检查不等于任务确实执行、报告内容真实或消息成功送达。主机离线时本地观察器无法告警。看板没有身份验证，请仅在本机回环地址使用，并保护本地记录。

## 需要源码？

下载[已审核的 Beta 源码 ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2-source.zip)并解压，从源码目录运行：

```sh
python3 -m outlory demo
```

可从[发布页](https://github.com/Crisov617/outlory-core/releases/tag/v0.1.0-beta.2)核对 SHA-256；校验和只能检测字节变化，不能证明发布者身份。Windows/Python 3.11 已有便携演示、中文路径、重定向 JSON 输出及静态文件检查的专项测试。尚未全面验证 Windows 的进程管理、文件权限和定时监控。

## 欢迎反馈

如果你亲自用过它，请告诉我们它是否发现了现有工具没发现的问题，以及什么功能会让你愿意继续使用。[提交使用反馈](https://github.com/Crisov617/outlory-core/issues/new?template=beta-feedback.yml)（自愿，仅提交时需要 GitHub 账户）· [本地反馈笔记](docs/FEEDBACK_TEMPLATE.md) · [GitHub Issues](https://github.com/Crisov617/outlory-core/issues/new/choose)。GitHub Issue 和用户名是公开的，并非匿名；请不要粘贴实际报告、敏感路径、凭证或含隐私信息的截图；安全问题请[私密提交](SECURITY.md)。我们没有自动上传反馈或收集使用数据，也还没有上线托管或付费服务。

Copyright 2026 Jingtian Wang · [Apache-2.0](LICENSE)
