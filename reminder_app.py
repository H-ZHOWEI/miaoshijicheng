# -*- coding: utf-8 -*-
"""
喵时纪程 - 工作事件记录
地基优化版 v2.0.0
- 去除 pandas / sklearn / scipy / numpy / joblib 重型依赖，exe 体积大幅下降
- 文本分类改用「字符 n-gram + 朴素贝叶斯」，绕开中文分词失效问题，模型 <1MB
- csv 读写、纯标准库日历与 Excel 导出
"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import datetime
import os
import re
import sys
import csv
import shutil
import hashlib
import pickle
import math
import random
from collections import Counter, defaultdict
import monthly_review

# ---------------- 版本信息 ----------------
APP_VERSION = "2.1.2"

# ---------------- 路径解析（兼容 PyInstaller 打包） ----------------
def app_dir():
    """返回程序数据所在目录：打包后为 exe 所在目录，否则为脚本目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

DATA_FILE = os.path.join(app_dir(), "work_events.csv")
CONTACTS_FILE = os.path.join(app_dir(), "contacts_departments.csv")
MODEL_FILE = os.path.join(app_dir(), "event_classifier.model")

# ---------------- 自动备份（写入前快照 + 容量上限轮换） ----------------
BACKUP_DIR = os.path.join(app_dir(), "备份", "自动备份")
BACKUP_MAX_BYTES = 500 * 1024 * 1024   # 备份文件夹上限 500MB，超出后淘汰最旧的备份
BACKUP_DATA_PREFIX = "work_events_"
BACKUP_CONTACTS_PREFIX = "contacts_"


def _file_md5(path):
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(256 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _list_backups(backup_dir, prefix):
    """列出某前缀的备份文件，按时间从旧到新排序 [(mtime, name, path, size)]"""
    items = []
    try:
        for name in os.listdir(backup_dir):
            if name.startswith(prefix) and name.lower().endswith(".csv"):
                p = os.path.join(backup_dir, name)
                if os.path.isfile(p):
                    st = os.stat(p)
                    items.append((st.st_mtime, name, p, st.st_size))
    except Exception:
        pass
    items.sort(key=lambda x: (x[0], x[1]))
    return items


def rotate_backups(backup_dir, max_bytes, keep_path=None):
    """备份目录总大小超过 max_bytes 时，从最旧的备份逐个删除，直到不超限。
    keep_path（刚生成的那份）永远不会被删除。返回删除的文件数。"""
    removed = 0
    try:
        files = []
        for name in os.listdir(backup_dir):
            p = os.path.join(backup_dir, name)
            if os.path.isfile(p):
                st = os.stat(p)
                files.append((st.st_mtime, name, p, st.st_size))
        total = sum(x[3] for x in files)
        if total <= max_bytes:
            return 0
        files.sort(key=lambda x: (x[0], x[1]))  # 最旧的在前
        for mtime, name, p, size in files:
            if total <= max_bytes:
                break
            if keep_path and os.path.abspath(p) == os.path.abspath(keep_path):
                continue
            try:
                os.remove(p)
                total -= size
                removed += 1
            except Exception as e:
                print("清理旧备份失败:", p, e)
    except Exception as e:
        print("轮换备份出错:", e)
    return removed


def backup_file(source_path, prefix, backup_dir=None, max_bytes=None):
    """把 source_path 快照一份到备份目录（内容与最新一份相同则跳过），随后按容量上限轮换。
    返回新生成的备份路径；跳过或失败时返回 None。"""
    backup_dir = backup_dir or BACKUP_DIR
    max_bytes = BACKUP_MAX_BYTES if max_bytes is None else max_bytes
    try:
        if not os.path.exists(source_path) or os.path.getsize(source_path) == 0:
            return None
        os.makedirs(backup_dir, exist_ok=True)
        src_md5 = _file_md5(source_path)
        existing = _list_backups(backup_dir, prefix)
        # 与最新一份内容相同则不再重复备份，避免刷满空间
        if existing and src_md5 and _file_md5(existing[-1][2]) == src_md5:
            return None
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(backup_dir, "%s%s.csv" % (prefix, stamp))
        n = 1
        while os.path.exists(dest):
            dest = os.path.join(backup_dir, "%s%s_%d.csv" % (prefix, stamp, n))
            n += 1
        shutil.copy2(source_path, dest)
        rotate_backups(backup_dir, max_bytes, keep_path=dest)
        return dest
    except Exception as e:
        print("自动备份失败:", e)
        return None


# ---------------- 文本特征与轻量分类器 ----------------
def clean_text(s):
    """清洗：去掉字母数字编号（多为零件号/单号），压缩空白"""
    if not isinstance(s, str):
        return ""
    s = re.sub(r"[A-Za-z0-9]+", " ", s)
    s = re.sub(r"\s+", "", s)
    return s


def char_ngrams(s, nlist=(2, 3)):
    """提取字符 n-gram（中文无需分词，规避分词失效问题）"""
    out = []
    for n in nlist:
        for i in range(len(s) - n + 1):
            out.append(s[i:i + n])
    return out


def featurize(desc, contact="", department="", time_str=""):
    """构造特征：主体为描述字符 n-gram，结构化字段弱化为可选提示"""
    d = clean_text(desc)
    feats = Counter()
    for g in char_ngrams(d):
        feats["g:" + g] += 1
    # 结构化特征以低权重加入，避免过拟合主导（实测纯文本 81.1%，结构化全量 80.0%）
    if department:
        feats["dept:" + department] += 0.15
    return feats


class TinyNB:
    """朴素贝叶斯分类器（纯标准库实现，模型紧凑）"""
    def __init__(self, alpha=0.3, nlist=(2, 3)):
        self.alpha = alpha
        self.nlist = nlist
        self.cls_docs = Counter()
        self.cls_feat = defaultdict(Counter)
        self.cls_total = Counter()
        self.vocab = set()
        self.total = 0
        self.logprior = {}
        self.loglik = {}
        self.den = {}
        self.base = 0.0

    def fit(self, samples):
        """samples: [(features_dict, label), ...]"""
        self.cls_docs = Counter()
        self.cls_feat = defaultdict(Counter)
        self.cls_total = Counter()
        self.vocab = set()
        self.total = 0
        for feats, label in samples:
            self.total += 1
            self.cls_docs[label] += 1
            for f, c in feats.items():
                self.cls_feat[label][f] += c
                self.cls_total[label] += c
                self.vocab.add(f)
        self.logprior = {c: math.log(n / self.total) for c, n in self.cls_docs.items()}
        V = len(self.vocab)
        max_total = max(self.cls_total.values()) if self.cls_total else 1
        self.base = math.log(self.alpha) - math.log(max_total + self.alpha * V)
        for c in self.cls_docs:
            denom = self.cls_total[c] + self.alpha * V
            self.den[c] = denom
            self.loglik[c] = {
                f: math.log(v + self.alpha) - math.log(denom)
                for f, v in self.cls_feat[c].items()
            }

    def predict(self, feats, topk=1):
        """返回 [(label, score), ...] 按分数降序"""
        scores = []
        for c in self.cls_docs:
            s = self.logprior[c]
            ll = self.loglik[c]
            denom = self.den[c]
            for f, n in feats.items():
                s += n * ll.get(f, math.log(self.alpha) - math.log(denom))
            scores.append((c, s))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:topk]

    def predict_one(self, feats):
        try:
            return self.predict(feats, 1)[0][0]
        except Exception:
            return "其他"


