# -*- coding: utf-8 -*-
"""
喵时纪程 - 月末自评助手
按「自评周期」汇总工作事件：首次点击月末自评时记录当天为周期起点，
之后每次点击都汇总「周期起点 ~ 点击当天」的全部事件（可跨月），
按考核表 5 个类别给出自评建议分，并生成 200 字以内的「工作陈述」，
支持一键复制粘贴到 OA 考核表。纯标准库实现。
"""
import csv
import datetime
import json
import os
import tkinter as tk
from tkinter import ttk, messagebox
from collections import Counter, defaultdict

import summary_gen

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
    d = parse_date(date_str)
    return (d.year, d.month) if d else None


def parse_date(date_str):
    """把 '2026年12月28日' / '2026-12-28' / '2026年03月02日' 解析成 datetime.date。"""
    try:
        s = str(date_str or "").strip()
        s = s.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")
        parts = [p for p in s.split("-") if p != ""]
        if len(parts) >= 3 and all(p.isdigit() for p in parts[:3]):
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
            return datetime.date(y, m, d)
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


def collect_range(events, start_date, end_date):
    """汇总 [start_date, end_date] 闭区间内的事件（可跨月）。

    返回 dict：
       stats: {类别: {'count':条数, 'types':Counter, 'days':set, 'items':[事件]}}
       items: 区间内全部事件
       total, all_days, day_range, unmapped, start, end
    """
    stats = {}
    for name, _ in CATEGORIES:
        stats[name] = {"count": 0, "types": Counter(), "days": set(), "items": []}
    all_days = set()
    unmapped = Counter()
    items = []
    for e in events:
        d = parse_date(e.get("日期"))
        if d is None or d < start_date or d > end_date:
            continue
        items.append(e)
        all_days.add(d)
        cat, unknown = map_category(e.get("类型"))
        if unknown:
            unmapped[unknown] += 1
        s = stats[cat]
        s["count"] += 1
        s["types"][(e.get("类型") or "").strip() or "(未分类)"] += 1
        s["days"].add(d)

    days_sorted = sorted(all_days)
    return {
        "stats": stats,
        "items": items,
        "total": sum(s["count"] for s in stats.values()),
        "all_days": all_days,
        "day_range": ("%s ~ %s" % (days_sorted[0].isoformat(), days_sorted[-1].isoformat()))
                     if days_sorted else "本期暂无记录",
        "unmapped": unmapped,
        "start": start_date,
        "end": end_date,
    }


def collect_month(events, year, month):
    """汇总某自然月（保留兼容接口）。"""
    import calendar
    last = calendar.monthrange(year, month)[1]
    return collect_range(events, datetime.date(year, month, 1), datetime.date(year, month, last))


def parse_month_day(date_str):
    d = parse_date(date_str)
    return d.day if d else None


# ---------- 自评周期存档 ----------
CYCLE_START_KEY = "_cycle_start"
CYCLE_HISTORY_KEY = "_cycle_history"


