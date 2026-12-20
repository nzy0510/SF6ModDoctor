# SPDX-License-Identifier: GPL-3.0-only
"""Windows entry point. The GUI and CLI use the same scanner."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from engine import file_hash
from paths import manager_folder, save_settings
from doctor import MANAGER, GAME, run, GOOD, REVIEW, FAIL, NEED, FIXED, COPY, SKIP
from finals import RELEASE_DIR, register

HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
HOME = HERE / "运行记录"
INK = "#172437"
BG = "#f4f6fa"
MUTED = "#53647b"
BLUE = "#1558ca"
FONT = "Microsoft YaHei UI"


class Window:
    def __init__(self, root, game=GAME, manager=MANAGER, mods=None, reports=HOME):
        self.root = root
        self.output = None
        self.busy = False
        self.events = queue.Queue()
        self.game = tk.StringVar(value=str(game))
        self.manager = tk.StringVar(value=str(manager))
        self.path = tk.StringVar(value=str(mods or manager / "Mods"))
        self.more = tk.BooleanVar(value=False)
        self.reports = reports
        self.controls = []
        root.title("街霸 6  ·  MOD 检测与修复")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        dpi = root.winfo_fpixels("1i") / 96
        root.geometry(
            f"{min(round(920 * dpi), root.winfo_screenwidth() - 40)}x{min(round(720 * dpi), root.winfo_screenheight() - 90)}"
        )
        root.minsize(780, 570)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            font=(FONT, 10),
            background="white",
            fieldbackground="white",
            rowheight=round(32 * dpi),
            borderwidth=0,
            foreground=INK,
        )
        style.configure(
            "Treeview.Heading",
            font=(FONT, 10, "bold"),
            background="#e6ebf2",
            foreground=INK,
            borderwidth=0,
            padding=7,
        )
        style.map("Treeview", background=[("selected", "#dbeaff")], foreground=[("selected", INK)])
        style.configure("Horizontal.TProgressbar", troughcolor="#e1e7f0", background=BLUE, borderwidth=0)
        top = tk.Frame(root, bg=INK)
        top.pack(fill="x")
        tk.Label(top, text="SF6", font=("Segoe UI", 16, "bold"), bg=INK, fg="#ffd56a").pack(
            side="left", padx=(24, 14), pady=15
        )
        tk.Label(top, text="MOD 检测与修复", font=(FONT, 14, "bold"), bg=INK, fg="white").pack(
            side="left"
        )
        tk.Label(top, text="v1.2.0   ·   GPL-3.0", font=(FONT, 10), bg=INK, fg="#cad6e9").pack(
            side="right", padx=24
        )
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=23, pady=16)
        for title, var, action in [
            ("游戏目录", self.game, self.choose_game),
            ("Fluffy 目录", self.manager, self.choose_manager),
            ("扫描目录", self.path, self.browse),
        ]:
            row = tk.Frame(body, bg=BG)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(row, text=title, font=(FONT, 10), bg=BG, fg=INK, width=10, anchor="w").pack(
                side="left"
            )
            btn = self.button(row, "选择", action)
            btn.pack(side="right", padx=(6, 0))
            self.controls.append(btn)
            if var == self.path:
                btn = self.button(row, "恢复 Mods", self.home)
                btn.pack(side="right", padx=(6, 0))
                self.controls.append(btn)
            tk.Entry(
                row,
                textvariable=var,
                font=("Segoe UI", 10),
                state="readonly",
                readonlybackground="white",
                bd=0,
                fg=INK,
                highlightbackground="#d6dfeb",
                highlightthickness=1,
            ).pack(side="left", fill="x", expand=True, ipady=6)
        more = tk.Checkbutton(
            body,
            text="同时检查未登记的 ZIP（只会另存副本）",
            variable=self.more,
            bg=BG,
            activebackground=BG,
            fg=INK,
            font=(FONT, 10),
        )
        more.pack(anchor="w")
        self.controls.append(more)
        self.hint = tk.Label(body, text="", font=(FONT, 10), bg=BG, fg=MUTED, anchor="w", justify="left")
        self.hint.pack(fill="x", pady=(2, 8))
        self.describe()
        actions = tk.Frame(body, bg=BG)
        actions.pack(fill="x")
        self.repair = self.button(actions, "检测并修复", lambda: self.start("repair"), True)
        self.repair.pack(side="left")
        self.test = self.button(actions, "仅检测", lambda: self.start("check"))
        self.test.pack(side="left", padx=8)
        self.add = self.button(actions, "登记自己的 ZIP", self.add_zip)
        self.add.pack(side="left")
        self.controls.extend([self.add, self.repair, self.test])
        self.folder = self.button(actions, "打开本次目录", lambda: os.startfile(str(self.output)))
        self.folder.pack(side="right")
        self.openlog = self.button(
            actions, "查看报告", lambda: os.startfile(str(self.output / "检测报告.txt"))
        )
        self.openlog.pack(side="right", padx=8)
        self.folder.config(state="disabled")
        self.openlog.config(state="disabled")
        self.status = tk.Label(body, text="准备就绪", font=(FONT, 11, "bold"), bg=BG, fg=INK, anchor="w")
        self.status.pack(fill="x", pady=(18, 7))
        self.bar = ttk.Progressbar(body, length=140, maximum=1)
        self.bar.pack(fill="x", ipady=1)
        self.note = tk.Label(
            body,
            text="首次使用可勾选上方选项后点“仅检测”。已在游戏中验证正常的 ZIP 可登记为本机基线。",
            font=(FONT, 10),
            bg=BG,
            fg=MUTED,
            justify="left",
            anchor="w",
            wraplength=round(810 * dpi),
        )
        self.note.pack(fill="x", pady=(7, 12))
        table = tk.Frame(body, bg="white")
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            table, columns=("state", "name", "info"), show="headings", selectmode="browse"
        )
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for col, label, width in [("state", "结果", 91), ("name", "安装包", 369), ("info", "说明", 300)]:
            self.tree.heading(col, text=label, anchor="w")
            self.tree.column(col, width=round(width * dpi), minwidth=70, stretch=col != "state")
        for tag, color in [
            (FIXED, "#007552"),
            (COPY, BLUE),
            (NEED, BLUE),
            (REVIEW, "#ad5c06"),
            (FAIL, "#ba2433"),
        ]:
            self.tree.tag_configure(tag, foreground=color)
        self.detail = tk.Label(
            body,
            text="只处理能从原版核实的签名变化。不会改写游戏 PAK、DLL 或勾选状态。",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=round(800 * dpi),
        )
        self.detail.pack(fill="x", pady=(9, 0))
        self.tree.bind("<<TreeviewSelect>>", self.selection)
        self.tree.insert("", tk.END, values=("待检测", "点击上方按钮开始", "结果会按安装包显示"))
        root.after(100, self.poll)

    def button(self, parent, label, cmd, primary=False):
        return tk.Button(
            parent,
            text=label,
            command=cmd,
            font=(FONT, 10, "bold" if primary else "normal"),
            padx=15,
            pady=7,
            bd=0,
            relief="flat",
            cursor="hand2",
            bg=BLUE if primary else "#e3eaf4",
            fg="white" if primary else INK,
            activebackground="#cbdcf7",
            activeforeground=INK,
        )

    def describe(self):
        main = Path(self.path.get()).resolve() == (Path(self.manager.get()) / "Mods").resolve()
        self.hint.config(
            text=(
                "修复前请退出游戏和 Fluffy。已验证的 ZIP 会先备份再替换，程序运行时仅另存修复包。"
                if main
                else "自选文件夹仅生成修复副本。原始 ZIP 会保留在原位。"
            )
        )

    def home(self):
        self.path.set(str(Path(self.manager.get()) / "Mods"))
        self.describe()

    def remember(self):
        try:
            save_settings(Path(self.game.get()), Path(self.manager.get()))
        except OSError:
            self.note.config(text="路径仅本次有效。请将工具解压到可写文件夹。")

    def choose_game(self):
        value = filedialog.askdirectory(
            parent=self.root, title="选择包含 StreetFighter6.exe 的文件夹", mustexist=True
        )
        if not value:
            return
        if not (Path(value) / "StreetFighter6.exe").is_file():
            messagebox.showerror("游戏目录", "该目录没有 StreetFighter6.exe。", parent=self.root)
            return
        self.game.set(str(Path(value)))
        self.remember()

    def choose_manager(self):
        value = filedialog.askdirectory(
            parent=self.root, title="选择 Fluffy 根目录或 Games/SF6", mustexist=True
        )
        if not value:
            return
        manager = manager_folder(value)
        if not (manager / "Mods").is_dir():
            messagebox.showerror(
                "Fluffy 目录", "未找到 Games/SF6/Mods。请先用 Fluffy 打开街霸 6。", parent=self.root
            )
            return
        self.manager.set(str(manager))
        self.home()
        self.remember()

    def add_zip(self):
        value = filedialog.askopenfilename(
            parent=self.root,
            title="选择一份已在当前游戏中验证正常的 ZIP",
            filetypes=[("MOD ZIP", "*.zip")],
            initialdir=self.path.get(),
        )
        if not value:
            return
        if messagebox.askyesno(
            "登记个人基线",
            f"仅登记你已在当前游戏版本中验证正常的包。\n\n{Path(value).name}\n\n同名个人登记会更新，原 ZIP 保持不变。确定登记？",
            parent=self.root,
        ):
            self.start("register", Path(value))

    def browse(self):
        path = filedialog.askdirectory(parent=self.root, initialdir=self.path.get(), mustexist=True)
        if path:
            self.path.set(str(Path(path)))
        self.describe()

    def selection(self, _):
        sel = self.tree.selection()
        if sel:
            self.detail.config(text=" · ".join(self.tree.item(sel[0], "values")))

    def close(self):
        if self.busy:
            self.detail.config(text="正在核对文件，完成后即可关闭。")
        else:
            self.root.destroy()

    def start(self, mode, archive=None):
        if self.busy:
            return
        self.busy = True
        self.tree.delete(*self.tree.get_children())
        for button in [*self.controls, self.folder, self.openlog]:
            button.config(state="disabled")
        self.bar["value"] = 0
        self.status.config(text="正在读取游戏归档…", fg=INK)
        self.note.config(text="准备核对原版结构，请稍候。", fg=MUTED)
        folder = Path(self.path.get())
        game = Path(self.game.get())
        manager = Path(self.manager.get())
        more = self.more.get()

        def worker():
            try:
                if archive:
                    receipt = register(archive, file_hash(archive), game, manager, personal=True)
                    self.events.put(("registered", receipt))
                    return
                result = run(
                    folder,
                    game,
                    manager,
                    self.reports,
                    mode,
                    lambda *args: self.events.put(("step", args)),
                    include_others=more,
                )
                self.events.put(("done", result))
            except Exception as ex:
                self.events.put(("error", str(ex)))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        while not self.events.empty():
            what, args = self.events.get()
            if what == "step":
                label, index, count, row = args
                self.status.config(text=f"正在检查  {index} / {count}")
                self.bar.config(value=index, maximum=max(1, count))
                self.note.config(text=label)
                if row:
                    self.tree.insert(
                        "",
                        tk.END if row["status"] == GOOD else 0,
                        values=(row["status"], row["name"], row["detail"]),
                        tags=(row["status"],),
                    )
                continue
            self.busy = False
            for button in self.controls:
                button.config(state="normal")
            if what == "registered":
                self.bar.config(value=1, maximum=1)
                self.status.config(text="本地登记成功", fg=INK)
                self.note.config(text="已保存基线。将同名 ZIP 放入扫描目录后即可检测。")
                self.tree.insert("", tk.END, values=("已登记", args["name"], "ZIP 内容未修改"))
                self.detail.config(text=f"Steam Build {args['build']}    ·    已登记 {args['count']} 款")
                continue
            if what == "error":
                self.status.config(text="本次检查未完成", fg="#ad3a33")
                self.note.config(text=args)
                continue
            self.output = Path(args["directory"])
            self.folder.config(state="normal")
            self.openlog.config(state="normal")
            counts = args["counts"]
            self.status.config(
                text="完成    "
                + "    ".join(
                    f"{k} {counts[k]}"
                    for k in (FIXED, COPY, NEED, GOOD, REVIEW, FAIL, SKIP)
                    if counts.get(k)
                )
            )
            if not args["processed"]:
                self.status.config(text="没有可检测的 ZIP", fg="#955209")
            tips = list(args["warnings"])
            if not args["processed"]:
                tips.insert(0, "没有完成任何受支持包的核对。请确认扫描目录、文件名和支持的格式。")
            if counts.get(COPY):
                tips.insert(0, "已另存的项目请到“修复包”取用，原包未替换。")
            if counts.get(FIXED):
                tips.insert(0, "请在 Fluffy 重新安装已替换项目。原件见“原包备份”。")
            if counts.get(NEED):
                tips.append("仅检测没有改包。点击“检测并修复”继续。")
            if counts.get(REVIEW) or counts.get(FAIL):
                tips.append("有项目需要人工复核，请查看报告。")
            if not tips:
                tips.append("未发现能自动修复的冲突。选人和动作表现仍需在游戏中确认。")
            self.bar.config(value=1, maximum=1)
            self.note.config(text=" ".join(tips[:3]), fg="#955209" if args["warnings"] else MUTED)
            self.detail.config(
                text=f"Steam Build {args['build']}    ·    命中登记 {args['matched']} / {args['registered']} 款    ·    点击条目可查看完整说明。"
            )
            if not self.tree.get_children():
                self.tree.insert("", tk.END, values=("未找到", "没有可处理的项目 ZIP", "请检查文件夹"))
        self.root.after(100, self.poll)


def main(argv=None):
    parser = argparse.ArgumentParser(description="SF6ModDoctor 1.2.0")
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--mode", choices=["check", "copy", "repair"])
    task.add_argument("--register-final", type=Path)
    task.add_argument("--add-zip", type=Path)
    parser.add_argument("--sha256", default="")
    parser.add_argument("--replaces")
    parser.add_argument("--reference", action="append", default=[])
    parser.add_argument("--game", type=Path, default=GAME)
    parser.add_argument("--manager", type=Path, default=MANAGER)
    parser.add_argument("--mods", type=Path)
    parser.add_argument("--reports", type=Path, default=HOME)
    parser.add_argument("--include-others", action="store_true")
    options = parser.parse_args(argv)
    manager = manager_folder(options.manager)
    folder = options.mods or manager / "Mods"
    archive = options.register_final or options.add_zip
    if archive:
        result = RELEASE_DIR / "最近登记结果.json"
        try:
            expected = options.sha256
            if options.add_zip and not expected:
                expected = file_hash(archive)
            receipt = register(
                archive,
                expected,
                options.game,
                manager,
                RELEASE_DIR,
                options.replaces,
                options.reference,
                personal=bool(options.add_zip),
            )
            summary = {k: receipt[k] for k in ("name", "sha256", "count", "status", "changed")}
        except Exception as ex:
            summary = {"error": str(ex)}
        try:
            result.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
        except OSError as error:
            if sys.stderr:
                print(error, file=sys.stderr)
            return 2
        if sys.stdout:
            print(summary)
        return int("error" in summary)
    if options.mode:
        try:
            report = run(
                folder,
                options.game,
                manager,
                options.reports,
                options.mode,
                include_others=options.include_others,
            )
        except Exception as error:
            if sys.stderr:
                print(error, file=sys.stderr)
            try:
                if not any(
                    options.reports.resolve().is_relative_to(p.resolve())
                    for p in (folder, manager / "Mods")
                ):
                    options.reports.mkdir(exist_ok=True, parents=True)
                    (options.reports / "最近错误.txt").write_text(str(error), encoding="utf-8-sig")
            except OSError:
                pass
            return 2
        if sys.stdout:
            print(report["counts"], report["directory"])
        if not report["processed"]:
            return 2
        return int(bool(report["counts"].get(FAIL) or report["counts"].get(REVIEW)))
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    window = Window(root, options.game, manager, folder, options.reports)
    window.more.set(options.include_others)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