def train_from_events(events, min_events=20):
    """从事件列表训练分类器"""
    valid = [e for e in events if e.get("类型", "").strip() and e.get("事件描述", "").strip()]
    if len(valid) < min_events:
        return None, 0
    labels = set(e["类型"] for e in valid)
    if len(labels) < 2:
        return None, 0
    samples = []
    for e in valid:
        feats = featurize(e["事件描述"], e.get("联系人", ""), e.get("联系人部门", ""), e.get("时间", ""))
        samples.append((feats, e["类型"]))
    clf = TinyNB()
    clf.fit(samples)
    return clf, len(samples)


def evaluate_from_events(events):
    """5 折交叉验证准确率"""
    valid = [e for e in events if e.get("类型", "").strip() and e.get("事件描述", "").strip()]
    if len(valid) < 20:
        return None, len(valid)
    samples = []
    for e in valid:
        feats = featurize(e["事件描述"], e.get("联系人", ""), e.get("联系人部门", ""), e.get("时间", ""))
        samples.append((feats, e["类型"]))
    random.seed(42)
    rnd = samples[:]
    random.shuffle(rnd)
    folds = [rnd[i::5] for i in range(5)]
    accs = []
    for i in range(5):
        train = [x for j, fold in enumerate(folds) if j != i for x in fold]
        test = folds[i]
        clf = TinyNB()
        clf.fit(train)
        correct = sum(1 for f, y in test if clf.predict_one(f) == y)
        accs.append(correct / len(test) if test else 0)
    return sum(accs) / len(accs), len(valid)


# ---------------- 纯标准库 Excel 导出 ----------------
def _xml_escape(s):
    s = str(s)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def _col_name(n):
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def export_xlsx(headers, rows, path):
    """用 zipfile + xml 生成最小 xlsx，无需 openpyxl"""
    import zipfile
    sheet = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    all_rows = [headers] + rows
    for ri, row in enumerate(all_rows, 1):
        sheet.append('<row r="%d">' % ri)
        for ci, val in enumerate(row, 1):
            ref = "%s%d" % (_col_name(ci), ri)
            sheet.append('<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                         % (ref, _xml_escape(val)))
        sheet.append('</row>')
    sheet.append('</sheetData></worksheet>')

    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                     '</Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                 '</Relationships>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="事件记录" sheetId="1" r:id="rId1"/></sheets></workbook>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '</Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", "".join(sheet))


# ---------------- 纯 tk 日期选择弹窗 ----------------
class DatePicker:
    def __init__(self, parent, initial_date, on_select):
        self.top = tk.Toplevel(parent)
        self.top.title("选择日期")
        self.top.transient(parent)
        self.top.grab_set()
        self.on_select = on_select
        try:
            d = datetime.datetime.strptime(initial_date, "%Y年%m月%d日").date()
        except (ValueError, AttributeError):
            d = datetime.date.today()
        self.year = d.year
        self.month = d.month
        self.selected = d
        self._build()
        self.top.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.top.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.top.winfo_height()) // 2
        self.top.geometry("+%d+%d" % (x, y))

    def _build(self):
        for w in self.top.winfo_children():
            w.destroy()
        nav = ttk.Frame(self.top)
        nav.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(nav, text="◀", width=3, command=self.prev_month).pack(side=tk.LEFT)
        self.title_var = tk.StringVar(value="%d年 %02d月" % (self.year, self.month))
        ttk.Label(nav, textvariable=self.title_var, font=("Microsoft YaHei", 11, "bold")).pack(side=tk.LEFT, padx=10)
        ttk.Button(nav, text="▶", width=3, command=self.next_month).pack(side=tk.LEFT)
        ttk.Button(nav, text="今天", command=self.pick_today).pack(side=tk.RIGHT)

        grid = ttk.Frame(self.top)
        grid.pack(padx=8, pady=4)
        for i, wd in enumerate(["一", "二", "三", "四", "五", "六", "日"]):
            ttk.Label(grid, text=wd, width=4, anchor=tk.CENTER).grid(row=0, column=i, pady=2)
        first = datetime.date(self.year, self.month, 1)
        start = (first.weekday())  # 0=周一
        import calendar
        days = calendar.monthrange(self.year, self.month)[1]
        today = datetime.date.today()
        for idx in range(start + days):
            r, c = divmod(idx + 1, 7)
            if idx < start:
                continue
            day = idx - start + 1
            is_today = (self.year == today.year and self.month == today.month and day == today.day)
            txt = str(day)
            btn = tk.Button(grid, text=txt, width=3,
                            relief="solid" if is_today else "flat",
                            command=lambda dd=day: self.pick(dd))
            btn.grid(row=r + 1, column=c, padx=1, pady=1)

    def prev_month(self):
        self.month -= 1
        if self.month < 1:
            self.month = 12
            self.year -= 1
        self._build()

    def next_month(self):
        self.month += 1
        if self.month > 12:
            self.month = 1
            self.year += 1
        self._build()

    def pick_today(self):
        t = datetime.date.today()
        self.year, self.month = t.year, t.month
        self.pick(t.day)

    def pick(self, day):
        self.selected = datetime.date(self.year, self.month, day)
        self.on_select(self.selected.strftime("%Y年%m月%d日"))
        self.top.destroy()


