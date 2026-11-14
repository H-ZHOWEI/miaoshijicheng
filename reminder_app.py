import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import datetime
import pandas as pd
import os
import re
import string
from tkcalendar import Calendar
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.svm import SVC
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score
import joblib
import numpy as np

# 中文停用词列表（精简版）
STOP_WORDS = set([
    "的", "了", "和", "是", "就", "都", "而", "及", "与", "这", "那", "在", "为", "我", "我们",
    "你们", "他们", "这个", "那个", "这些", "那些", "有", "没有", "不", "很", "非常", "可以",
    "可能", "要", "需要", "进行", "工作", "项目", "问题", "解决", "讨论", "会议", "电话", "邮件"
])


def preprocess_text(text):
    """文本预处理：去除标点、数字、停用词和多余空格"""
    if not isinstance(text, str):
        return ""

    # 移除标点符号
    text = re.sub(f"[{re.escape(string.punctuation)}]", " ", text)
    # 移除数字
    text = re.sub(r"\d+", " ", text)
    # 转换为小写（对中文影响不大，但处理混合文本有用）
    text = text.lower()
    # 分词并移除停用词
    words = [word for word in text.split() if word and word not in STOP_WORDS]
    # 移除单字词（中文中单字词可能重要，但这里主要处理混合文本）
    words = [word for word in words if len(word) > 1]
    return " ".join(words)


