# SF6ModDoctor

街霸 6 更新后，哪些 MOD 需要重新打包？SF6ModDoctor 读取本机游戏归档，检查 Fluffy Mod Manager 用的 ZIP，并为能核实的 RSZ 类型签名变化生成修复包。

**[下载 Windows x64 版](https://github.com/nzy0510/SF6ModDoctor/releases/latest) · [English quick start](#english-quick-start) · [反馈问题](https://github.com/nzy0510/SF6ModDoctor/issues/new/choose) · [一起维护](CONTRIBUTING.md)**

支持 Windows、Steam 版 Street Fighter 6 和单个 MOD 的 ZIP。图形界面为中文。使用发布包无需安装 Python，检查和修复均在本机完成。

## 第一次用

1. 从 Releases 下载文件名含 `windows-x64` 的 ZIP。解压到可写的独立文件夹，放在游戏和 Mods 目录之外。运行 `SF6ModDoctor.exe`。
2. 查看顶部的三个目录。**游戏目录**包含 `StreetFighter6.exe`。**Fluffy 目录**可选管理器根目录或 `Games/SF6`。**扫描目录**只检查当前这一层的 ZIP。首次试用可以选一个只放了待测副本的文件夹。
3. 检查自己下载的 MOD 时，勾选 **同时检查未登记的 ZIP**，点 **仅检测**。看到“可修复”后再点 **检测并修复**。修复前请关闭游戏和 Fluffy。
4. 点 **打开本次目录** 查看 `检测报告.txt`。另存的文件在 `修复包` 中。先保留旧包，再在 Fluffy 停用原 MOD、放入新包、刷新并重新启用。进入游戏复核选人、外观和动作。

### 选哪种方式

| 情况 | 操作 | 写入范围 |
|---|---|---|
| 游戏已更新，手头只有旧 ZIP | 勾选“同时检查未登记的 ZIP” | 未登记包只会另存。需要和已验证的新旧签名变化完全相符 |
| 现在的 MOD 可以正常使用 | 点“登记自己的 ZIP”，选择已经在游戏中确认可用的包 | 本地记录资源指纹和当前原版结构，保留原包及作者信息 |
| 已有个人基线，或命中内置的 40 个包 | 沿用原文件名，点“仅检测”或“检测并修复” | 只在确认是 Fluffy 的 Mods 目录、游戏与管理器已退出、索引和安装状态正常时，才可能备份并替换 |
| 想保证全部只生成副本 | 扫描单独的副本目录，或运行 `--mode copy` | 原包留在原位 |

**勾选未登记包会扩大扫描范围。** 同一目录里已经登记的包仍按登记规则处理。登记自己的 ZIP 时请保留已验证可用的原件。同名个人登记会更新。更换程序版本时请保留程序旁的 `定版登记.json`。修改文件名会影响识别。

### 结果和回退

- **无需修改** 表示所查字段没有发现可修复差异。工具不会启动游戏。
- **已另存** 表示原件未变。游戏、管理器、归档索引或进程状态不明确时，也可能只生成副本。
- **已替换** 表示工具已核对并备份原件。要回退，请停用该 MOD 并关闭 Fluffy，将本次 `原包备份` 中对应的 ZIP 放回 Mods，刷新后再启用。
- **需复核 / 检查失败** 时先看对应条目的说明。遇到布局变化、路径失配、材质表不一致或访问被拒，保留旧包并联系作者。**范围外** 表示跳过，例如没有支持的结构化资源。
- 未找到项目时，请检查目录层级、扩展名和未登记包选项。报告和备份默认写入程序旁的 `运行记录`，每次单独建目录。

游戏更新后，如果 Fluffy 索引不一致，请先保存预设并停用 MOD，执行 **Re-read game archives**，关闭管理器后重试。使用额外槽加载器时，按加载器的更新说明处理生成的补丁，再重读归档。程序不会修改官方 PAK、DLL、Fluffy 索引或勾选状态。

## 能修什么

v1.2.0 的初始参照来自 Steam Build `26450656`。支持 `.scn.20`、`.pfb.17` 和 `.user.2` 中已知布局的 RSZ v16 类型签名。只有能从当前官方资源确认的四字节字段才会被替换。未登记包还需要匹配[已验证的变化记录](data/compatibility.json)，首版覆盖 5 条官方资源路径。个人登记会单独保留原版参照供后续核对。

写出后复核 ZIP 的成员和内容、MESH 布局、各 LOD 材质索引及 MDF 名称表。个人和未登记包保留原 `modinfo.ini`。项目定版包沿用项目的版本标记和作者检查。仅材质、脚本、骨骼、布料、贴图或加载器故障需要另外排查。多选安装包、加密 ZIP、RAR、7z 和解压后超过 2 GiB 的包不在自动修复范围内。

## 从源码运行

安装带 Tk 的 64 位 Python 3.12，在项目根目录打开 PowerShell。

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
& $python app.py
```

命令行示例使用当前目录下的测试副本和自动识别的游戏路径。可用 `--game`、`--manager`、`--mods` 和 `--reports` 指定目录。

```powershell
& $python app.py --mode check --mods ".\samples" --include-others
& $python app.py --mode copy --mods ".\samples" --include-others
& $python app.py --add-zip ".\samples\WorkingOutfit.zip"
```

`--add-zip` 用于当前已验证正常的 ZIP。`--mode repair` 允许在上表条件满足时替换已登记包。扫描退出码 `0` 表示检查完成且无失败或待复核项，仍可能存在“可修复”项。`1` 表示出现失败或待复核项。`2` 表示参数、环境异常或没有完成任何受支持包的检查。自动化还应核对 `校验记录.json` 中的 `packages`、`counts` 和 `matched`。

## English quick start

Download the **windows-x64** ZIP from [Releases](https://github.com/nzy0510/SF6ModDoctor/releases/latest), extract it outside your game and Mods folders, then launch `SF6ModDoctor.exe`. The interface is in Chinese.

1. Confirm that the first path points to the game installation, the second to the Fluffy root or `Games/SF6`, and the third to the folder containing your ZIPs.
2. To check your own mods, tick **同时检查未登记的 ZIP** and click **仅检测** (check only). Use **登记自己的 ZIP** to register a mod you have already tested on the current game build.
3. Close the game and Fluffy. Click **检测并修复** to repair eligible files, then **打开本次目录** to view the results. Unregistered ZIPs are always copy-only and require a verified transition. To keep every original untouched, scan a separate folder or use `--mode copy`.
4. **修复包** contains new copies. **原包备份** contains originals for in-place replacements. Disable the affected mod before restoring a backup, then refresh and reinstall it in Fluffy.

This tool handles specific RSZ type changes. It cannot confirm in-game behavior. [Contributions](CONTRIBUTING.md) are welcome in English or Chinese. Share a minimal reproduction without game files, personal paths or private mods.

## 项目与许可

由 nzy333 发起的社区工具，与 Capcom 和 Fluffy Mod Manager 官方无隶属关系。项目代码采用 [GNU GPL v3.0 only](LICENSE)。第三方组件保留各自的许可和署名。仓库不分发游戏资产或 MOD 成品。
