# 帮助维护 SF6ModDoctor

欢迎用中文或英文提 Issue 和 PR。最有帮助的贡献包括复现某个报错、改进其他电脑上的路径识别、补充更新规则和完善界面翻译。

## 不装游戏也能跑的测试

使用 Windows x64 和带 tkinter 的 Python 3.12。在仓库根目录运行以下命令。

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements-build.txt
& $python -m unittest discover -s tests -v
& $python build.py
```

测试用代码生成极小的归档、索引、ZIP、网格和材质。`build.py` 先跑测试，再用 PyInstaller 打包，执行 `smoke.py` 验证 EXE 的本机登记、另存、署名保护和复扫，最后在 `dist` 生成包含源码的 ZIP 及 SHA-256 校验文件。增加源码文件时请同步更新 `build.py` 的打包清单。

| 改动 | 查看 | 需要的回归证据 |
|---|---|---|
| 路径和界面 | `paths.py`、`app.py` | 找不到游戏、手选目录、中文路径、无匹配包 |
| 归档和签名 | `engine.py`、`compatibility.py` | 支持样本、缺少参照、结构漂移、歧义类型 |
| 个人登记和写回 | `finals.py`、`doctor.py` | 同名更新、内容有变、只读副本、备份及失败回退 |
| 网格和材质 | `sf6_morph_validate.py`、`validate_sf6_release.py` | 含保留槽、重名、错误哈希和末级 LOD 越界的合成样本 |

## 为一次游戏更新补充规则

1. 在本机准备同一路径在更新前后的两份官方参照。确认来源、Steam Build 和游戏内相对路径。切勿使用 MOD 本身代替官方参照。
2. 在本机运行下列命令，替换示例路径。工具检查布局和类型表，并验证把新版的相关字段还原后能否得到旧版完整 SHA-256。命令只打印候选记录。
3. 若命令拒绝生成规则，报告具体失败原因。结构或语义发生变化时，请先单独讨论实现与验证方法。不要通过删除检查来接收未知布局。
4. 将通过验证的候选项放入 `data/compatibility.json` 的 `rules`。同一路径目前只保留一组已审核变化。替换既有项时说明覆盖范围的变化，附上更新前后 Build、路径、变更类型和正反测试。`data/sf6.json` 存放基线指纹及类型参照，新增路径需要独立核对。
5. 自定义内部资源路径可在个人登记时重复使用 `--reference`，例如 `--reference "natives/stm/demo/coat.scn.20=natives/stm/demo/base.scn.20"`。只映射到已核实且类型相同的官方供体。`--register-final` 是原项目专用的定版入口，个人包使用 `--add-zip`。

```powershell
& $python make_rule.py "natives/stm/product/charparam/esf/esf002/esf002v01.scn.20" ".\before.scn.20" ".\after.scn.20"
```

## 提交之前

- 新建分支，尽量让一个 PR 解决一个问题。描述修复前后结果，在 PR 中列出实际执行的测试。单独说明是否在游戏内验证过。
- 仅提交代码、合成样本或结构指纹。不要附带游戏资源、他人 MOD、个人配置、原始运行报告或备份。报告可能包含用户名、路径和未公开的文件名。
- 未登记的 ZIP 必须显式选择并且只能另存。第三方的 `modinfo.ini` 要逐字节保留。验证失败时保留原件。禁止自动写入 PAK、加载器 DLL 或 Fluffy 索引。
- 只提交你有权按 [GPL-3.0-only](LICENSE) 提供的改动。新依赖请注明来源和许可证。不要将真实用户文件用于 CI。

## English

Fork the project and open a focused pull request. Use the commands above to run the synthetic suite and build a Windows package. No game files or credentials are needed. Include the before/after behavior, tests run, game build if relevant, and whether you tested in-game.

For a compatibility update, run `make_rule.py` locally on two verified official versions of the same resource. Share only the generated fingerprints and type transitions, plus a synthetic test that rejects an invalid transition. Keep unregistered packages copy-only, preserve third-party metadata and provide a rollback test for writes. Please submit only changes you can distribute under GPL-3.0-only.
