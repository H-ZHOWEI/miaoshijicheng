# -*- coding: utf-8 -*-
"""
喵时纪程 - 月末自评助手
按考核表的 5 个类别，自动汇总本月工作事件、给出自评建议分，
并生成 200 字以内的「工作陈述」，支持一键复制粘贴到 OA 考核表。
纯标准库实现。
"""
import csv
import datetime
import json
import os
import tkinter as tk
from tkinter import ttk, messagebox
from collections import Counter, defaultdict

# 考核表 5 个类别（顺序与考核表一致），每类满分 6 分，合计 30 分
CATEGORIES = [
    ("硬件维护", "全公司电脑、打印机等基本故障维护"),
    ("软件维护", "电脑系统、软件安装等基本维护"),
    ("OA系统运维", "OA 系统运维、日常故障、表单与审批流程维护"),
    ("工资系统", "工资系统运维、单价维护"),
    ("重点/改善精益工作", "重点任务完成情况，无重点时按本职工作与配合度评"),
]
MAX_SCORE = 6.0
SUMMARY_LIMIT = 200

# 事件「类型」-> 考核类别 的映射。未列出的类型归入「重点/改善精益工作」。
TYPE_MAP = {
    # 1 硬件维护
    "硬件维护": "硬件维护",
    "打印机维护": "硬件维护",
    "新增设备": "硬件维护",
    "网络维护": "硬件维护",
    "云桌面维护": "硬件维护",
    "共享盘维护": "硬件维护",
    "邮箱设置": "硬件维护",
    "备份文件": "硬件维护",
    "资料备份": "硬件维护",
    # 2 软件维护
    "软件维护": "软件维护",
    "软件安装": "软件维护",
    "系统维护": "软件维护",
    "授权": "软件维护",
    "权限": "软件维护",
    "M3设置": "软件维护",
    "电子签名维护": "软件维护",
    # 3 OA系统运维
    "OA流程维护": "OA系统运维",
    "OA表单设置": "OA系统运维",
    "OA表单维护": "OA系统运维",
    "OA新增枚举": "OA系统运维",
    "OA报表维护": "OA系统运维",
    "OA文档中心维护": "OA系统运维",
    "OA账号维护": "OA系统运维",
    "批处理表单": "OA系统运维",
    "订餐数据维护": "OA系统运维",
    "考勤维护": "OA系统运维",
    # 4 工资系统
    "OA工资单价维护": "工资系统",
    # 5 重点/改善精益工作（日常本职工作、配合度、资料与事务）
    "工艺资料更新": "重点/改善精益工作",
    "员工入职办理": "重点/改善精益工作",
    "员工离职办理": "重点/改善精益工作",
    "指导": "重点/改善精益工作",
    "开会": "重点/改善精益工作",
    "记录": "重点/改善精益工作",
    "月度采购": "重点/改善精益工作",
    "帮忙": "重点/改善精益工作",
    "其他": "重点/改善精益工作",
    "手机号用错了": "重点/改善精益工作",
}
FALLBACK_CATEGORY = "重点/改善精益工作"


def map_category(event_type):
    """把事件类型映射到考核类别；未知类型归入兜底类别并返回该类型名。"""
    t = (event_type or "").strip()
    if t in TYPE_MAP:
        return TYPE_MAP[t], None
    return FALLBACK_CATEGORY, t or None


