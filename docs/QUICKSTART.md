# Quickstart — public maintenance beta

[中文快速开始](#中文快速开始) · [Back to homepage](../README.md)

## 1. Download and run (portable, recommended)

- Use macOS or Linux with Python 3.11 or 3.13. Check `python3 --version` in a terminal. If Python is missing, use your OS package manager or the [official Python website](https://www.python.org/downloads/). Windows/Python 3.11 has targeted demo, Unicode path, redirected JSON and static file check coverage; full Windows support is not established. In PowerShell use `py -3.11 --version` and replace `python3` below with `py -3.11` (or `python` if that invokes Python 3.11).
- Download the [portable beta ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip) from the release, not the GitHub auto-generated source ZIP.
- Extract the archive in a folder you own. Open a terminal in the folder that actually contains `outlory.pyz` (on macOS, type `cd ` in Terminal, drag the extracted folder from Finder, then press Return).
- Optionally compare the archive hash with the trusted value on the [release page](https://github.com/Crisov617/outlory-core/releases/tag/v0.1.0-beta.2). From the extracted folder, run `shasum -a 256 -c SHA256SUMS.txt` to detect accidental bundle changes. On Windows, use `Get-FileHash -Algorithm SHA256` with the downloaded ZIP path to check its release digest. Hashes are not signatures; only execute a bundle you trust.

```sh
python3 outlory.pyz --version
python3 outlory.pyz demo
```

Expect version `0.1.0-beta.2` and JSON containing these fields (an excerpt, not the entire output):

```json
{
  "verified_fixture": "VERIFIED",
  "passive_snapshot": "OBSERVED_PASS",
  "unchanged_file": "FAILED",
  "alerts": ["FAILED", "MISSED_START"]
}
```

Open `outlory-demo/dashboard.html` in your browser, just like any local file. The saved snapshot has one verified receipt and two deliberately generated alerts. A second demo slot may be shown as Waiting; the demo does not keep monitoring after it exits. If you only want a preview, [download the actual synthetic dashboard snapshot](assets/demo-dashboard.html) via GitHub's **Download raw file** button and open it locally. No real user data is included.

## 2. Learn two static checks

From the same folder, immediately after the demo:

```sh
python3 outlory.pyz check-file outlory-demo/report.md
python3 outlory.pyz check-file outlory-demo/does-not-exist.md
```

The first returns `OBSERVED_PASS`; the second intentionally returns `FAILED` and a non-zero exit code. A passing static check is not evidence that a particular run occurred. After the demo's report ages beyond the default 24 hours it may fail as expected. These checks do not alter the files.

## 3. Check a non-sensitive real file

```sh
python3 outlory.pyz check-file "/absolute/path/to/report.md" --max-age-seconds 86400
```

Set the allowed age to suit your workflow (e.g., 86400 seconds for 24 hours). Markdown defaults to at least two headings; JSON defaults to an object with `generated_at` and a nonempty `items` array. For generic files, use `--preset file`; for other rules run `python3 outlory.pyz check-file --help`. Choose a path you are authorized to read. No background service is installed, no report is uploaded and successful result output omits file identity. Handle errors locally; do not paste unreviewed terminal output into public issues.

If the file checks pass, follow the [integration guide](ONBOARDING.md) for a before/after contract and the [deadline guide](SCHEDULES.md) for recurring independent observations. Use the [JSON rules](JSON_ACCEPTANCE.md) for more tailored JSON acceptance. These capabilities require configuration and a running local observer; this is not automatic remote monitoring.

## If you get stuck

| Symptom | What to do |
| :--- | :--- |
| `python3` not found | Install a recommended Python version from a trusted source; restart the terminal. |
| `can't open file ... outlory.pyz` | Confirm you extracted the portable ZIP and are in the directory containing the archive. |
| Demo directory exists | Run `python3 outlory.pyz demo --directory another-demo` with a new unused directory name. |
| `FAILED` or `UNKNOWN` during a real check | Read reason codes and adjust rules only if they do not match your real acceptance criteria. Never interpret UNKNOWN as success. |
| Browser displays old data | The demo dashboard is a saved HTML snapshot. Run a fresh demo in a new directory to see a fresh snapshot. |

Prefer the portable beta for trying the product. Developers can use the [reviewed source ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2-source.zip) and run `python3 -m outlory demo` from its extracted directory. Keep local dashboards and receipts private. No cloud account, off-host alerts or service-level guarantees are included.

[Optional public beta feedback](https://github.com/Crisov617/outlory-core/issues/new?template=beta-feedback.yml) (GitHub username visible) · [Private notes](FEEDBACK_TEMPLATE.md) · [Security](../SECURITY.md) · [Source integrity](SOURCE_INTEGRITY.md)

## 中文快速开始

1. [下载便携 ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip)，解压到自己的文件夹。建议使用 macOS/Linux 和 Python 3.11/3.13。Windows/Python 3.11 已有便携演示、中文路径、重定向 JSON 输出和静态检查的专项测试，尚未全面验证。PowerShell 中执行 `py -3.11 --version`，并将后续命令中的 `python3` 换成 `py -3.11`。终端运行 `python3 --version` 查看版本；没有 Python 时，请从可信来源安装。
2. 在包含 `outlory.pyz` 的目录打开终端。Mac 用户可以在终端输入 `cd `，把解压后的文件夹从 Finder 拖到终端，再按回车。可先执行 `shasum -a 256 -c SHA256SUMS.txt` 对照包内校验和，并与[发布页](https://github.com/Crisov617/outlory-core/releases/tag/v0.1.0-beta.2)中的可信安装包哈希核对。Windows 用户可用 PowerShell 的 `Get-FileHash -Algorithm SHA256` 加上下载的 ZIP 路径，核对发布页的哈希。校验并不等于发布者签名。
3. 执行下方命令。第一条显示版本，第二条运行真实的本地模拟任务：

```sh
python3 outlory.pyz --version
python3 outlory.pyz demo
```

打开新目录中的 `outlory-demo/dashboard.html`。它显示一条正常验收和两条故意触发的告警；这是静态演示快照，程序退出后不会继续观察。想直接预览时可以从[示例看板](assets/demo-dashboard.html)的 GitHub 文件页面下载原始 HTML，再在浏览器中打开。

接着执行下面两条命令，分别检查演示报告和不存在的文件：

```sh
python3 outlory.pyz check-file outlory-demo/report.md
python3 outlory.pyz check-file outlory-demo/does-not-exist.md
```

第一条通常显示 `OBSERVED_PASS`（演示报告默认 24 小时后可能过期），第二条故意返回 `FAILED` 和非零退出码。然后把文件路径替换成自己的非敏感报告，按实际情况设置 `--max-age-seconds`。不修改报告、不执行原任务。`check-file --help` 可以查看规则选项。

如果终端找不到 `outlory.pyz`，请检查当前目录。若演示目录已存在，用 `python3 outlory.pyz demo --directory another-demo` 新建目录。对于实际文件的 `FAILED` 或 `UNKNOWN`，先了解原因，不要为了通过而放松验收标准。

如需持续监控，请按[接入指南](ONBOARDING.md)和[独立截止时间指南](SCHEDULES.md)配置已有调度器与本地观察器。通过检查不代表报告事实正确，也不证明远程交付。请勿把真实报告、私密路径、凭证或含隐私的记录放进公开 Issue。

[自愿提交公开反馈](https://github.com/Crisov617/outlory-core/issues/new?template=beta-feedback.yml)（GitHub 用户名可见）· [本地反馈笔记](FEEDBACK_TEMPLATE.md) · [安全说明](../SECURITY.md) · [返回中文首页](../README.zh-CN.md)