def load_saved(save_file):
    """读取自评存档 JSON，失败返回空 dict。"""
    if not save_file or not os.path.exists(save_file):
        return {}
    try:
        with open(save_file, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def write_saved(save_file, saved):
    if not save_file:
        return False
    try:
        with open(save_file, "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def get_cycle_start(save_file, today=None):
    """读取周期起点；首次调用时把今天记为起点并写入存档。"""
    today = today or datetime.date.today()
    saved = load_saved(save_file)
    d = parse_date(saved.get(CYCLE_START_KEY)) if isinstance(saved.get(CYCLE_START_KEY), str) else None
    if d is None:
        d = today
        saved[CYCLE_START_KEY] = d.isoformat()
        write_saved(save_file, saved)
    return d


def set_cycle_start(save_file, day, saved=None):
    """更新周期起点。"""
    if save_file:
        data = saved if saved is not None else load_saved(save_file)
        data[CYCLE_START_KEY] = day.isoformat()
        write_saved(save_file, data)
    return day


def suggest_score(count, active_days):
    """按本周期日均条数给出自评建议分（0~6 分，整数档，便于对照考核表填写）。"""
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


def build_summary(year, month, data, mode="compact"):
    """生成「工作陈述」草稿：依据本周期每条记录的「事件描述」「备注」归纳成段。

    mode='compact' 精简版（严格不超 SUMMARY_LIMIT 字）；mode='detail' 详细版。
    """
    items = data.get("items")
    if items is None:
        items = []
        for s in data["stats"].values():
            items.extend(s["items"])
    return summary_gen.build_summary(year, month, items, mode=mode, limit=SUMMARY_LIMIT)


class MonthlyReviewDialog(tk.Toplevel):
    """月末自评窗口：按「周期起点 ~ 今天」汇总，5 类统计 + 建议分 + 200 字内工作陈述 + 一键复制"""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("月末自评助手 - 喵时纪程")
        self.geometry("980x720")
        self.minsize(860, 640)
        self.transient(parent)
        self.grab_set()

        self.data_file = getattr(app, "DATA_FILE", None)
        self.save_file = os.path.join(os.path.dirname(self.data_file), "自评记录.json") if self.data_file else None
        self.saved = self._load_saved()

        # 事件源：优先用内存中已加载的最新事件，回退到文件
        self.events = getattr(app, "events", None) or load_events(self.data_file)
        self.today = datetime.date.today()
        # 首次打开时以当天为周期起点；之后一直沿用，直到用户手动「开启新周期」
        self.cycle_start = get_cycle_start(self.save_file, self.today)
        self.start_var = tk.StringVar(value=self.cycle_start.isoformat())
        self.score_vars = {}
        self.summary_text = None
        self.count_label = None
        self.info_label = None
        self.total_label = None
        self.range_label = None

        self._build_ui()
        self._refresh()

    # ---------- 存档 ----------
    def _load_saved(self):
        return load_saved(self.save_file)

    def _save_current(self):
        if not self.save_file:
            return False
        key = self.cycle_start.isoformat()
        rec = self.saved.get(key, {})
        if not isinstance(rec, dict):
            rec = {}
        rec["scores"] = {name: self.score_vars[name].get() for name, _ in CATEGORIES}
        rec["summary"] = self.summary_text.get("1.0", tk.END).strip()
        rec["period_end"] = self.today.isoformat()
        rec["total"] = getattr(self, "_current_data", {}).get("total", 0)
        self.saved[key] = rec
        self.saved[CYCLE_START_KEY] = key
        return write_saved(self.save_file, self.saved)

    # ---------- 界面 ----------
    def _build_ui(self):
        style = ttk.Style()
        style.configure("ReviewTitle.TLabel", font=("Microsoft YaHei", 13, "bold"), foreground="#2c3e50")
        style.configure("ReviewHint.TLabel", font=("Microsoft YaHei", 9), foreground="#7f8c8d")
        style.configure("ReviewHead.TLabel", font=("Microsoft YaHei", 10, "bold"), foreground="#2c3e50")
        style.configure("ReviewTotal.TLabel", font=("Microsoft YaHei", 12, "bold"), foreground="#c0392b")

        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill=tk.X)
        ttk.Label(top, text="月末自评助手", style="ReviewTitle.TLabel").pack(side=tk.LEFT)
        ttk.Label(top, text="  按「周期起始日 ~ 今天」汇总记录（可跨月），填好自评分与工作陈述后一键复制",
                  style="ReviewHint.TLabel").pack(side=tk.LEFT, padx=(6, 0))

        period_bar = ttk.Frame(self, padding=(12, 4, 12, 2))
        period_bar.pack(fill=tk.X)
        ttk.Label(period_bar, text="自评周期起始日：", style="ReviewHead.TLabel").pack(side=tk.LEFT)
        start_entry = ttk.Entry(period_bar, textvariable=self.start_var, width=12)
        start_entry.pack(side=tk.LEFT)
        start_entry.bind("<Return>", lambda _e: self._apply_start())
        ttk.Button(period_bar, text="应用起始日", command=self._apply_start).pack(side=tk.LEFT, padx=(4, 10))
        self.range_label = ttk.Label(period_bar, text="", style="ReviewHead.TLabel", foreground="#2980b9")
        self.range_label.pack(side=tk.LEFT)
        ttk.Button(period_bar, text="开启新周期", command=self._start_new_cycle).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(period_bar, text="重新生成", command=self._refresh).pack(side=tk.RIGHT)
        ttk.Label(period_bar, text="统计截止：今天  ", style="ReviewHint.TLabel").pack(side=tk.RIGHT, padx=(0, 6))

        self.info_label = ttk.Label(self, text="", style="ReviewHint.TLabel", padding=(12, 0, 12, 6))
        self.info_label.pack(fill=tk.X)

        # 5 类评分表
        table_card = ttk.LabelFrame(self, text="各类别自评（满分 6.00 分 / 类，合计 30.00 分）", padding=10)
        table_card.pack(fill=tk.X, padx=12, pady=(0, 8))

        head = ttk.Frame(table_card)
        head.pack(fill=tk.X, pady=(0, 4))
        cols = [(0, "类别", 24), (1, "本期条数", 9), (2, "覆盖天数", 9),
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
        ttk.Button(bar, text="生成精简版（≤200字）",
                   command=lambda: self._regenerate_summary("compact")).pack(side=tk.LEFT)
        ttk.Button(bar, text="生成详细版", style="Accent.TButton",
                   command=lambda: self._regenerate_summary("detail")).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(bar, text="  依据本周期「事件描述」「备注」自动归纳，生成后可再手动修改",
                  style="ReviewHint.TLabel").pack(side=tk.LEFT, padx=(6, 0))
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
        ttk.Button(bottom, text="保存本周期", command=self._save_and_notify).pack(side=tk.LEFT, padx=4)
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side=tk.RIGHT, padx=4)

    # ---------- 周期操作 ----------
    def _apply_start(self):
        old = self.cycle_start.isoformat()
        self._refresh()
        if self.cycle_start.isoformat() != old:
            messagebox.showinfo("已更新周期", "自评周期已改为 %s ~ %s，统计与建议分已刷新。" % (
                self.cycle_start.isoformat(), self.today.isoformat()), parent=self)

    def _start_new_cycle(self):
        if not messagebox.askyesno(
                "开启新周期",
                "确定以今天（%s）作为新的自评周期起点吗？\n\n"
                "当前周期（%s ~ %s）的分数与陈述会归档保存，之后统计将从今天重新开始。" % (
                    self.today.isoformat(), self.cycle_start.isoformat(),
                    (self.today - datetime.timedelta(days=1)).isoformat()),
                parent=self):
            return
        # 归档当前周期
        key = self.cycle_start.isoformat()
        rec = self.saved.get(key, {})
        if isinstance(rec, dict):
            history = self.saved.get(CYCLE_HISTORY_KEY)
            if not isinstance(history, list):
                history = []
            history.append({
                "start": key,
                "end": (self.today - datetime.timedelta(days=1)).isoformat(),
                "scores": rec.get("scores", {}),
                "summary": rec.get("summary", ""),
                "total": rec.get("total", 0),
            })
            self.saved[CYCLE_HISTORY_KEY] = history
        self.cycle_start = set_cycle_start(self.save_file, self.today, self.saved)
        self.start_var.set(self.cycle_start.isoformat())
        self.saved = self._load_saved()
        self._refresh()
        messagebox.showinfo("已开启新周期", "新周期从 %s 开始，共 0 条记录。" % self.today.isoformat(), parent=self)

    # ---------- 数据刷新 ----------
    def _refresh(self):
        start = parse_date(self.start_var.get())
        if start is None:
            messagebox.showwarning("日期格式不对", "请按 YYYY-MM-DD 填写周期起始日，例如 2026-11-28。", parent=self)
            self.start_var.set(self.cycle_start.isoformat())
            return
        if start > self.today:
            messagebox.showwarning("日期超出范围", "周期起始日不能晚于今天。", parent=self)
            self.start_var.set(self.cycle_start.isoformat())
            return
        self.cycle_start = set_cycle_start(self.save_file, start, self.saved)
        data = collect_range(self.events, start, self.today)
        self._current_data = data
        self._current_ym = (start.year, start.month)
        self._suggestions = {}

        self.range_label.configure(text="统计区间：%s ~ %s" % (start.isoformat(), self.today.isoformat()))
        info = "本周期共 %d 条记录，覆盖 %d 天（实际有记录：%s）" % (
            data["total"], len(data["all_days"]), data["day_range"])
        if data["unmapped"]:
            info += "  ·  未预设类型已归入第5类：%s" % "、".join(data["unmapped"].keys())
        self.info_label.configure(text=info)

        saved_rec = self.saved.get(start.isoformat(), {})
        if not isinstance(saved_rec, dict):
            saved_rec = {}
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
        summary = saved_summary if saved_summary else build_summary(start.year, start.month, data)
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
            text="%d / %d 字%s" % (n, SUMMARY_LIMIT, "（超出 200 字，可点「生成精简版」）" if n > SUMMARY_LIMIT else ""),
            foreground="#e74c3c" if n > SUMMARY_LIMIT else "#7f8c8d")

    def _regenerate_summary(self, mode="compact"):
        y, m = self._current_ym
        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert("1.0", build_summary(y, m, self._current_data, mode=mode))
        self._update_count()

    def _show_detail(self, name, desc):
        data = getattr(self, "_current_data", None)
        if not data:
            return
        items = data["stats"][name]["items"]
        win = tk.Toplevel(self)
        win.title("%s - 本期事件明细" % name)
        win.geometry("760x480")
        win.transient(self)
        win.grab_set()
        ttk.Label(win, text="%s：%s  （本周期 %d 条，%s ~ %s）" % (
            name, desc, len(items), self.cycle_start.isoformat(), self.today.isoformat()),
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
            messagebox.showinfo("已保存", "本周期自评已保存，同一周期内再次打开会自动恢复并汇总到当天。", parent=self)
        else:
            messagebox.showwarning("保存失败", "无法写入自评存档文件，但复制功能不受影响。", parent=self)


class ReviewConfirmDialog(tk.Toplevel):
    """防误触二次确认弹窗：先显示统计区间与条数，确认按钮带倒计时，防止连点误进。"""

    def __init__(self, parent, app, on_confirm, delay_ms=2000):
        super().__init__(parent)
        self.title("防误触确认 - 月末自评")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.withdraw()
        self.on_confirm = on_confirm

        data_file = getattr(app, "DATA_FILE", None)
        save_file = os.path.join(os.path.dirname(data_file), "自评记录.json") if data_file else None
        events = getattr(app, "events", None) or load_events(data_file)
        today = datetime.date.today()
        start = get_cycle_start(save_file, today)
        total = collect_range(events, start, today)["total"]
        days = (today - start).days + 1

        body = ttk.Frame(self, padding=(18, 16, 18, 10))
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text="确定要打开「月末自评」吗？",
                  font=("Microsoft YaHei", 12, "bold"), foreground="#2c3e50").pack(anchor=tk.W)
        ttk.Label(body, text="（防误触确认：点错可直接关闭本窗口）",
                  font=("Microsoft YaHei", 9), foreground="#7f8c8d").pack(anchor=tk.W, pady=(2, 10))
        info = ttk.Frame(body, padding=(8, 4), relief=tk.GROOVE, borderwidth=1)
        info.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(info, text="自评周期：%s ~ %s（共 %d 天）" % (start.isoformat(), today.isoformat(), days),
                  font=("Microsoft YaHei", 10)).pack(anchor=tk.W, pady=2)
        ttk.Label(info, text="区间内记录：%d 条" % total,
                  font=("Microsoft YaHei", 10, "bold"), foreground="#2980b9").pack(anchor=tk.W, pady=2)
        ttk.Label(body, text="进入后可修改周期起始日或开启新周期。",
                  font=("Microsoft YaHei", 9), foreground="#7f8c8d").pack(anchor=tk.W)

        btns = ttk.Frame(body)
        btns.pack(fill=tk.X, pady=(12, 0))
        self.confirm_btn = ttk.Button(btns, text="确认打开", style="Accent.TButton",
                                      command=self._confirm, state=tk.DISABLED)
        self.confirm_btn.pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(btns, text="取消", command=self.destroy).pack(side=tk.RIGHT)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, (parent.winfo_screenwidth() - w) // 2)
        y = max(0, (parent.winfo_screenheight() - h) // 2)
        self.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.deiconify()

        self._left = (delay_ms + 999) // 1000
        self._tick()

    def _tick(self):
        if self._left > 0:
            self.confirm_btn.configure(state=tk.DISABLED, text="确认打开（%d 秒）" % self._left)
            self._left -= 1
            self.after(1000, self._tick)
        else:
            self.confirm_btn.configure(state=tk.NORMAL, text="确认打开月末自评")

    def _confirm(self):
        cb = self.on_confirm
        self.destroy()
        if cb:
            cb()


def open_monthly_review(parent, app):
    """供主界面按钮调用：先经过防误触二次确认，再打开月末自评窗口。"""
    return ReviewConfirmDialog(parent, app, lambda: MonthlyReviewDialog(parent, app))