def load_events(data_file):
    """从 CSV 读取事件列表，失败时返回空列表。"""
    try:
        with open(data_file, "r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def parse_month(date_str):
    """从 '2026年12月28日' 解析出 (2026, 12)，失败返回 None。"""
    try:
        parts = str(date_str or "").replace("年", "-").replace("月", "-").replace("日", "").split("-")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            y, m = int(parts[0]), int(parts[1])
            if 2000 <= y <= 2100 and 1 <= m <= 12:
                return y, m
    except Exception:
        pass
    return None


def available_months(events):
    """返回有记录的月份 [(y, m), ...]，按最新在前。"""
    months = set()
    for e in events:
        ym = parse_month(e.get("日期"))
        if ym:
            months.add(ym)
    return sorted(months, reverse=True)


def collect_month(events, year, month):
    """汇总某月数据，返回 dict：
       stats: {类别: {'count':条数, 'types':Counter, 'days':set, 'items':[事件]}}
       total, all_days, day_range, unmapped
    """
    stats = {}
    for name, _ in CATEGORIES:
        stats[name] = {"count": 0, "types": Counter(), "days": set(), "items": []}
    all_days = set()
    unmapped = Counter()
    for e in events:
        d = e.get("日期", "")
        if parse_month(d) != (year, month):
            continue
        all_days.add(d)
        cat, unknown = map_category(e.get("类型"))
        if unknown:
            unmapped[unknown] += 1
        s = stats[cat]
        s["count"] += 1
        s["types"][(e.get("类型") or "").strip() or "(未分类)"] += 1
        day_num = parse_month_day(d)
        if day_num:
            s["days"].add(day_num)
        s["items"].append(e)

    days_sorted = sorted(all_days, key=lambda x: parse_month_day(x) or 0)
    return {
        "stats": stats,
        "total": sum(s["count"] for s in stats.values()),
        "all_days": all_days,
        "day_range": ("%s ~ %s" % (days_sorted[0], days_sorted[-1])) if days_sorted else "本月暂无记录",
        "unmapped": unmapped,
    }


def parse_month_day(date_str):
    try:
        return int(str(date_str).replace("日", "").split("月")[-1])
    except Exception:
        return None


def suggest_score(count, active_days):
    """按本月日均条数给出自评建议分（0~6 分，整数档，便于对照考核表填写）。"""
    if count <= 0:
        return 0.0
    per_day = count / max(1, active_days)
    if per_day < 0.5:
        return 3.0
    if per_day < 1.5:
        return 4.0
    if per_day < 3.0:
        return 5.0
    return 6.0


def build_summary(year, month, data):
    """生成 200 字以内的「工作陈述」草稿，严格不超 SUMMARY_LIMIT 字。"""
    stats = data["stats"]
    total = data["total"]
    active_days = len(data["all_days"])
    month_str = "%d年%d月" % (year, month)
    if total == 0:
        return "本月暂无工作记录。"

    ordered = [name for name, _ in CATEGORIES if stats[name]["count"] > 0]

    # 版本一：带主要类型明细，信息最丰富
    detail_parts = []
    for name in ordered:
        s = stats[name]
        top = "、".join(k for k, _ in s["types"].most_common(2))
        detail_parts.append("%s %d 条（%s）" % (name, s["count"], top))
    text = "本月（%s）共记录工作事件 %d 条，覆盖 %d 天。其中：%s。各项运维保障工作按计划完成，响应及时。" % (
        month_str, total, active_days, "；".join(detail_parts))
    if len(text) <= SUMMARY_LIMIT:
        return text

    # 版本二：只列类别与条数
    brief_parts = ["%s %d 条" % (name, stats[name]["count"]) for name in ordered]
    text = "本月（%s）共处理工作事件 %d 条，覆盖 %d 天。其中：%s。各项运维保障工作按计划完成，处理及时。" % (
        month_str, total, active_days, "；".join(brief_parts))
    if len(text) <= SUMMARY_LIMIT:
        return text

    # 版本三：精简总述
    text = "本月（%s）共处理工作事件 %d 条，覆盖 %d 天，涉及%s等类别，各项运维保障工作按计划完成。" % (
        month_str, total, active_days, "、".join(ordered[:3]))
    return text[:SUMMARY_LIMIT]


class MonthlyReviewDialog(tk.Toplevel):
    """月末自评窗口：5 类统计 + 建议分 + 自评输入 + 200 字内工作陈述 + 一键复制"""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("月末自评助手 - 喵时纪程")
        self.geometry("980x700")
        self.minsize(860, 620)
        self.transient(parent)
        self.grab_set()

        self.data_file = getattr(app, "DATA_FILE", None)
        self.save_file = os.path.join(os.path.dirname(self.data_file), "自评记录.json") if self.data_file else None
        self.saved = self._load_saved()

        # 事件源：优先用内存中已加载的最新事件，回退到文件
        self.events = getattr(app, "events", None) or load_events(self.data_file)
        months = available_months(self.events)
        now = datetime.datetime.now()
        default_ym = (now.year, now.month) if (now.year, now.month) in months else (
            months[0] if months else (now.year, now.month))
        self.month_var = tk.StringVar(value="%04d-%02d" % default_ym)
        self.score_vars = {}
        self.summary_text = None
        self.count_label = None
        self.info_label = None
        self.total_label = None

        self._build_ui()
        self._refresh()

    # ---------- 存档 ----------
    def _load_saved(self):
        if not self.save_file or not os.path.exists(self.save_file):
            return {}
        try:
            with open(self.save_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_current(self):
        if not self.save_file:
            return
        key = self.month_var.get()
        rec = self.saved.get(key, {})
        rec["scores"] = {name: self.score_vars[name].get() for name, _ in CATEGORIES}
        rec["summary"] = self.summary_text.get("1.0", tk.END).strip()
        self.saved[key] = rec
        try:
            with open(self.save_file, "w", encoding="utf-8") as f:
                json.dump(self.saved, f, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False

    # ---------- 界面 ----------
    def _build_ui(self):
        style = ttk.Style()
        style.configure("ReviewTitle.TLabel", font=("Microsoft YaHei", 13, "bold"), foreground="#2c3e50")
        style.configure("ReviewHint.TLabel", font=("Microsoft YaHei", 9), foreground="#7f8c8d")
        style.configure("ReviewHead.TLabel", font=("Microsoft YaHei", 10, "bold"), foreground="#2c3e50")
        style.configure("ReviewTotal.TLabel", font=("Microsoft YaHei", 12, "bold"), foreground="#c0392b")

        top = ttk.Frame(self, padding=(12, 10, 12, 6))
        top.pack(fill=tk.X)
        ttk.Label(top, text="月末自评助手", style="ReviewTitle.TLabel").pack(side=tk.LEFT)
        ttk.Label(top, text="  根据本月记录自动汇总，填好自评分与工作陈述后一键复制",
                  style="ReviewHint.TLabel").pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(top, text="月份:", style="ReviewHead.TLabel").pack(side=tk.RIGHT, padx=(6, 4))
        months = available_months(self.events)
        month_vals = sorted(set(["%04d-%02d" % (y, m) for y, m in months] +
                                [self.month_var.get()]), reverse=True)
        month_combo = ttk.Combobox(top, textvariable=self.month_var, values=month_vals,
                                   width=10, state="readonly")
        month_combo.pack(side=tk.RIGHT)
        month_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh())
        ttk.Button(top, text="重新生成", command=self._refresh).pack(side=tk.RIGHT, padx=(0, 8))

        self.info_label = ttk.Label(self, text="", style="ReviewHint.TLabel", padding=(12, 0, 12, 6))
        self.info_label.pack(fill=tk.X)

        # 5 类评分表
        table_card = ttk.LabelFrame(self, text="各类别自评（满分 6.00 分 / 类，合计 30.00 分）", padding=10)
        table_card.pack(fill=tk.X, padx=12, pady=(0, 8))

        head = ttk.Frame(table_card)
        head.pack(fill=tk.X, pady=(0, 4))
        cols = [(0, "类别", 24), (1, "本月条数", 9), (2, "覆盖天数", 9),
                (3, "主要涉及", 34), (4, "满分", 7), (5, "建议分", 8), (6, "自评分数", 10), (7, "明细", 7)]
        for idx, text, width in cols:
            ttk.Label(head, text=text, style="ReviewHead.TLabel", width=width,
                      anchor=tk.W if idx in (0, 3) else tk.CENTER).grid(row=0, column=idx, padx=3, sticky=tk.W)

        ttk.Separator(table_card, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 4))

        self.row_labels = {}
        for i, (name, desc) in enumerate(CATEGORIES):
            row = ttk.Frame(table_card)
            row.pack(fill=tk.X, pady=2)
            bg = "#f8f9fa" if i % 2 else "white"
            lbl_name = tk.Label(row, text="%d. %s" % (i + 1, name), width=24, anchor=tk.W,
                                bg=bg, font=("Microsoft YaHei", 10), padx=4)
            lbl_name.grid(row=0, column=0, padx=3, sticky=tk.W)
            self.row_labels[name] = lbl_name

            lbl_count = tk.Label(row, text="0", width=9, anchor=tk.CENTER, bg=bg,
                                 font=("Microsoft YaHei", 10))
            lbl_count.grid(row=0, column=1, padx=3)

            lbl_days = tk.Label(row, text="0", width=9, anchor=tk.CENTER, bg=bg,
                                font=("Microsoft YaHei", 10))
            lbl_days.grid(row=0, column=2, padx=3)

            lbl_types = tk.Label(row, text="-", width=34, anchor=tk.W, bg=bg,
                                 font=("Microsoft YaHei", 9), fg="#596275", padx=4)
            lbl_types.grid(row=0, column=3, padx=3, sticky=tk.W)

            tk.Label(row, text="6.00", width=7, anchor=tk.CENTER, bg=bg,
                     font=("Microsoft YaHei", 10)).grid(row=0, column=4, padx=3)

            lbl_sug = tk.Label(row, text="0.0", width=8, anchor=tk.CENTER, bg=bg,
                               font=("Microsoft YaHei", 10, "bold"), fg="#2980b9")
            lbl_sug.grid(row=0, column=5, padx=3)

            var = tk.StringVar(value="6.0")
            combo = ttk.Combobox(row, textvariable=var, width=8, state="readonly",
                                 values=["0", "1", "2", "3", "4", "5", "6"])
            combo.grid(row=0, column=6, padx=3)
            combo.bind("<<ComboboxSelected>>", lambda _e: self._update_total())
            self.score_vars[name] = var
            setattr(self, "_lbl_%s" % name, (lbl_count, lbl_days, lbl_types, lbl_sug))

            ttk.Button(row, text="查看", width=7,
                       command=lambda n=name, d=desc: self._show_detail(n, d)).grid(row=0, column=7, padx=3)

        total_row = ttk.Frame(table_card)
        total_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(total_row, text="采用全部建议分", command=self._apply_suggestions).pack(side=tk.LEFT)
        self.total_label = ttk.Label(total_row, text="分值合计：0.0 / 30.00", style="ReviewTotal.TLabel")
        self.total_label.pack(side=tk.RIGHT)

        # 工作陈述
        summary_card = ttk.LabelFrame(self, text="工作陈述（200 字以内，可直接复制到考核表）", padding=10)
        summary_card.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        bar = ttk.Frame(summary_card)
        bar.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(bar, text="重新生成总结", command=self._regenerate_summary).pack(side=tk.LEFT)
        self.count_label = ttk.Label(bar, text="0 / 200 字", style="ReviewHint.TLabel")
        self.count_label.pack(side=tk.RIGHT)

        txt_frame = ttk.Frame(summary_card)
        txt_frame.pack(fill=tk.BOTH, expand=True)
        self.summary_text = tk.Text(txt_frame, wrap=tk.WORD, font=("Microsoft YaHei", 10),
                                    height=6, bg="#fffdf5", relief=tk.SOLID, borderwidth=1)
        self.summary_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(txt_frame, orient=tk.VERTICAL, command=self.summary_text.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.summary_text.configure(yscrollcommand=sb.set)
        self.summary_text.bind("<KeyRelease>", self._update_count)

        # 底部操作栏
        bottom = ttk.Frame(self, padding=(12, 4, 12, 10))
        bottom.pack(fill=tk.X)
        ttk.Button(bottom, text="复制自评分数", command=self._copy_scores).pack(side=tk.LEFT, padx=4)
        ttk.Button(bottom, text="复制工作陈述", command=self._copy_summary).pack(side=tk.LEFT, padx=4)
        ttk.Button(bottom, text="复制全部", command=self._copy_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(bottom, text="保存本月", command=self._save_and_notify).pack(side=tk.LEFT, padx=4)
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side=tk.RIGHT, padx=4)

    # ---------- 数据刷新 ----------
    def _refresh(self):
        try:
            y, m = [int(x) for x in self.month_var.get().split("-")]
        except Exception:
            return
        data = collect_month(self.events, y, m)
        self._current_data = data
        self._current_ym = (y, m)
        self._suggestions = {}

        info = "本月共 %d 条记录，覆盖 %d 天（%s）" % (
            data["total"], len(data["all_days"]), data["day_range"])
        if data["unmapped"]:
            info += "  ·  未预设类型已归入第5类：%s" % "、".join(data["unmapped"].keys())
        self.info_label.configure(text=info)

        saved_rec = self.saved.get(self.month_var.get(), {})
        saved_scores = saved_rec.get("scores", {})

        for name, _ in CATEGORIES:
            s = data["stats"][name]
            sug = suggest_score(s["count"], len(data["all_days"]))
            self._suggestions[name] = sug
            lbl_count, lbl_days, lbl_types, lbl_sug = getattr(self, "_lbl_%s" % name)
            lbl_count.configure(text=str(s["count"]))
            lbl_days.configure(text=str(len(s["days"])))
            top = "、".join(k for k, _ in s["types"].most_common(3)) or "-"
            lbl_types.configure(text=top)
            lbl_sug.configure(text="%.1f" % sug)
            # 优先恢复已保存的手动分数，否则用建议分
            val = saved_scores.get(name)
            if val is None:
                val = "%.1f" % sug
            self.score_vars[name].set(str(val))
            # 记录条数为 0 且分数非 0 时给个淡橙提示背景，方便发现误填
            self.row_labels[name].configure(fg="#e67e22" if s["count"] == 0 else "#2c3e50")

        self._update_total()

        saved_summary = saved_rec.get("summary")
        summary = saved_summary if saved_summary else build_summary(y, m, data)
        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert("1.0", summary)
        self._update_count()

    def _apply_suggestions(self):
        for name, _ in CATEGORIES:
            self.score_vars[name].set("%.1f" % self._suggestions[name])
        self._update_total()

    def _update_total(self):
        total = 0.0
        for name, _ in CATEGORIES:
            try:
                total += float(self.score_vars[name].get() or 0)
            except ValueError:
                pass
        self.total_label.configure(text="分值合计：%.1f / 30.00" % total)

    def _update_count(self, _event=None):
        text = self.summary_text.get("1.0", tk.END).strip()
        n = len(text)
        self.count_label.configure(
            text="%d / %d 字%s" % (n, SUMMARY_LIMIT, "（已超字数，请精简）" if n > SUMMARY_LIMIT else ""),
            foreground="#e74c3c" if n > SUMMARY_LIMIT else "#7f8c8d")

    def _regenerate_summary(self):
        y, m = self._current_ym
        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert("1.0", build_summary(y, m, self._current_data))
        self._update_count()

    def _show_detail(self, name, desc):
        data = getattr(self, "_current_data", None)
        if not data:
            return
        items = data["stats"][name]["items"]
        win = tk.Toplevel(self)
        win.title("%s - 本月事件明细" % name)
        win.geometry("760x480")
        win.transient(self)
        win.grab_set()
        ttk.Label(win, text="%s：%s  （本月 %d 条）" % (name, desc, len(items)),
                  font=("Microsoft YaHei", 10, "bold"), padding=(10, 8)).pack(fill=tk.X)
        frame = ttk.Frame(win, padding=(10, 0))
        frame.pack(fill=tk.BOTH, expand=True)
        cols = ("日期", "时间", "联系人", "类型", "事件描述", "备注")
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=16)
        widths = {"日期": 95, "时间": 65, "联系人": 75, "类型": 100, "事件描述": 240, "备注": 140}
        for c in cols:
            tree.heading(c, text=c)
            tree.column(c, width=widths[c], anchor=tk.W)
        for e in sorted(items, key=lambda x: (x.get("日期", ""), x.get("时间", "")), reverse=True):
            tree.insert("", tk.END, values=[e.get(c, "") for c in cols])
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        tree.pack(fill=tk.BOTH, expand=True)
        ttk.Button(win, text="关闭", command=win.destroy).pack(pady=8)

    # ---------- 复制 ----------
    def _clipboard(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()

    def _copy_scores(self):
        lines = ["%s：%s" % (name, self.score_vars[name].get()) for name, _ in CATEGORIES]
        lines.append("分值合计：%.1f" % sum(float(self.score_vars[n].get() or 0) for n, _ in CATEGORIES))
        self._clipboard("\n".join(lines))
        messagebox.showinfo("已复制", "5 个类别的自评分数已复制到剪贴板，可直接粘贴到考核表。", parent=self)

    def _copy_summary(self):
        text = self.summary_text.get("1.0", tk.END).strip()
        if len(text) > SUMMARY_LIMIT:
            if not messagebox.askyesno("字数超出", "工作陈述超过 200 字，仍要复制吗？", parent=self):
                return
        self._clipboard(text)
        messagebox.showinfo("已复制", "工作陈述已复制到剪贴板，可直接粘贴到「工作陈述」栏。", parent=self)

    def _copy_all(self):
        lines = ["【自评分数】"]
        lines += ["%s：%s" % (name, self.score_vars[name].get()) for name, _ in CATEGORIES]
        lines.append("分值合计：%.1f / 30.00" % sum(float(self.score_vars[n].get() or 0) for n, _ in CATEGORIES))
        lines.append("")
        lines.append("【工作陈述】")
        lines.append(self.summary_text.get("1.0", tk.END).strip())
        self._clipboard("\n".join(lines))
        messagebox.showinfo("已复制", "自评分数和工作陈述已一起复制到剪贴板。", parent=self)

    def _save_and_notify(self):
        if self._save_current():
            messagebox.showinfo("已保存", "本月自评已保存，下次打开同一月份会自动恢复。", parent=self)
        else:
            messagebox.showwarning("保存失败", "无法写入自评存档文件，但复制功能不受影响。", parent=self)


def open_monthly_review(parent, app):
    """供主界面按钮调用。"""
    return MonthlyReviewDialog(parent, app)