# ---------------- 联系人管理窗口 ----------------
class ContactManager:
    def __init__(self, parent, main_app):
        self.parent = parent
        self.main_app = main_app
        self.window = tk.Toplevel(parent)
        self.window.title("联系人管理")
        self.window.geometry("800x600")
        self.window.transient(parent)
        self.window.grab_set()
        self.window.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.window.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.window.winfo_height()) // 2
        self.window.geometry("+%d+%d" % (x, y))
        self.create_widgets()
        self.refresh_contacts()

    def create_widgets(self):
        main_frame = ttk.Frame(self.window, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)
        search_frame = ttk.Frame(main_frame)
        search_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(search_frame, text="搜索:", style="Accent.TLabel").pack(side=tk.LEFT, padx=(0, 5))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var, width=30, style="Accent.TEntry")
        self.search_entry.pack(side=tk.LEFT, padx=(0, 10))
        self.search_entry.bind("<KeyRelease>", self.search_contacts)
        ttk.Button(search_frame, text="搜索", command=self.search_contacts, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(search_frame, text="显示全部", command=self.refresh_contacts, style="Accent.TButton").pack(side=tk.LEFT)

        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Button(button_frame, text="添加联系人", command=self.add_contact, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(button_frame, text="编辑联系人", command=self.edit_contact, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(button_frame, text="删除联系人", command=self.delete_contact, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(button_frame, text="刷新", command=self.refresh_contacts, style="Accent.TButton").pack(side=tk.LEFT)

        table_frame = ttk.Frame(main_frame)
        table_frame.pack(fill=tk.BOTH, expand=True)
        columns = ("联系人", "部门")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=20, style="Accent.Treeview")
        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=200, anchor=tk.W)
        scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<Double-1>", lambda e: self.edit_contact())

    def refresh_contacts(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for contact, department in self.main_app.contacts.items():
            self.tree.insert("", tk.END, values=(contact, department))

    def search_contacts(self, event=None):
        search_term = self.search_var.get().strip().lower()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for contact, department in self.main_app.contacts.items():
            if search_term in contact.lower() or search_term in department.lower() or not search_term:
                self.tree.insert("", tk.END, values=(contact, department))

    def add_contact(self):
        self.open_contact_dialog()

    def edit_contact(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择一个联系人！")
            return
        values = self.tree.item(selected[0], "values")
        self.open_contact_dialog(values[0], values[1])

    def open_contact_dialog(self, contact="", department=""):
        dialog = tk.Toplevel(self.window)
        dialog.title("编辑联系人" if contact else "添加联系人")
        dialog.geometry("400x200")
        dialog.transient(self.window)
        dialog.grab_set()
        dialog.update_idletasks()
        x = self.window.winfo_x() + (self.window.winfo_width() - dialog.winfo_width()) // 2
        y = self.window.winfo_y() + (self.window.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry("+%d+%d" % (x, y))
        main_frame = ttk.Frame(dialog, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(main_frame, text="联系人姓名:", style="Accent.TLabel").grid(row=0, column=0, sticky=tk.W, pady=5)
        contact_var = tk.StringVar(value=contact)
        contact_entry = ttk.Entry(main_frame, textvariable=contact_var, width=30, style="Accent.TEntry")
        contact_entry.grid(row=0, column=1, sticky=tk.W, pady=5, padx=(10, 0))
        ttk.Label(main_frame, text="部门:", style="Accent.TLabel").grid(row=1, column=0, sticky=tk.W, pady=5)
        department_var = tk.StringVar(value=department)
        department_entry = ttk.Entry(main_frame, textvariable=department_var, width=30, style="Accent.TEntry")
        department_entry.grid(row=1, column=1, sticky=tk.W, pady=5, padx=(10, 0))

        def save_contact():
            new_contact = contact_var.get().strip()
            new_department = department_var.get().strip()
            if not new_contact:
                messagebox.showwarning("警告", "联系人姓名不能为空！")
                return
            if not new_department:
                messagebox.showwarning("警告", "部门不能为空！")
                return
            if contact:
                if contact == new_contact:
                    self.main_app.contacts[contact] = new_department
                    for e in self.main_app.events:
                        if e["联系人"] == contact:
                            e["联系人部门"] = new_department
                    self.main_app.save_data()
                    messagebox.showinfo("成功", "部门已更新！")
                else:
                    if new_contact in self.main_app.contacts:
                        messagebox.showwarning("警告", "该联系人已存在！")
                        return
                    del self.main_app.contacts[contact]
                    self.main_app.contacts[new_contact] = new_department
                    for e in self.main_app.events:
                        if e["联系人"] == contact:
                            e["联系人"] = new_contact
                            e["联系人部门"] = new_department
                    self.main_app.save_data()
                    messagebox.showinfo("成功", "联系人已更新！")
            else:
                if new_contact in self.main_app.contacts:
                    messagebox.showwarning("警告", "该联系人已存在！")
                    return
                self.main_app.contacts[new_contact] = new_department
                self.main_app.save_data()
                messagebox.showinfo("成功", "联系人已添加！")
            self.main_app.contact_entry["values"] = list(self.main_app.contacts.keys())
            dialog.destroy()
            self.refresh_contacts()

        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=2, column=0, columnspan=2, pady=20)
        ttk.Button(button_frame, text="保存", command=save_contact, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(button_frame, text="取消", command=dialog.destroy, style="Accent.TButton").pack(side=tk.LEFT)
        (contact_entry if not contact else department_entry).focus()

    def delete_contact(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择一个联系人！")
            return
        values = self.tree.item(selected[0], "values")
        contact, department = values[0], values[1]
        used = any(e["联系人"] == contact for e in self.main_app.events)
        if used:
            messagebox.showwarning("警告", "该联系人在事件记录中使用中，无法删除！")
            return
        if messagebox.askyesno("确认删除", "确定要删除联系人 '%s' 吗？" % contact):
            del self.main_app.contacts[contact]
            self.main_app.save_data()
            self.main_app.contact_entry["values"] = list(self.main_app.contacts.keys())
            messagebox.showinfo("成功", "联系人已删除！")
            self.refresh_contacts()


# ---------------- 主程序 ----------------
class WorkEventRecorder:
    def __init__(self, root):
        self.root = root
        self.root.title("喵时纪程 - 工作事件记录")
        self.root.geometry("1000x780")
        try:
            self.root.iconbitmap(os.path.join(app_dir(), "application-note.ico"))
        except Exception:
            pass

        self.data_file = DATA_FILE
        self.contacts_file = CONTACTS_FILE
        self.model_file = MODEL_FILE
        self.events = []
        self.contacts = {}
        self.current_edit_item = None
        self.current_edit_index = None

        self.last_date_update = datetime.datetime.now()
        self.current_date = self.last_date_update.strftime("%Y年%m月%d日")
        self.date_locked = False
        self.locked_date = None
        self.locked_year = None
        self.locked_month = None
        self.locked_day = None

        self.used_types = set()
        self.training_mode = False
        self.classifier = None
        self.events_added_since_train = 0
        self.min_events_for_train = 20

        self.load_model()
        self.load_data()
        self.tab_order = []
        self.type_widget = None
        self.create_widgets()
        self.show_today_events()
        self.check_date_update()
        # 启动时清理历史残留 _MEI，并后台静默检查更新
        try:
            import updater as _u
            _u.cleanup_old_mei()
        except Exception:
            pass
        self.root.after(1500, self.updater.check_background)

    # ---- 数据层 ----
    def load_data(self):
        self.events = []
        self.contacts = {}
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        row["类型"] = (row.get("类型") or "其他").strip() or "其他"
                        self.events.append(row)
                self.events.sort(key=lambda e: (e.get("日期", ""), e.get("时间", "")), reverse=True)
            except Exception as e:
                print("加载数据出错:", e)
                self.events = []
        self.used_types = set(str(e.get("类型", "其他")) for e in self.events)
        if os.path.exists(self.contacts_file):
            try:
                with open(self.contacts_file, encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        self.contacts[row["联系人"]] = row["部门"]
            except Exception as e:
                print("加载联系人出错:", e)
                self.contacts = {}
        # 启动自检：数据文件为空/丢失但有可用备份时，询问是否从最新备份恢复
        if not self.events:
            self._offer_restore_from_backup()

    def _offer_restore_from_backup(self):
        try:
            backups = _list_backups(BACKUP_DIR, BACKUP_DATA_PREFIX)
            if not backups:
                return
            latest = backups[-1][2]
            n = 0
            with open(latest, encoding="utf-8-sig", newline="") as f:
                for _ in csv.DictReader(f):
                    n += 1
            if n <= 0:
                return
            ok = messagebox.askyesno(
                "数据异常",
                "当前事件记录为空（数据文件可能丢失或被清空）。\n\n"
                "发现自动备份：%s\n该备份包含 %d 条记录。\n\n是否从这份最新备份恢复？"
                % (os.path.basename(latest), n))
            if not ok:
                return
            shutil.copy2(latest, self.data_file)
            with open(self.data_file, encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    row["类型"] = (row.get("类型") or "其他").strip() or "其他"
                    self.events.append(row)
            self.events.sort(key=lambda e: (e.get("日期", ""), e.get("时间", "")), reverse=True)
            self.used_types = set(str(e.get("类型", "其他")) for e in self.events)
        except Exception as e:
            print("备份恢复失败:", e)

    def save_data(self):
        cols = ["日期", "时间", "联系人", "联系人部门", "事件描述", "类型", "备注"]
        # 1) 写入前保护：当前磁盘内容若与最新备份不同，先留一份回退点
        backup_file(self.data_file, BACKUP_DATA_PREFIX)
        backup_file(self.contacts_file, BACKUP_CONTACTS_PREFIX)
        # 2) 原子写入（先写临时文件再替换，写入中途出错不会损坏原文件）
        try:
            tmp = self.data_file + ".tmp"
            with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                for e in sorted(self.events, key=lambda x: (x.get("日期", ""), x.get("时间", "")), reverse=True):
                    w.writerow(e)
            os.replace(tmp, self.data_file)
        except Exception as e:
            messagebox.showerror("保存失败", str(e))
        try:
            tmpc = self.contacts_file + ".tmp"
            with open(tmpc, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["联系人", "部门"])
                for k, v in self.contacts.items():
                    w.writerow([k, v])
            os.replace(tmpc, self.contacts_file)
        except Exception as e:
            print("保存联系人出错:", e)
        # 3) 写入完成后备份新状态（内容未变会自动跳过；超过 500MB 淘汰最旧备份）
        backup_file(self.data_file, BACKUP_DATA_PREFIX)
        backup_file(self.contacts_file, BACKUP_CONTACTS_PREFIX)

    # ---- 模型层 ----
    def load_model(self):
        self.classifier = None
        if os.path.exists(self.model_file):
            try:
                with open(self.model_file, "rb") as f:
                    obj = pickle.load(f)
                if isinstance(obj, TinyNB):
                    self.classifier = obj
            except Exception:
                self.classifier = None

    def save_model(self, clf):
        try:
            with open(self.model_file, "wb") as f:
                pickle.dump(clf, f, protocol=4)
        except Exception as e:
            print("保存模型出错:", e)

    def train_classifier(self, silent=False):
        clf, n = train_from_events(self.events)
        if clf:
            self.classifier = clf
            self.save_model(clf)
            return True
        return False

    def predict_event_type(self, description, time_str=None, department=""):
        if not self.classifier:
            return "其他"
        feats = featurize(description, department=department, time_str=time_str)
        return self.classifier.predict_one(feats)

    def evaluate_model(self):
        acc, n = evaluate_from_events(self.events)
        if acc is None:
            messagebox.showwarning("评估失败", "需要至少20个标注事件才能评估模型（当前 %d 个）。" % n)
            return
        messagebox.showinfo("模型评估",
                            "样本数: %d\n5折交叉验证准确率: %.1f%%\n\n提示: 准确率超过85%%表示良好，低于70%%建议补充标注。"
                            % (n, acc * 100))

    # ---- 界面 ----
    def create_widgets(self):
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 顶部版本抬头（内置版本更新）
        import updater as updater_mod
        self.updater = updater_mod.UpdateController(self.root, APP_VERSION, "喵时纪程")
        header = self.updater.build_header(main_frame)
        header.pack(fill=tk.X, pady=(0, 6))

        title_frame = ttk.Frame(main_frame)
        title_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(title_frame, text="喵时纪程 - 工作事件记录",
                  font=("Microsoft YaHei", 16, "bold"), foreground="#2c3e50").pack()

        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill=tk.X, pady=(0, 5))
        self.lock_var = tk.BooleanVar(value=self.date_locked)
        ttk.Checkbutton(control_frame, text="锁定面板（保持当前日期筛选）", variable=self.lock_var,
                        command=self.toggle_date_lock, style="Accent.TCheckbutton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(control_frame, text="刷新到今天", command=self.refresh_to_today, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(control_frame, text="联系人管理", command=self.open_contact_manager, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(control_frame, text="月末自评", command=self.open_monthly_review, style="Accent.TButton").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(control_frame, text="评估模型", command=self.evaluate_model, style="Accent.TButton").pack(side=tk.RIGHT, padx=5)

        input_frame = ttk.LabelFrame(main_frame, text="新增事件", padding="10")
        input_frame.pack(fill=tk.X, pady=5)
        self.training_mode_var = tk.BooleanVar(value=self.training_mode)
        ttk.Checkbutton(input_frame, text="训练模式", variable=self.training_mode_var,
                        command=self.toggle_training_mode, style="Accent.TCheckbutton").grid(row=0, column=3, sticky=tk.E, padx=5)

        ttk.Label(input_frame, text="日期:", style="Accent.TLabel").grid(row=0, column=0, sticky=tk.W)
        self.date_var = tk.StringVar(value=self.current_date)
        self.date_entry = ttk.Entry(input_frame, textvariable=self.date_var, width=15, style="Accent.TEntry")
        self.date_entry.grid(row=0, column=1, sticky=tk.W)
        ttk.Button(input_frame, text="选择日期", command=self.select_date, style="Accent.TButton").grid(row=0, column=2, padx=5)

        ttk.Label(input_frame, text="时间:", style="Accent.TLabel").grid(row=1, column=0, sticky=tk.W)
        self.time_var = tk.StringVar(value=datetime.datetime.now().strftime("%H:%M:%S"))
        self.time_entry = ttk.Entry(input_frame, textvariable=self.time_var, width=15, style="Accent.TEntry")
        self.time_entry.grid(row=1, column=1, sticky=tk.W)
        ttk.Button(input_frame, text="当前时间", command=self.set_current_time, style="Accent.TButton").grid(row=1, column=2, padx=5)

        ttk.Label(input_frame, text="联系人:", style="Accent.TLabel").grid(row=2, column=0, sticky=tk.W)
        self.contact_var = tk.StringVar()
        self.contact_entry = ttk.Combobox(input_frame, textvariable=self.contact_var, width=15, style="Accent.TCombobox")
        self.contact_entry["values"] = list(self.contacts.keys())
        self.contact_entry.grid(row=2, column=1, sticky=tk.W)
        self.contact_entry.bind("<FocusOut>", self.check_new_contact)
        self.contact_entry.bind("<KeyRelease>", self.update_time_on_input)

        ttk.Label(input_frame, text="联系人部门:", style="Accent.TLabel").grid(row=3, column=0, sticky=tk.W)
        self.department_var = tk.StringVar()
        self.department_entry = ttk.Entry(input_frame, textvariable=self.department_var, width=20, style="Accent.TEntry")
        self.department_entry.grid(row=3, column=1, sticky=tk.W)

        ttk.Label(input_frame, text="事件描述:", style="Accent.TLabel").grid(row=4, column=0, sticky=tk.W)
        self.desc_var = tk.StringVar()
        self.desc_entry = ttk.Entry(input_frame, textvariable=self.desc_var, width=50, style="Accent.TEntry")
        self.desc_entry.grid(row=4, column=1, columnspan=3, sticky=tk.W)
        self.desc_entry.bind("<KeyRelease>", self.update_time_on_input)

        self.type_frame = ttk.Frame(input_frame)
        self.type_frame.grid(row=5, column=1, sticky=tk.W)
        ttk.Label(input_frame, text="事件类型:", style="Accent.TLabel").grid(row=5, column=0, sticky=tk.W)
        self.type_var = tk.StringVar()
        self.type_entry = ttk.Entry(self.type_frame, textvariable=self.type_var, width=15, style="Accent.TEntry")
        self.type_combobox = ttk.Combobox(self.type_frame, textvariable=self.type_var, width=15, style="Accent.TCombobox")
        self.current_type_widget = self.type_combobox
        self.type_combobox.pack()
        self.type_combobox.config(state="readonly")

        self.correction_frame = ttk.Frame(input_frame)
        self.correction_frame.grid(row=7, column=0, columnspan=4, pady=5, sticky=tk.W)
        ttk.Label(self.correction_frame, text="预测修正:", style="Accent.TLabel").pack(side=tk.LEFT)
        self.correction_var = tk.StringVar()
        self.correction_combo = ttk.Combobox(self.correction_frame, textvariable=self.correction_var, width=15,
                                             state="readonly", style="Accent.TCombobox")
        self.correction_combo.pack(side=tk.LEFT, padx=5)
        ttk.Button(self.correction_frame, text="应用修正", command=self.apply_correction, style="Accent.TButton").pack(side=tk.LEFT)
        self.correction_frame.pack_forget()
        self.update_type_combobox()

        ttk.Label(input_frame, text="备注:", style="Accent.TLabel").grid(row=6, column=0, sticky=tk.W)
        self.note_var = tk.StringVar()
        self.note_entry = ttk.Entry(input_frame, textvariable=self.note_var, width=50, style="Accent.TEntry")
        self.note_entry.grid(row=6, column=1, columnspan=3, sticky=tk.W)

        button_frame = ttk.Frame(input_frame)
        button_frame.grid(row=8, column=0, columnspan=4, pady=10)
        ttk.Button(button_frame, text="添加事件", command=self.add_event, style="Accent.TButton").pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="清空", command=self.clear_fields, style="Accent.TButton").pack(side=tk.LEFT, padx=5)

        display_frame = ttk.LabelFrame(main_frame, text="事件记录", padding="10")
        display_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        filter_frame = ttk.Frame(display_frame)
        filter_frame.pack(fill=tk.X, pady=5)
        for label, attr, width in [("按年:", "year_var", 8), ("按月:", "month_var", 8), ("按日:", "day_var", 8)]:
            ttk.Label(filter_frame, text=label, style="Accent.TLabel").pack(side=tk.LEFT)
            var = tk.StringVar()
            setattr(self, attr, var)
            combo = ttk.Combobox(filter_frame, textvariable=var, width=width, style="Accent.TCombobox")
            combo.pack(side=tk.LEFT, padx=5)
            combo.bind("<<ComboboxSelected>>", self.filter_events)
            setattr(self, attr.replace("_var", "_combo"), combo)
        ttk.Label(filter_frame, text="按类型:", style="Accent.TLabel").pack(side=tk.LEFT, padx=(10, 0))
        self.filter_type_var = tk.StringVar()
        self.filter_type_combo = ttk.Combobox(filter_frame, textvariable=self.filter_type_var,
                                              values=["全部"] + sorted(self.used_types), width=8, style="Accent.TCombobox")
        self.filter_type_combo.pack(side=tk.LEFT, padx=5)
        self.filter_type_combo.set("全部")
        self.filter_type_combo.bind("<<ComboboxSelected>>", self.filter_events)
        ttk.Button(filter_frame, text="导出Excel", command=self.export_to_excel, style="Accent.TButton").pack(side=tk.RIGHT, padx=5)
        ttk.Button(filter_frame, text="刷新", command=self.refresh_data, style="Accent.TButton").pack(side=tk.RIGHT, padx=5)
        ttk.Button(filter_frame, text="今日", command=self.show_today_events, style="Accent.TButton").pack(side=tk.RIGHT, padx=5)

        columns = ("日期", "时间", "联系人", "联系人部门", "事件描述", "类型", "备注")
        self.tree = ttk.Treeview(display_frame, columns=columns, show="headings", height=15, style="Accent.Treeview")
        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=100, anchor=tk.W)
        self.tree.column("事件描述", width=200)
        self.tree.column("备注", width=150)
        self.tree.bind("<Double-1>", self.on_double_click)
        scrollbar = ttk.Scrollbar(display_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)

        self.refresh_filter_options()
        self.display_events()

        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure("Accent.TLabel", foreground="#2c3e50", font=("Microsoft YaHei", 10))
        self.style.configure("Accent.TButton", foreground="white", background="#3498db")
        self.style.map("Accent.TButton", background=[("active", "#2980b9")])
        self.style.configure("Accent.TEntry", fieldbackground="white")
        self.style.configure("Accent.TCombobox", fieldbackground="white")
        self.style.configure("Accent.Treeview", background="white", foreground="black", rowheight=25)
        self.style.configure("Accent.TCheckbutton", font=("Microsoft YaHei", 10))
        self.setup_tab_order()

    def check_date_update(self):
        now = datetime.datetime.now()
        if (now - self.last_date_update).total_seconds() >= 43200 and not self.date_locked:
            self.current_date = now.strftime("%Y年%m月%d日")
            self.date_var.set(self.current_date)
            self.last_date_update = now
            self.year_var.set(self.current_date[:4])
            self.month_var.set(self.current_date[5:7])
            self.day_var.set(self.current_date[8:10])
            self.filter_events()
        self.root.after(60000, self.check_date_update)

    def open_contact_manager(self):
        ContactManager(self.root, self)

    def open_monthly_review(self):
        monthly_review.open_monthly_review(self.root, self)

    def toggle_date_lock(self):
        self.date_locked = self.lock_var.get()
        if self.date_locked:
            self.locked_date = self.date_var.get()
            self.locked_year = self.year_var.get()
            self.locked_month = self.month_var.get()
            self.locked_day = self.day_var.get()
        else:
            self.locked_date = None
            if self.date_var.get() != datetime.datetime.now().strftime("%Y年%m月%d日"):
                self.refresh_to_today()

    def refresh_to_today(self):
        self.date_locked = False
        self.lock_var.set(False)
        self.current_date = datetime.datetime.now().strftime("%Y年%m月%d日")
        self.date_var.set(self.current_date)
        self.last_date_update = datetime.datetime.now()
        self.year_var.set(self.current_date[:4])
        self.month_var.set(self.current_date[5:7])
        self.day_var.set(self.current_date[8:10])
        self.filter_events()

    def toggle_training_mode(self):
        self.training_mode = self.training_mode_var.get()
        self.update_type_combobox()
        self.update_tab_order_type()
        if self.training_mode:
            messagebox.showinfo("训练模式", "现在处于训练模式，您可以输入任意事件类型。\n软件将学习您的标注方式。")
        else:
            if len(self.used_types) < 2:
                messagebox.showwarning("自动模式", "需要至少2种不同类型才能预测，请先在训练模式下添加带类型的事件。")
            elif len([e for e in self.events if e.get("类型", "").strip()]) >= self.min_events_for_train:
                if self.train_classifier():
                    messagebox.showinfo("自动模式", "已启用自动分类。")
                else:
                    messagebox.showwarning("自动模式", "训练数据不足。")
            else:
                messagebox.showwarning("自动模式", "训练数据不足。")

    def update_type_combobox(self):
        if hasattr(self, "current_type_widget"):
            self.current_type_widget.pack_forget()
        if self.training_mode:
            self.type_entry.pack()
            self.current_type_widget = self.type_entry
            self.type_entry.config(state="normal")
            self.correction_frame.pack_forget()
        else:
            self.type_combobox["values"] = sorted(self.used_types) if self.used_types else ["其他"]
            current = self.type_var.get()
            if current not in self.type_combobox["values"]:
                self.type_var.set(next(iter(self.used_types)) if self.used_types else "其他")
            self.type_combobox.pack()
            self.current_type_widget = self.type_combobox
            self.type_combobox.config(state="readonly")
            self.correction_frame.grid(row=7, column=0, columnspan=4, pady=5, sticky=tk.W)
            self.correction_combo["values"] = sorted(self.used_types)
            self.correction_var.set("")
            self.update_tab_order_type()

    def update_time_on_input(self, event=None):
        if self.current_edit_item is None and (self.contact_var.get().strip() or self.desc_var.get().strip()):
            self.set_current_time()
        if not self.training_mode and len(self.desc_var.get().strip()) > 5 and len(self.used_types) >= 2 and self.classifier:
            predicted = self.predict_event_type(self.desc_var.get(), self.time_var.get(), self.department_var.get())
            self.type_var.set(predicted)
            self.correction_combo["values"] = sorted(self.used_types)
            self.correction_var.set("")

    def apply_correction(self):
        correction = self.correction_var.get()
        if correction:
            self.type_var.set(correction)
            self.correction_var.set("")
            messagebox.showinfo("修正已应用", "事件类型已修正为: %s" % correction)

    def select_date(self):
        DatePicker(self.root, self.date_var.get(), lambda d: self.date_var.set(d))

    def set_current_time(self):
        now = datetime.datetime.now()
        if not self.date_locked:
            self.date_var.set(now.strftime("%Y年%m月%d日"))
        self.time_var.set(now.strftime("%H:%M:%S"))

    def check_new_contact(self, event=None):
        contact = self.contact_var.get().strip()
        if contact:
            if contact in self.contacts:
                self.department_var.set(self.contacts[contact])
            else:
                if messagebox.askyesno("新联系人", "'%s'是新联系人，请输入其部门信息。" % contact):
                    self.department_entry.focus()
                else:
                    self.contact_var.set("")

    def on_double_click(self, event):
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        item = self.tree.selection()[0]
        v = self.tree.item(item, "values")
        for var, val in zip([self.date_var, self.time_var, self.contact_var, self.department_var,
                             self.desc_var, self.type_var, self.note_var], v):
            var.set(val)
        self.current_edit_item = item
        for i, e in enumerate(self.events):
            if (e["日期"] == v[0] and e["时间"] == v[1] and e["联系人"] == v[2] and e["事件描述"] == v[4]):
                self.current_edit_index = i
                break
        self.root.after(100, lambda: self.date_entry.focus())

    def add_event(self):
        date, time = self.date_var.get().strip(), self.time_var.get().strip()
        contact, department = self.contact_var.get().strip(), self.department_var.get().strip()
        desc, event_type, note = self.desc_var.get().strip(), self.type_var.get().strip(), self.note_var.get().strip()
        if not all([date, time, contact, department, desc]):
            messagebox.showwarning("输入不完整", "请填写所有必填字段（日期、时间、联系人、部门、事件描述）！")
            return
        if not self.training_mode and event_type not in self.used_types:
            messagebox.showwarning("无效类型", "'%s'不是已使用的类型。" % event_type)
            return
        event = {"日期": date, "时间": time, "联系人": contact, "联系人部门": department,
                 "事件描述": desc, "类型": event_type, "备注": note}
        if self.current_edit_item is not None and self.current_edit_index is not None:
            self.events[self.current_edit_index] = event
            self.current_edit_item, self.current_edit_index = None, None
        else:
            self.events.insert(0, event)
        self.used_types.add(event_type)
        if contact not in self.contacts:
            self.contacts[contact] = department
            self.contact_entry["values"] = list(self.contacts.keys())
        self.save_data()
        self.display_events()
        self.refresh_filter_options()
        self.clear_fields(keep_date=True)
        messagebox.showinfo("成功", "事件已保存！")
        if self.training_mode and len(self.events) >= self.min_events_for_train:
            self.events_added_since_train += 1
            if self.events_added_since_train >= 5:
                self.train_classifier(silent=True)
                self.events_added_since_train = 0

    def clear_fields(self, keep_date=False):
        if not self.date_locked:
            self.date_var.set(datetime.datetime.now().strftime("%Y年%m月%d日"))
        self.set_current_time()
        self.contact_var.set("")
        self.department_var.set("")
        self.desc_var.set("")
        self.note_var.set("")
        if not self.training_mode and self.used_types:
            self.type_var.set(next(iter(self.used_types)))
        else:
            self.type_var.set("")
        self.current_edit_item, self.current_edit_index = None, None
        self.correction_var.set("")

    def display_events(self, events=None):
        for item in self.tree.get_children():
            self.tree.delete(item)
        rows = events if events is not None else self.events
        if not rows and self.events:
            # 筛选结果为空但库里有数据：给出明确提示，避免误以为记录丢失
            self.tree.insert("", tk.END, values=(
                "（该日期暂无记录）", "", "", "", "历史记录请用上方按年/月/日筛选器或下拉框查看", "", ""))
            return
        for e in rows:
            self.tree.insert("", tk.END, values=(e.get("日期", ""), e.get("时间", ""), e.get("联系人", ""),
                                                  e.get("联系人部门", ""), e.get("事件描述", ""),
                                                  e.get("类型", "其他"), e.get("备注", "")))

    def refresh_filter_options(self):
        years = sorted(set(e["日期"][:4] for e in self.events), reverse=True)
        self.year_combo["values"] = ["全部"] + years
        # 补齐月/日下拉选项（原程序有"全部"，重写时曾遗漏导致下拉为空）
        months = ["全部"] + ["%02d" % i for i in range(1, 13)]
        days = ["全部"] + ["%02d" % i for i in range(1, 32)]
        self.month_combo["values"] = months
        self.day_combo["values"] = days
        if self.date_locked and self.locked_year and self.locked_month and self.locked_day:
            self.year_var.set(self.locked_year)
            self.month_var.set(self.locked_month)
            self.day_var.set(self.locked_day)
        else:
            cur = datetime.datetime.now().strftime("%Y年%m月%d日")
            self.year_var.set(cur[:4]); self.month_var.set(cur[5:7]); self.day_var.set(cur[8:10])
        self.filter_type_combo["values"] = ["全部"] + sorted(self.used_types)
        self.filter_events()

    def filter_events(self, event=None):
        year = self.locked_year if self.date_locked else self.year_var.get()
        month = self.locked_month if self.date_locked else self.month_var.get()
        day = self.locked_day if self.date_locked else self.day_var.get()
        etype = self.filter_type_var.get()
        if all(v in ("", "全部") for v in [year, month, day, etype]):
            self.display_events(self.events)
            return
        out = []
        for e in self.events:
            d = e["日期"]
            if ((year in ("", "全部") or year == d[:4]) and
                    (month in ("", "全部") or month == d[5:7]) and
                    (day in ("", "全部") or day == d[8:10]) and
                    (etype in ("", "全部") or etype == e.get("类型", "其他"))):
                out.append(e)
        self.display_events(out)

    def show_today_events(self):
        if self.date_locked:
            return
        # 始终显示今天：今天没有记录就保持空列表，不再自动跳到最近有记录的日期。
        # 想看历史请用筛选器（按年/月/日）或下拉框选择。
        today = datetime.datetime.now().strftime("%Y年%m月%d日")
        self.year_var.set(today[:4]); self.month_var.set(today[5:7]); self.day_var.set(today[8:10])
        self.filter_type_var.set("全部")
        self.filter_events()

    def export_to_excel(self):
        if not self.events:
            messagebox.showwarning("无数据", "没有事件数据可导出！")
            return
        cols = ["日期", "时间", "联系人", "联系人部门", "事件描述", "类型", "备注"]
        default = "工作事件记录_%s.xlsx" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(defaultextension=".xlsx",
                                            filetypes=[("Excel文件", "*.xlsx"), ("所有文件", "*.*")],
                                            initialfile=default)
        if path:
            try:
                rows = [[e.get(c, "") for c in cols] for e in self.events]
                export_xlsx(cols, rows, path)
                messagebox.showinfo("导出成功", "数据已导出到:\n%s" % path)
            except Exception as e:
                messagebox.showerror("导出失败", str(e))

    def refresh_data(self):
        self.load_data()
        self.load_model()
        self.display_events()
        self.refresh_filter_options()
        self.contact_entry["values"] = list(self.contacts.keys())
        messagebox.showinfo("刷新", "数据已刷新！")

    # ---- Tab 焦点 ----
    def setup_tab_order(self):
        self.tab_order = [self.date_entry, self.time_entry, self.contact_entry,
                          self.department_entry, self.desc_entry, self.note_entry]
        self.update_tab_order_type()
        for w in self.tab_order:
            if w:
                w.unbind("<Tab>"); w.unbind("<Shift-Tab>")
                w.bind("<Tab>", self._on_tab_next)
                w.bind("<Shift-Tab>", self._on_tab_prev)

    def update_tab_order_type(self):
        if not hasattr(self, "type_widget"):
            self.type_widget = None
        if not hasattr(self, "tab_order"):
            self.tab_order = []
        if self.type_widget is not None and self.type_widget in self.tab_order:
            self.tab_order.remove(self.type_widget)
        self.type_widget = self.type_entry if self.training_mode else self.type_combobox
        if self.type_widget not in self.tab_order:
            try:
                idx = self.tab_order.index(self.desc_entry)
                self.tab_order.insert(idx + 1, self.type_widget)
            except ValueError:
                self.tab_order.append(self.type_widget)
        self.type_widget.unbind("<Tab>"); self.type_widget.unbind("<Shift-Tab>")
        self.type_widget.bind("<Tab>", self._on_tab_next)
        self.type_widget.bind("<Shift-Tab>", self._on_tab_prev)

    def _on_tab_next(self, event):
        self._move_focus(1)
        return "break"

    def _on_tab_prev(self, event):
        self._move_focus(-1)
        return "break"

    def _move_focus(self, step):
        cur = self.root.focus_get()
        if cur in self.tab_order:
            idx = self.tab_order.index(cur)
            self.tab_order[(idx + step) % len(self.tab_order)].focus_set()
        else:
            self.tab_order[0].focus_set()


if __name__ == "__main__":
    # 单实例：同一时间只允许运行一个窗口。更新重启场景由 updater 内部等待旧进程退出。
    try:
        import updater as _single
        _ok, _why = _single.acquire_single_instance()
        if not _ok:
            _single.focus_existing_window()
            _tmp = tk.Tk()
            _tmp.withdraw()
            messagebox.showinfo("喵时纪程", "喵时纪程已经在运行中，不能同时打开两个。\n已将已打开的窗口切换到前台。")
            _tmp.destroy()
            sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        pass  # 单实例检测失败时保守放行
    root = tk.Tk()
    app = WorkEventRecorder(root)
    root.mainloop()
