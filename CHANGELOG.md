# 更新日志（CHANGELOG）

## v2.0.2 — 2026-12-19

新增自动备份保护（500MB 上限轮换），防止数据被误覆盖/误删。

- 每次保存数据时自动快照到 `备份/自动备份/`（`work_events_YYYYMMDD_HHMMSS.csv` 与 `contacts_...`）
  - 写入前备份当前文件（回退点），写入后再备份新状态；与原内容一致（MD5 相同）则跳过，不刷重复备份
- 备份文件夹总大小上限 **500MB**：每次生成新备份后检查，超出时按修改时间**从最旧开始逐个删除**，直到不超过 500MB；新生成的那份永不删除
- 启动自检：加载后若事件记录为空、且备份目录有可用备份，弹窗询问是否从最新备份一键恢复
- `save_data` 改为**原子写入**（先写 `.tmp` 再 `os.replace`），写入出错不再损坏原数据文件
- 版本：exe 9.37MB，sha256 `b31037b7f3568708e057cce76e661ef580e5faca8381a02dc5e2159cc206156f`

## v2.0.1 — 2026-12-19

修复打开软件看不到记录的问题。

- `show_today_events` / `check_date_update`：今天没有记录时自动回退定位到**最近有记录的日期**（不再空表）
- 补齐年/月/日筛选下拉框选项（含「全部」）
- 版本：exe 9.37MB，sha256 `6a4adc51…`

## v2.0.0 — 2026-12-19

地基重做：轻量、真分词、可更新。

- 去掉 pandas / scikit-learn / scipy / numpy / joblib / tkcalendar 全部第三方依赖，仅用 Python 标准库 + tkinter
  - CSV 读写改用标准库 `csv`；xlsx 导出内置实现（`zipfile` + XML）；日期选择内置纯 tk 日历弹窗
  - 单文件 exe 从 **680MB 降到 9.37MB**（-98.6%）
- 文本分类改为**字符 2+3-gram + 朴素贝叶斯**（`TinyNB`，纯标准库）
  - 旧版中文预处理用 `split()` 按空格分词，中文无空格导致 89% 描述只算 1 个 token、停用词表命中 0 次
  - 新模型约 0.85MB（原 SVC 模型 36MB）；5 折交叉验证 ~80.6%；部门特征以 0.15 低权重加入
  - 「评估模型」改为 **5 折交叉验证**；模型改用 pickle（protocol 4）序列化
- 新增内置版本更新模块 `updater.py`
  - 顶部常驻版本号 +「检查更新」；启动后台静默检查；发现新版用非模态横幅（立即更新 / 跳过此版本 / 稍后再说）
  - 读仓库 `version.json` 清单（多镜像并发、`?_t=` 破缓存、取最高版本）；1 字节 Range 探测 + 最多 5 路分段下载 + 镜像轮换 + MZ/size/SHA256 校验
  - 程序内自替换（旧 exe 改名 `.bak` 再写入新文件，失败还原不退出）；重启剔除 PyInstaller 环境变量、`PYINSTALLER_RESET_ENVIRONMENT=1`；不自动关软件，询问「立即重启 / 稍后重启」
- `喵时纪程.spec` / `build.bat` / `package.bat` 重写：去掉 sklearn/scipy 的 hiddenimports 与 collect_data_files；关闭 UPX 与 strip；排除 pandas/numpy/scipy/sklearn/matplotlib/PIL
- 数据文件统一从 **exe 所在目录** 读写（`app_dir()`）

## v1.0.0 — 2026-11-14

首个版本。

- 事件记录（日期/时间/联系人/联系人部门/事件描述/类型/备注）、自动分类（TF-IDF + 线性核 SVM / 朴素贝叶斯）
- 训练模式 / 自动模式切换、预测修正面板、联系人管理、年月日类型筛选、日期锁定、导出 Excel
- 单文件 exe（680MB）经 GitHub Release 发布