class ContactManager:
    def __init__(self, parent, main_app):
        self.parent = parent
        self.main_app = main_app
        self.window = tk.Toplevel(parent)
        self.window.title("联系人管理")
        self.window.geometry("800x600")
        self.window.transient(parent)
        self.window.grab_set()

        # 居中显示
        self.window.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.window.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.window.winfo_height()) // 2
        self.window.geometry(f"+{x}+{y}")

        self.create_widgets()
        self.refresh_contacts()

    def create_widgets(self):
        main_frame = ttk.Frame(self.window, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 搜索框
        search_frame = ttk.Frame(main_frame)
        search_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(search_frame, text="搜索:", style='Accent.TLabel').pack(side=tk.LEFT, padx=(0, 5))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var, width=30, style='Accent.TEntry')
        self.search_entry.pack(side=tk.LEFT, padx=(0, 10))
        self.search_entry.bind('<KeyRelease>', self.search_contacts)

        ttk.Button(search_frame, text="搜索", command=self.search_contacts, style='Accent.TButton').pack(side=tk.LEFT,
                                                                                                         padx=(0, 10))
        ttk.Button(search_frame, text="显示全部", command=self.refresh_contacts, style='Accent.TButton').pack(
            side=tk.LEFT)

        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Button(button_frame, text="添加联系人", command=self.add_contact, style='Accent.TButton').pack(side=tk.LEFT,
                                                                                                           padx=(0, 5))
        ttk.Button(button_frame, text="编辑联系人", command=self.edit_contact, style='Accent.TButton').pack(
            side=tk.LEFT, padx=(0, 5))
        ttk.Button(button_frame, text="删除联系人", command=self.delete_contact, style='Accent.TButton').pack(
            side=tk.LEFT, padx=(0, 5))
        ttk.Button(button_frame, text="刷新", command=self.refresh_contacts, style='Accent.TButton').pack(side=tk.LEFT)

        # 联系人表格
        table_frame = ttk.Frame(main_frame)
        table_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("联系人", "部门")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=20, style='Accent.Treeview')

        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=200, anchor=tk.W)

        # 添加滚动条
        scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)

        # 绑定双击事件
        self.tree.bind("<Double-1>", lambda e: self.edit_contact())

    def refresh_contacts(self):
        """刷新联系人列表"""
        for item in self.tree.get_children():
            self.tree.delete(item)

        for contact, department in self.main_app.contacts.items():
            self.tree.insert("", tk.END, values=(contact, department))

    def search_contacts(self, event=None):
        """搜索联系人"""
        search_term = self.search_var.get().strip().lower()

        for item in self.tree.get_children():
            self.tree.delete(item)

        for contact, department in self.main_app.contacts.items():
            if (search_term in contact.lower() or
                    search_term in department.lower() or
                    not search_term):
                self.tree.insert("", tk.END, values=(contact, department))

    def add_contact(self):
        """添加新联系人"""
        self.open_contact_dialog()

    def edit_contact(self):
        """编辑选中的联系人"""
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择一个联系人！")
            return

        item = selected[0]
        values = self.tree.item(item, "values")
        old_contact, old_department = values[0], values[1]

        self.open_contact_dialog(old_contact, old_department)

    def open_contact_dialog(self, contact="", department=""):
        """打开联系人编辑对话框"""
        dialog = tk.Toplevel(self.window)
        dialog.title("编辑联系人" if contact else "添加联系人")
        dialog.geometry("400x200")
        dialog.transient(self.window)
        dialog.grab_set()

        # 居中显示
        dialog.update_idletasks()
        x = self.window.winfo_x() + (self.window.winfo_width() - dialog.winfo_width()) // 2
        y = self.window.winfo_y() + (self.window.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{x}+{y}")

        main_frame = ttk.Frame(dialog, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 联系人姓名
        ttk.Label(main_frame, text="联系人姓名:", style='Accent.TLabel').grid(row=0, column=0, sticky=tk.W, pady=5)
        contact_var = tk.StringVar(value=contact)
        contact_entry = ttk.Entry(main_frame, textvariable=contact_var, width=30, style='Accent.TEntry')
        contact_entry.grid(row=0, column=1, sticky=tk.W, pady=5, padx=(10, 0))

        # 部门
        ttk.Label(main_frame, text="部门:", style='Accent.TLabel').grid(row=1, column=0, sticky=tk.W, pady=5)
        department_var = tk.StringVar(value=department)
        department_entry = ttk.Entry(main_frame, textvariable=department_var, width=30, style='Accent.TEntry')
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

            # 如果是编辑模式（contact 非空）
            if contact:
                if contact == new_contact:
                    # 姓名未变：仅更新部门
                    self.main_app.contacts[contact] = new_department
                    # 同步更新已有事件中的部门信息
                    for event in self.main_app.events:
                        if event["联系人"] == contact:
                            event["联系人部门"] = new_department
                    self.main_app.save_data()
                    messagebox.showinfo("成功", f"联系人 '{contact}' 的部门已更新为 '{new_department}'！")
                else:
                    # 姓名改变：检查新姓名是否已存在
                    if new_contact in self.main_app.contacts:
                        messagebox.showwarning("警告", f"联系人 '{new_contact}' 已存在！")
                        return
                    # 删除旧联系人，添加新联系人
                    del self.main_app.contacts[contact]
                    self.main_app.contacts[new_contact] = new_department
                    # 更新事件记录中的联系人信息
                    for event in self.main_app.events:
                        if event["联系人"] == contact:
                            event["联系人"] = new_contact
                            event["联系人部门"] = new_department
                    self.main_app.save_data()
                    messagebox.showinfo("成功", f"联系人 '{contact}' 已更新为 '{new_contact}'！")
            else:
                # 添加新联系人
                if new_contact in self.main_app.contacts:
                    messagebox.showwarning("警告", f"联系人 '{new_contact}' 已存在！")
                    return
                self.main_app.contacts[new_contact] = new_department
                self.main_app.save_data()
                messagebox.showinfo("成功", f"联系人 '{new_contact}' 已添加！")

            # 更新主界面的联系人下拉框
            self.main_app.contact_entry['values'] = list(self.main_app.contacts.keys())

            dialog.destroy()
            self.refresh_contacts()

        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=2, column=0, columnspan=2, pady=20)

        ttk.Button(button_frame, text="保存", command=save_contact, style='Accent.TButton').pack(side=tk.LEFT,
                                                                                                 padx=(0, 10))
        ttk.Button(button_frame, text="取消", command=dialog.destroy, style='Accent.TButton').pack(side=tk.LEFT)

        # 让联系人输入框获得焦点
        if not contact:
            contact_entry.focus()
        else:
            department_entry.focus()

    def delete_contact(self):
        """删除选中的联系人"""
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择一个联系人！")
            return

        item = selected[0]
        values = self.tree.item(item, "values")
        contact, department = values[0], values[1]

        # 检查联系人是否在事件中使用
        used_in_events = any(event["联系人"] == contact for event in self.main_app.events)

        if used_in_events:
            messagebox.showwarning("警告",
                                   f"联系人 '{contact}' 在事件记录中使用中，无法删除！\n\n"
                                   f"请先修改或删除相关事件记录。")
            return

        result = messagebox.askyesno("确认删除",
                                     f"确定要删除联系人 '{contact}' 吗？\n部门: {department}")

        if result:
            del self.main_app.contacts[contact]
            self.main_app.save_data()

            # 更新主界面的联系人下拉框
            self.main_app.contact_entry['values'] = list(self.main_app.contacts.keys())

            messagebox.showinfo("成功", f"联系人 '{contact}' 已删除！")
            self.refresh_contacts()


class WorkEventRecorder:
    def __init__(self, root):
        self.root = root
        self.root.title("喵时纪程 - 工作事件记录")
        self.root.geometry("1000x750")

        try:
            self.root.iconbitmap("application-note.ico")
        except:
            pass

        self.data_file = "work_events.csv"
        self.contacts_file = "contacts_departments.csv"
        self.model_file = "event_classifier.model"
        self.events = []
        self.contacts = {}
        self.current_edit_item = None
        self.current_edit_index = None

        # 初始化时获取当前日期，并设置12小时更新间隔
        self.last_date_update = datetime.datetime.now()
        self.current_date = self.last_date_update.strftime("%Y年%m月%d日")

        # 锁定面板相关变量
        self.date_locked = False
        self.locked_date = None
        self.locked_year = None
        self.locked_month = None
        self.locked_day = None

        self.used_types = set()
        self.training_mode = False  # 默认关闭训练模式
        self.classifier = None
        self.vectorizer = None

        self.load_model()
        self.load_data()

        self.tab_order = []  # 用于存储焦点顺序的控件列表
        self.type_widget = None  # 当前可见的类型控件（输入框或组合框）
        self.create_widgets()
        self.show_today_events()

        self.events_added_since_train = 0  # 记录自上次训练后添加的事件数
        self.min_events_for_train = 20  # 最小训练所需事件数（从10增加到20）
        self.min_events_for_svm = 50  # 使用SVM所需的最小事件数

        # 启动定期检查日期更新的定时器
        self.check_date_update()

    def check_date_update(self):
        """检查是否需要更新日期（每分钟检查一次）"""
        now = datetime.datetime.now()
        if (now - self.last_date_update).total_seconds() >= 43200:  # 12小时=43200秒
            if not self.date_locked:  # 只有日期未锁定时才更新
                self.current_date = now.strftime("%Y年%m月%d日")
                self.date_var.set(self.current_date)
                self.last_date_update = now
                # 更新筛选条件为今天
                self.year_var.set(self.current_date[:4])
                self.month_var.set(self.current_date[5:7])
                self.day_var.set(self.current_date[8:10])

        # 继续定时检查
        self.root.after(60000, self.check_date_update)  # 每分钟检查一次

    def load_model(self):
        """加载预训练的分类模型"""
        if os.path.exists(self.model_file):
            try:
                model_data = joblib.load(self.model_file)
                self.classifier = model_data['classifier']
                self.vectorizer = model_data['vectorizer']
            except:
                self.classifier = None
                self.vectorizer = None
        else:
            self.classifier = None
            self.vectorizer = None

    def save_model(self):
        """保存分类模型"""
        if self.classifier and self.vectorizer:
            model_data = {
                'classifier': self.classifier,
                'vectorizer': self.vectorizer
            }
            joblib.dump(model_data, self.model_file)

    def load_data(self):
        if os.path.exists(self.data_file):
            try:
                df = pd.read_csv(self.data_file, encoding='utf-8')
                # 处理空值和类型转换
                df['类型'] = df['类型'].fillna('其他').astype(str)
                df['datetime'] = pd.to_datetime(df['日期'] + ' ' + df['时间'], format='%Y年%m月%d日 %H:%M:%S')
                df = df.sort_values('datetime', ascending=False).drop('datetime', axis=1)
                self.events = df.to_dict('records')

                self.used_types = set()
                for event in self.events:
                    event_type = event.get('类型', '其他')
                    self.used_types.add(str(event_type) if event_type is not None else '其他')
            except Exception as e:
                print(f"加载数据时出错: {e}")
                self.events = []
                self.used_types = set()

        if os.path.exists(self.contacts_file):
            try:
                df = pd.read_csv(self.contacts_file, encoding='utf-8')
                self.contacts = dict(zip(df['联系人'], df['部门']))
            except Exception as e:
                print(f"加载联系人时出错: {e}")
                self.contacts = {}

    def save_data(self):
        # 保存事件数据
        if self.events:
            df = pd.DataFrame(self.events)
            # 保存时确保顺序正确
            df['datetime'] = pd.to_datetime(df['日期'] + ' ' + df['时间'], format='%Y年%m月%d日 %H:%M:%S')
            df = df.sort_values('datetime', ascending=False).drop('datetime', axis=1)
            df.to_csv(self.data_file, index=False, encoding='utf-8')

        # 保存联系人数据
        if self.contacts:
            df = pd.DataFrame({
                '联系人': list(self.contacts.keys()),
                '部门': list(self.contacts.values())
            })
            df.to_csv(self.contacts_file, index=False, encoding='utf-8')

    def create_widgets(self):
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)

        title_frame = ttk.Frame(main_frame)
        title_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(title_frame, text="喵时纪程 - 工作事件记录",
                  font=('Microsoft YaHei', 16, 'bold'), foreground='#2c3e50').pack()

        # 锁定面板控制区域
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill=tk.X, pady=(0, 5))

        self.lock_var = tk.BooleanVar(value=self.date_locked)
        lock_check = ttk.Checkbutton(
            control_frame,
            text="锁定面板（保持当前日期筛选）",
            variable=self.lock_var,
            command=self.toggle_date_lock,
            style='Accent.TCheckbutton'
        )
        lock_check.pack(side=tk.LEFT, padx=(0, 10))

        # 手动刷新日期按钮
        ttk.Button(control_frame, text="刷新到今天", command=self.refresh_to_today,
                   style='Accent.TButton').pack(side=tk.LEFT, padx=(0, 10))

        # 联系人管理按钮
        ttk.Button(control_frame, text="联系人管理", command=self.open_contact_manager,
                   style='Accent.TButton').pack(side=tk.LEFT, padx=(0, 10))

        # 模型评估按钮
        ttk.Button(control_frame, text="评估模型", command=self.evaluate_model,
                   style='Accent.TButton').pack(side=tk.RIGHT, padx=5)

        input_frame = ttk.LabelFrame(main_frame, text="新增事件", padding="10")
        input_frame.pack(fill=tk.X, pady=5)

        self.training_mode_var = tk.BooleanVar(value=self.training_mode)
        training_check = ttk.Checkbutton(
            input_frame,
            text="训练模式",
            variable=self.training_mode_var,
            command=self.toggle_training_mode,
            style='Accent.TCheckbutton'
        )
        training_check.grid(row=0, column=3, sticky=tk.E, padx=5)

        # 日期
        ttk.Label(input_frame, text="日期:", style='Accent.TLabel').grid(row=0, column=0, sticky=tk.W)
        self.date_var = tk.StringVar()
        self.date_var.set(self.current_date)
        self.date_entry = ttk.Entry(input_frame, textvariable=self.date_var, width=15, style='Accent.TEntry')
        self.date_entry.grid(row=0, column=1, sticky=tk.W)
        ttk.Button(input_frame, text="选择日期", command=self.select_date, style='Accent.TButton').grid(row=0, column=2,
                                                                                                        padx=5)

        # 时间
        ttk.Label(input_frame, text="时间:", style='Accent.TLabel').grid(row=1, column=0, sticky=tk.W)
        self.time_var = tk.StringVar()
        self.time_var.set(datetime.datetime.now().strftime("%H:%M:%S"))
        self.time_entry = ttk.Entry(input_frame, textvariable=self.time_var, width=15, style='Accent.TEntry')
        self.time_entry.grid(row=1, column=1, sticky=tk.W)
        ttk.Button(input_frame, text="当前时间", command=self.set_current_time, style='Accent.TButton').grid(row=1,
                                                                                                             column=2,
                                                                                                             padx=5)

        # 联系人
        ttk.Label(input_frame, text="联系人:", style='Accent.TLabel').grid(row=2, column=0, sticky=tk.W)
        self.contact_var = tk.StringVar()
        self.contact_entry = ttk.Combobox(input_frame, textvariable=self.contact_var, width=15,
                                          style='Accent.TCombobox')
        self.contact_entry['values'] = list(self.contacts.keys())
        self.contact_entry.grid(row=2, column=1, sticky=tk.W)
        self.contact_entry.bind('<FocusOut>', self.check_new_contact)
        self.contact_entry.bind('<KeyRelease>', self.update_time_on_input)

        # 联系人部门
        ttk.Label(input_frame, text="联系人部门:", style='Accent.TLabel').grid(row=3, column=0, sticky=tk.W)
        self.department_var = tk.StringVar()
        self.department_entry = ttk.Entry(input_frame, textvariable=self.department_var, width=20,
                                          style='Accent.TEntry')
        self.department_entry.grid(row=3, column=1, sticky=tk.W)

        # 事件描述
        ttk.Label(input_frame, text="事件描述:", style='Accent.TLabel').grid(row=4, column=0, sticky=tk.W)
        self.desc_var = tk.StringVar()
        self.desc_entry = ttk.Entry(input_frame, textvariable=self.desc_var, width=50, style='Accent.TEntry')
        self.desc_entry.grid(row=4, column=1, columnspan=3, sticky=tk.W)
        self.desc_entry.bind('<KeyRelease>', self.update_time_on_input)

        # 事件类型
        self.type_frame = ttk.Frame(input_frame)
        self.type_frame.grid(row=5, column=1, sticky=tk.W)

        ttk.Label(input_frame, text="事件类型:", style='Accent.TLabel').grid(row=5, column=0, sticky=tk.W)
        self.type_var = tk.StringVar()

        # 创建两个控件但不立即显示
        self.type_entry = ttk.Entry(self.type_frame, textvariable=self.type_var, width=15, style='Accent.TEntry')
        self.type_combobox = ttk.Combobox(self.type_frame, textvariable=self.type_var, width=15,
                                          style='Accent.TCombobox')

        # 根据初始训练模式状态设置当前控件
        self.current_type_widget = self.type_combobox  # 默认使用组合框
        self.type_combobox.pack()
        self.type_combobox.config(state='readonly')

        # 预测修正按钮 - 提前创建但默认隐藏
        self.correction_frame = ttk.Frame(input_frame)
        self.correction_frame.grid(row=7, column=0, columnspan=4, pady=5, sticky=tk.W)
        ttk.Label(self.correction_frame, text="预测修正:", style='Accent.TLabel').pack(side=tk.LEFT)
        self.correction_var = tk.StringVar()
        self.correction_combo = ttk.Combobox(self.correction_frame, textvariable=self.correction_var, width=15,
                                             state="readonly", style='Accent.TCombobox')
        self.correction_combo.pack(side=tk.LEFT, padx=5)
        ttk.Button(self.correction_frame, text="应用修正", command=self.apply_correction,
                   style='Accent.TButton').pack(side=tk.LEFT)
        self.correction_frame.pack_forget()  # 默认隐藏

        # 立即更新类型控件状态
        self.update_type_combobox()

        # 备注
        ttk.Label(input_frame, text="备注:", style='Accent.TLabel').grid(row=6, column=0, sticky=tk.W)
        self.note_var = tk.StringVar()
        self.note_entry = ttk.Entry(input_frame, textvariable=self.note_var, width=50, style='Accent.TEntry')
        self.note_entry.grid(row=6, column=1, columnspan=3, sticky=tk.W)

        # 按钮
        button_frame = ttk.Frame(input_frame)
        button_frame.grid(row=8, column=0, columnspan=4, pady=10)
        ttk.Button(button_frame, text="添加事件", command=self.add_event, style='Accent.TButton').pack(side=tk.LEFT,
                                                                                                       padx=5)
        ttk.Button(button_frame, text="清空", command=self.clear_fields, style='Accent.TButton').pack(side=tk.LEFT,
                                                                                                      padx=5)

        # 数据显示区域
        display_frame = ttk.LabelFrame(main_frame, text="事件记录", padding="10")
        display_frame.pack(fill=tk.BOTH, expand=True, pady=5)

        # 筛选控件
        filter_frame = ttk.Frame(display_frame)
        filter_frame.pack(fill=tk.X, pady=5)

        ttk.Label(filter_frame, text="按年:", style='Accent.TLabel').pack(side=tk.LEFT)
        self.year_var = tk.StringVar()
        self.year_combo = ttk.Combobox(filter_frame, textvariable=self.year_var, width=8, style='Accent.TCombobox')
        self.year_combo.pack(side=tk.LEFT, padx=5)
        self.year_combo.bind('<<ComboboxSelected>>', self.filter_events)

        ttk.Label(filter_frame, text="按月:", style='Accent.TLabel').pack(side=tk.LEFT)
        self.month_var = tk.StringVar()
        self.month_combo = ttk.Combobox(filter_frame, textvariable=self.month_var, width=8, style='Accent.TCombobox')
        self.month_combo.pack(side=tk.LEFT, padx=5)
        self.month_combo.bind('<<ComboboxSelected>>', self.filter_events)

        ttk.Label(filter_frame, text="按日:", style='Accent.TLabel').pack(side=tk.LEFT)
        self.day_var = tk.StringVar()
        self.day_combo = ttk.Combobox(filter_frame, textvariable=self.day_var, width=8, style='Accent.TCombobox')
        self.day_combo.pack(side=tk.LEFT, padx=5)
        self.day_combo.bind('<<ComboboxSelected>>', self.filter_events)

        ttk.Label(filter_frame, text="按类型:", style='Accent.TLabel').pack(side=tk.LEFT, padx=(10, 0))
        self.filter_type_var = tk.StringVar()
        self.filter_type_combo = ttk.Combobox(filter_frame, textvariable=self.filter_type_var,
                                              values=["全部"] + sorted(self.used_types), width=8,
                                              style='Accent.TCombobox')
        self.filter_type_combo.pack(side=tk.LEFT, padx=5)
        self.filter_type_combo.set("全部")
        self.filter_type_combo.bind('<<ComboboxSelected>>', self.filter_events)

        ttk.Button(filter_frame, text="导出Excel", command=self.export_to_excel, style='Accent.TButton').pack(
            side=tk.RIGHT, padx=5)
        ttk.Button(filter_frame, text="刷新", command=self.refresh_data, style='Accent.TButton').pack(side=tk.RIGHT,
                                                                                                      padx=5)
        ttk.Button(filter_frame, text="今日", command=self.show_today_events, style='Accent.TButton').pack(
            side=tk.RIGHT, padx=5)

        # 表格
        columns = ("日期", "时间", "联系人", "联系人部门", "事件描述", "类型", "备注")
        self.tree = ttk.Treeview(display_frame, columns=columns, show="headings", height=15, style='Accent.Treeview')

        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=100, anchor=tk.W)

        self.tree.column("事件描述", width=200)
        self.tree.column("备注", width=150)

        # 添加双击事件绑定
        self.tree.bind("<Double-1>", self.on_double_click)

        scrollbar = ttk.Scrollbar(display_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)

        # 初始化数据
        self.refresh_filter_options()
        self.display_events()

        # 添加自定义样式
        self.style = ttk.Style()
        self.style.theme_use('clam')
        self.style.configure('Accent.TLabel', foreground='#2c3e50', font=('Microsoft YaHei', 10))
        self.style.configure('Accent.TButton', foreground='white', background='#3498db')
        self.style.map('Accent.TButton', background=[('active', '#2980b9')])
        self.style.configure('Accent.TEntry', fieldbackground='white')
        self.style.configure('Accent.TCombobox', fieldbackground='white')
        self.style.configure('Accent.Treeview', background='white', foreground='black', rowheight=25)
        self.style.configure('Accent.TCheckbutton', font=('Microsoft YaHei', 10))

        self.setup_tab_order()

    def open_contact_manager(self):
        """打开联系人管理窗口"""
        ContactManager(self.root, self)

    def toggle_date_lock(self):
        """切换日期锁定状态"""
        self.date_locked = self.lock_var.get()
        if self.date_locked:
            # 锁定日期时保存当前筛选条件
            self.locked_date = self.date_var.get()
            self.locked_year = self.year_var.get()
            self.locked_month = self.month_var.get()
            self.locked_day = self.day_var.get()
        else:
            # 解锁时恢复自动更新日期功能
            self.locked_date = None
            # 如果当前显示的是锁定时的日期，则刷新到当天
            if self.date_var.get() != datetime.datetime.now().strftime("%Y年%m月%d日"):
                self.refresh_to_today()

    def refresh_to_today(self):
        """刷新到今天"""
        self.date_locked = False
        self.lock_var.set(False)
        self.current_date = datetime.datetime.now().strftime("%Y年%m月%d日")
        self.date_var.set(self.current_date)
        self.last_date_update = datetime.datetime.now()

        # 更新筛选条件为今天
        self.year_var.set(self.current_date[:4])
        self.month_var.set(self.current_date[5:7])
        self.day_var.set(self.current_date[8:10])

        self.filter_events()

    def toggle_training_mode(self):
        """切换训练模式状态"""
        self.training_mode = self.training_mode_var.get()
        self.update_type_combobox()
        self.update_tab_order_type()

        if self.training_mode:
            messagebox.showinfo("训练模式", "现在处于训练模式，您可以输入任意事件类型。\n软件将学习您的标注方式。")
        else:
            if len(self.used_types) < 2:
                messagebox.showwarning("自动模式",
                                       "自动模式下需要至少2种不同类型的事件才能进行预测。\n请先在训练模式下添加一些带类型的事件。")
            else:
                if len([e for e in self.events if '类型' in e and e['类型'].strip()]) >= self.min_events_for_train:
                    success = self.train_classifier()
                    if success:
                        messagebox.showinfo("自动模式", "现在处于自动模式，软件将自动为事件分类。")
                    else:
                        messagebox.showwarning("自动模式", "训练数据不足，无法启用自动分类。\n请添加更多标注数据。")
                else:
                    messagebox.showwarning("自动模式", "训练数据不足，无法启用自动分类。\n请添加更多标注数据。")

    def update_type_combobox(self):
        """更新类型输入框的状态"""
        # 先隐藏当前控件
        if hasattr(self, 'current_type_widget'):
            self.current_type_widget.pack_forget()

        if self.training_mode:
            # 训练模式 - 使用输入框
            self.type_entry.pack()
            self.current_type_widget = self.type_entry
            self.type_entry.config(state='normal')
            # 隐藏修正面板
            self.correction_frame.pack_forget()
        else:
            # 自动模式 - 使用组合框
            self.type_combobox['values'] = sorted(self.used_types) if self.used_types else ["其他"]
            if not self.used_types:
                self.used_types.add("其他")
                self.type_combobox['values'] = ["其他"]

            # 确保当前值在可用值中
            current_type = self.type_var.get()
            if current_type not in self.type_combobox['values']:
                self.type_var.set(next(iter(self.used_types)) if self.used_types else "其他")

            self.type_combobox.pack()
            self.current_type_widget = self.type_combobox
            self.type_combobox.config(state='readonly')

            # 显示修正面板
            self.correction_frame.grid(row=7, column=0, columnspan=4, pady=5, sticky=tk.W)
            self.correction_combo['values'] = sorted(self.used_types)
            self.correction_var.set("")

            self.update_tab_order_type()

    def train_classifier(self):
        """训练分类器模型"""
        if len(self.events) < self.min_events_for_train:
            return False

        self.used_types = set(event.get('类型', '其他') for event in self.events if '类型' in event)
        if len(self.used_types) < 2:
            return False

        try:
            valid_events = [event for event in self.events if '类型' in event and event['类型'].strip()]
            if len(valid_events) < self.min_events_for_train:
                return False

            # 文本预处理
            descriptions = [preprocess_text(event['事件描述']) for event in valid_events]
            types = [event['类型'] for event in valid_events]

            # 添加时间特征（小时）
            hours = [int(event['时间'].split(':')[0]) for event in valid_events]

            # 添加描述长度特征
            desc_lengths = [len(event['事件描述']) for event in valid_events]

            # 特征组合
            combined_features = list(zip(descriptions, hours, desc_lengths))

            # 特征提取
            self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), max_features=2000)
            text_features = self.vectorizer.fit_transform([desc for desc, _, _ in combined_features])

            # 组合所有特征
            numeric_features = np.array([[hour, length] for _, hour, length in combined_features])
            X = np.hstack((text_features.toarray(), numeric_features))

            # 选择模型：数据量足够时使用SVM，否则使用朴素贝叶斯
            if len(valid_events) >= self.min_events_for_svm:
                self.classifier = SVC(kernel='linear', probability=True)
            else:
                self.classifier = MultinomialNB()

            self.classifier.fit(X, types)

            self.save_model()
            return True
        except Exception as e:
            print(f"训练错误: {str(e)}")
            return False

    def predict_event_type(self, description, time_str=None):
        """预测事件类型"""
        if not self.classifier or not self.vectorizer:
            return "其他"

        try:
            # 文本预处理
            processed_desc = preprocess_text(description)

            # 提取时间特征
            hour = datetime.datetime.now().hour
            if time_str:
                try:
                    hour = int(time_str.split(':')[0])
                except:
                    pass

            # 提取描述长度特征
            desc_length = len(description)

            # 特征组合
            features = [(processed_desc, hour, desc_length)]

            # 特征提取
            text_features = self.vectorizer.transform([desc for desc, _, _ in features])
            numeric_features = np.array([[hour, length] for _, hour, length in features])
            X = np.hstack((text_features.toarray(), numeric_features))

            # 预测
            predicted_type = self.classifier.predict(X)[0]
            return predicted_type
        except Exception as e:
            print(f"预测错误: {str(e)}")
            return "其他"

    def update_time_on_input(self, event=None):
        """当用户在联系人或事件描述字段输入时，自动更新时间为当前时间"""
        if self.current_edit_item is None and (self.contact_var.get().strip() or self.desc_var.get().strip()):
            self.set_current_time()

        if not self.training_mode and self.desc_var.get().strip() and len(self.used_types) >= 2:
            if len(self.desc_var.get()) > 5:
                predicted_type = self.predict_event_type(self.desc_var.get(), self.time_var.get())
                self.type_var.set(predicted_type)
                # 更新修正组合框
                self.correction_combo['values'] = sorted(self.used_types)
                self.correction_var.set("")

    def apply_correction(self):
        """应用用户对预测结果的修正"""
        correction = self.correction_var.get()
        if correction:
            self.type_var.set(correction)
            self.correction_var.set("")
            messagebox.showinfo("修正已应用", f"事件类型已修正为: {correction}")

    def select_date(self):
        def set_date():
            try:
                selected_date = cal.selection_get()
                formatted_date = selected_date.strftime("%Y年%m月%d日")
                self.date_var.set(formatted_date)
                top.destroy()
            except Exception as e:
                messagebox.showerror("错误", f"获取日期时出错: {str(e)}")
                top.destroy()

        top = tk.Toplevel(self.root)
        top.title("选择日期")
        top.geometry("300x300")

        current_date = self.date_var.get()
        try:
            date_obj = datetime.datetime.strptime(current_date, "%Y年%m月%d日").date()
            cal = Calendar(top, selectmode='day',
                           year=date_obj.year,
                           month=date_obj.month,
                           day=date_obj.day)
        except (ValueError, AttributeError):
            today = datetime.date.today()
            cal = Calendar(top, selectmode='day',
                           year=today.year,
                           month=today.month,
                           day=today.day)

        cal.pack(pady=10, expand=True, fill='both')
        ttk.Button(top, text="确定", command=set_date).pack(pady=5)

    def set_current_time(self):
        """同时更新日期和时间为当前时间"""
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
                response = messagebox.askyesno("新联系人", f"'{contact}'是新联系人，请输入其部门信息。")
                if response:
                    self.department_entry.focus()
                else:
                    self.contact_var.set("")

    def on_double_click(self, event):
        """双击表格项进行编辑"""
        region = self.tree.identify("region", event.x, event.y)
        if region != "cell":
            return

        item = self.tree.selection()[0]
        values = self.tree.item(item, "values")

        self.date_var.set(values[0])
        self.time_var.set(values[1])
        self.contact_var.set(values[2])
        self.department_var.set(values[3])
        self.desc_var.set(values[4])
        self.type_var.set(values[5])
        self.note_var.set(values[6])

        self.current_edit_item = item
        for i, event in enumerate(self.events):
            if (event["日期"] == values[0] and
                    event["时间"] == values[1] and
                    event["联系人"] == values[2] and
                    event["事件描述"] == values[4]):
                self.current_edit_index = i
                break

        self.root.after(100, lambda: self.date_entry.focus())

    def add_event(self):
        date = self.date_var.get().strip()
        time = self.time_var.get().strip()
        contact = self.contact_var.get().strip()
        department = self.department_var.get().strip()
        desc = self.desc_var.get().strip()
        event_type = self.type_var.get().strip()
        note = self.note_var.get().strip()

        if not all([date, time, contact, department, desc]):
            messagebox.showwarning("输入不完整", "请填写所有必填字段（日期、时间、联系人、部门、事件描述）！")
            return

        if not self.training_mode and event_type not in self.used_types:
            messagebox.showwarning("无效类型",
                                   f"'{event_type}'不是已使用的事件类型。\n请从以下类型中选择: {', '.join(sorted(self.used_types))}")
            return

        event = {
            "日期": date,
            "时间": time,
            "联系人": contact,
            "联系人部门": department,
            "事件描述": desc,
            "类型": event_type,
            "备注": note
        }

        if self.current_edit_item is not None and self.current_edit_index is not None:
            self.events[self.current_edit_index] = event
            self.current_edit_item = None
            self.current_edit_index = None
        else:
            self.events.insert(0, event)

        self.used_types.add(event_type)

        if contact not in self.contacts:
            self.contacts[contact] = department
            self.contact_entry['values'] = list(self.contacts.keys())

        self.save_data()
        self.display_events()
        self.refresh_filter_options()
        self.clear_fields(keep_date=True)

        messagebox.showinfo("成功", "事件已保存！")

        if self.training_mode and len(self.events) >= self.min_events_for_train:
            self.events_added_since_train += 1
            if self.events_added_since_train >= 5:
                self.train_classifier()
                self.events_added_since_train = 0

    def clear_fields(self, keep_date=False):
        if keep_date:
            current_date = datetime.datetime.now().strftime("%Y年%m月%d日")
            if self.date_var.get() != current_date and not self.date_locked:
                self.date_var.set(current_date)
            self.set_current_time()
        else:
            if not self.date_locked:
                self.date_var.set(datetime.datetime.now().strftime("%Y年%m月%d日"))
            self.set_current_time()

        self.contact_var.set("")
        self.department_var.set("")
        self.desc_var.set("")
        self.note_var.set("")

        if not self.training_mode and self.used_types:
            if self.desc_var.get().strip():
                predicted_type = self.predict_event_type(self.desc_var.get())
                self.type_var.set(predicted_type)
            else:
                self.type_var.set(next(iter(self.used_types)) if self.used_types else "其他")
        else:
            self.type_var.set("")

        self.current_edit_item = None
        self.current_edit_index = None
        self.correction_var.set("")

    def display_events(self, events=None):
        for item in self.tree.get_children():
            self.tree.delete(item)

        events_to_display = events if events is not None else self.events

        for event in events_to_display:
            self.tree.insert("", tk.END, values=(
                event["日期"],
                event["时间"],
                event["联系人"],
                event["联系人部门"],
                event["事件描述"],
                event.get("类型", "其他"),
                event["备注"]
            ))

    def refresh_filter_options(self):
        years = sorted(list(set(event["日期"][:4] for event in self.events)), reverse=True)
        self.year_combo['values'] = ["全部"] + years

        months = ["全部"] + [f"{i:02d}" for i in range(1, 13)]
        self.month_combo['values'] = months

        days = ["全部"] + [f"{i:02d}" for i in range(1, 32)]
        self.day_combo['values'] = days

        self.filter_type_combo['values'] = ["全部"] + sorted(self.used_types)

        # 如果日期锁定，恢复锁定时的筛选条件
        if self.date_locked and self.locked_year and self.locked_month and self.locked_day:
            self.year_var.set(self.locked_year)
            self.month_var.set(self.locked_month)
            self.day_var.set(self.locked_day)
        else:
            # 默认筛选当前日期
            current_date = datetime.datetime.now().strftime("%Y年%m月%d日")
            self.year_var.set(current_date[:4])
            self.month_var.set(current_date[5:7])
            self.day_var.set(current_date[8:10])

        self.filter_events()

    def filter_events(self, event=None):
        # 如果日期锁定，使用锁定的筛选条件
        if self.date_locked:
            year = self.locked_year
            month = self.locked_month
            day = self.locked_day
        else:
            year = self.year_var.get()
            month = self.month_var.get()
            day = self.day_var.get()

        event_type = self.filter_type_var.get()

        if year == "全部" and month == "全部" and day == "全部" and event_type == "全部":
            self.display_events(self.events)
            return

        filtered_events = []
        for event_data in self.events:
            event_date = event_data["日期"]
            event_year = event_date[:4]
            event_month = event_date[5:7]
            event_day = event_date[8:10]
            current_type = event_data.get("类型", "其他")

            match_year = (year == "全部") or (year == event_year)
            match_month = (month == "全部") or (month == event_month)
            match_day = (day == "全部") or (day == event_day)
            match_type = (event_type == "全部") or (event_type == current_type)

            if match_year and match_month and match_day and match_type:
                if year != "全部" and month != "全部" and day != "全部":
                    if event_date == f"{year}年{month}月{day}日":
                        filtered_events.append(event_data)
                else:
                    filtered_events.append(event_data)

        self.display_events(filtered_events)

    def show_today_events(self):
        """显示今天的事件"""
        if self.date_locked:
            return

        today = datetime.datetime.now().strftime("%Y年%m月%d日")
        year = today[:4]
        month = today[5:7]
        day = today[8:10]

        self.year_var.set(year)
        self.month_var.set(month)
        self.day_var.set(day)
        self.filter_type_var.set("全部")

        self.filter_events()

    def export_to_excel(self):
        if not self.events:
            messagebox.showwarning("无数据", "没有事件数据可导出！")
            return

        df = pd.DataFrame(self.events)

        default_filename = f"工作事件记录_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        filepath = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel文件", "*.xlsx"), ("所有文件", "*.*")],
            initialfile=default_filename
        )

        if filepath:
            try:
                df.to_excel(filepath, index=False)
                messagebox.showinfo("导出成功", f"数据已成功导出到:\n{filepath}")
            except Exception as e:
                messagebox.showerror("导出失败", f"导出过程中发生错误:\n{str(e)}")

    def refresh_data(self):
        self.load_data()
        self.display_events()
        self.refresh_filter_options()
        self.contact_entry['values'] = list(self.contacts.keys())
        messagebox.showinfo("刷新", "数据已刷新！")

    def evaluate_model(self):
        """评估模型准确率"""
        if not self.classifier or not self.vectorizer:
            messagebox.showinfo("模型评估", "尚未训练模型，无法评估准确率。")
            return

        try:
            valid_events = [event for event in self.events if '类型' in event and event['类型'].strip()]
            if len(valid_events) < 20:
                messagebox.showwarning("评估失败", "需要至少20个标注事件才能评估模型。")
                return

            # 文本预处理
            descriptions = [preprocess_text(event['事件描述']) for event in valid_events]
            types = [event['类型'] for event in valid_events]

            # 添加时间特征（小时）
            hours = [int(event['时间'].split(':')[0]) for event in valid_events]

            # 添加描述长度特征
            desc_lengths = [len(event['事件描述']) for event in valid_events]

            # 特征组合
            combined_features = list(zip(descriptions, hours, desc_lengths))

            # 特征提取
            text_features = self.vectorizer.transform([desc for desc, _, _ in combined_features])
            numeric_features = np.array([[hour, length] for _, hour, length in combined_features])
            X = np.hstack((text_features.toarray(), numeric_features))
            y = types

            # 分割数据集
            X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

            # 在测试集上评估
            y_pred = self.classifier.predict(X_test)
            accuracy = accuracy_score(y_test, y_pred)

            # 显示结果
            messagebox.showinfo("模型评估",
                                f"模型评估结果:\n"
                                f"测试集大小: {len(X_test)}\n"
                                f"准确率: {accuracy * 100:.2f}%\n\n"
                                "提示: 准确率超过85%表示模型表现良好，低于70%建议添加更多标注数据。")

        except Exception as e:
            messagebox.showerror("评估错误", f"模型评估过程中发生错误:\n{str(e)}")

    def setup_tab_order(self):
        """手动设置输入控件的Tab焦点顺序"""
        # 清空并重新构建顺序
        self.tab_order = [
            self.date_entry,
            self.time_entry,
            self.contact_entry,
            self.department_entry,
            self.desc_entry,
            self.note_entry
        ]
        # 将类型控件插入到正确位置（调用 update_tab_order_type 会自动插入）
        self.update_tab_order_type()

        # 为所有基础控件绑定事件（如果未绑定）
        for widget in self.tab_order:
            if widget:
                # 先解绑再绑定，避免重复
                widget.unbind("<Tab>")
                widget.unbind("<Shift-Tab>")
                widget.bind("<Tab>", self._on_tab_next)
                widget.bind("<Shift-Tab>", self._on_tab_prev)

    def update_tab_order_type(self):
        """更新类型控件引用，并替换 tab_order 中的占位"""
        # 确保属性存在
        if not hasattr(self, 'type_widget'):
            self.type_widget = None
        if not hasattr(self, 'tab_order'):
            self.tab_order = []

        # 移除旧的类型控件引用（如果存在且已在列表中）
        if self.type_widget is not None and self.type_widget in self.tab_order:
            self.tab_order.remove(self.type_widget)

        # 获取当前可见的类型控件
        if self.training_mode:
            self.type_widget = self.type_entry
        else:
            self.type_widget = self.type_combobox

        # 插入到合适位置（事件描述之后，备注之前）
        if self.type_widget is not None and self.type_widget not in self.tab_order:
            try:
                desc_index = self.tab_order.index(self.desc_entry)
                self.tab_order.insert(desc_index + 1, self.type_widget)
            except ValueError:
                # 如果 desc_entry 不在 tab_order 中，则追加到末尾
                self.tab_order.append(self.type_widget)

        # 绑定新控件的事件（若尚未绑定）
        if self.type_widget is not None:
            # 先解绑旧事件，再重新绑定，避免重复绑定
            self.type_widget.unbind("<Tab>")
            self.type_widget.unbind("<Shift-Tab>")
            self.type_widget.bind("<Tab>", self._on_tab_next)
            self.type_widget.bind("<Shift-Tab>", self._on_tab_prev)

    def _on_tab_next(self, event):
        """Tab 键处理：移动到下一个焦点控件"""
        self._move_focus(1)
        return "break"  # 阻止默认行为

    def _on_tab_prev(self, event):
        """Shift+Tab 键处理：移动到上一个焦点控件"""
        self._move_focus(-1)
        return "break"

    def _move_focus(self, step):
        """根据当前焦点所在控件，移动焦点到下一个或上一个"""
        current = self.root.focus_get()
        if current in self.tab_order:
            idx = self.tab_order.index(current)
            new_idx = (idx + step) % len(self.tab_order)
            self.tab_order[new_idx].focus_set()
        else:
            # 若焦点不在列表中，则定位到第一个控件
            self.tab_order[0].focus_set()

if __name__ == "__main__":
    root = tk.Tk()
    app = WorkEventRecorder(root)
    root.mainloop()