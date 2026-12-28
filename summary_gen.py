# -*- coding: utf-8 -*-
"""
喵时纪程 - 月末自评「工作陈述」生成器

依据本月每条记录的「事件描述」「备注」归纳出成段的总结，
风格参考人工写法：
    本月重点：跟进产品开发与更改项目（XCP-24022），持续更新过程图、操作指导书等工艺资料。
    OA系统优化：完成品琪、广恒单价新增与变更 8 项；优化《个人计件-广恒》等表单字段及校验规则。
    IT运维：处理电脑蓝屏、死机、花屏等故障；完成打印机换碳带、硒鼓清零等维护。
    行政及其他：完成车牌授权 4 辆、月度采购物品领取；办理员工入职 1 人、离职 4 人。

提供两种版式：
    compact —— 精简版，严格不超过 200 字（考核表字数限制）
    detail  —— 详细版，信息更全，供字数宽裕时使用
纯标准库实现。
"""
import re
from collections import Counter

# 考核类别与叙述板块的对应（叙述分 4 个板块，贴合人工写法）
# key: 重点/改善精益；oa: OA系统运维 + 工资系统；it: 硬件维护 + 软件维护；admin: 行政及其他
KEY_TYPES = {"工艺资料更新"}
OA_TYPES = {
    "OA表单设置", "OA表单维护", "OA流程维护", "OA新增枚举", "OA报表维护",
    "OA文档中心维护", "OA账号维护", "批处理表单", "考勤维护", "OA工资单价维护",
    "电子签名维护",
}
IT_TYPES = {
    "硬件维护", "打印机维护", "新增设备", "网络维护", "云桌面维护", "共享盘维护",
    "邮箱设置", "备份文件", "资料备份", "软件维护", "软件安装", "系统维护",
    "M3设置", "权限",
}
ADMIN_TYPES = {
    "员工入职办理", "员工离职办理", "月度采购", "记录", "开会", "帮忙", "指导",
    "其他", "手机号用错了", "授权", "订餐数据维护",
}

OA_KWS = ("OA", "表单", "流程", "报表", "枚举", "单价", "工资", "考勤")
IT_KWS = (
    "电脑", "打印机", "打印", "鼠标", "键盘", "显示器", "屏幕", "网络", "网线",
    "wifi", "WiFi", "WIFI", "内网", "VPN", "系统", "软件", "微信", "扫描", "邮箱",
    "内存", "主板", "显卡", "硬盘", "电源", "风扇", "电池", "清灰", "蓝屏", "死机",
    "花屏", "黑屏", "开机", "卡顿", "云桌面", "M3", "致信", "电子签名", "看板",
    "门禁", "监控", "固话", "电话", "散热", "重装", "重转",
)

CODE_RE = re.compile(r"[A-Z]{2,5}-\d{4,}")
FORM_RE = re.compile(r"《([^》]{1,24})》")


def _desc(e):
    return (e.get("事件描述") or "").strip()


def _note(e):
    return (e.get("备注") or "").strip()


def _all(e):
    return _desc(e) + " " + _note(e)


def section_of(e):
    """把一条事件归入叙述板块（key/oa/it/admin），依据类型 + 描述内容判定。"""
    t = (e.get("类型") or "").strip()
    tx = _all(e)
    if t in KEY_TYPES:
        return "key"
    if t == "OA新增枚举":
        # 「项目类型 产品更改（XCP-24022）」属于重点项目，其余枚举归 OA
        if CODE_RE.search(_desc(e)) or "项目" in _desc(e):
            return "key"
        return "oa"
    if t == "订餐数据维护":
        return "admin"
    if t == "授权":
        return "admin" if "车牌" in tx else "it"
    if t in OA_TYPES:
        return "oa"
    if t in IT_TYPES:
        return "it"
    if t in ("记录", "帮忙", "指导", "其他", "手机号用错了", "开会"):
        if "培训" in tx and ("OA" in tx or "表单" in tx):
            return "oa"
        if t == "开会":
            return "admin"
        if any(k in tx for k in OA_KWS):
            return "oa"
        if any(k in tx for k in IT_KWS):
            return "it"
        return "admin"
    if t in ADMIN_TYPES:
        return "admin"
    # 未知类型按内容猜测
    if any(k in tx for k in IT_KWS):
        return "it"
    if any(k in tx for k in OA_KWS):
        return "oa"
    return "admin"


def _dedup_add(lst, val):
    if val and val not in lst:
        lst.append(val)


# ---------------------------------------------------------------- 重点板块
def build_key(items):
    clauses = []
    codes = []
    kinds = set()
    for e in items:
        d = _desc(e)
        for c in CODE_RE.findall(d):
            _dedup_add(codes, c)
        if "产品开发" in d:
            kinds.add("开发")
        if "产品更改" in d or "产品变更" in d:
            kinds.add("更改")
    if codes:
        names = "、".join(codes[:3]) + ("等" if len(codes) > 3 else "")
        if kinds == {"开发", "更改"} or not kinds:
            kind_txt = "产品开发与更改"
        elif "开发" in kinds:
            kind_txt = "产品开发"
        else:
            kind_txt = "产品更改"
        clauses.append({
            "text": "跟进%s项目（%s）" % (kind_txt, names),
            "short": "跟进%s项目（%s）" % (kind_txt, codes[0] + ("等" if len(codes) > 1 else "")),
            "priority": 93,
        })

    doc_items = [e for e in items
                 if (e.get("类型") or "") == "工艺资料更新"
                 or any(k in _all(e) for k in ("过程图", "操作指导书", "作业指导书", "过程卡"))]
    if doc_items:
        n = len(doc_items)
        counts = Counter()
        for e in doc_items:
            tx = _all(e)
            hit = False
            if "过程图" in tx:
                counts["过程图"] += 1
                hit = True
            if "操作指导书" in tx or "作业指导书" in tx:
                counts["操作指导书"] += 1
                hit = True
            if "过程卡" in tx:
                counts["过程卡"] += 1
                hit = True
            if not hit:
                counts["工艺资料"] += 1
        parts = [k for k in ("过程图", "过程卡", "操作指导书", "工艺资料") if counts.get(k)]
        if len(parts) == 1 and parts[0] == "工艺资料":
            detail = "持续更新工艺资料 %d 份" % n
        else:
            detail = "持续更新" + "、".join("%s %d 份" % (k, counts[k]) for k in parts if k != "工艺资料")
        clauses.append({
            "text": detail,
            "short": "更新工艺资料 %d 份" % n,
            "priority": 90,
        })
    return clauses


# ---------------------------------------------------------------- OA / 工资板块
def build_oa(items):
    clauses = []

    # 1) 工资系统单价
    price = [e for e in items if (e.get("类型") or "") == "OA工资单价维护"]
    if price:
        n = len(price)
        add = change = proc = 0
        brands = Counter()
        for e in price:
            d = _desc(e)
            if "工序" in d:
                proc += 1
            if "新增" in d:
                add += 1
            elif any(k in d for k in ("更改", "变更", "修改", "调整", "替换")):
                change += 1
            m = re.match(r"^([\u4e00-\u9fa5]{2}?)(?:新增|更改|变更|修改|调整|临时|批量)", d)
            if m:
                brands[m.group(1)] += 1
            for b in ("广恒", "品琪"):
                if b in d:
                    brands[b] += 1
        brands_txt = "、".join(b for b, _ in brands.most_common(3))
        prefix = brands_txt if brands_txt else ""
        if add and change:
            verb = "单价新增与变更"
        elif add:
            verb = "新增单价"
        elif change:
            verb = "变更单价"
        else:
            verb = "单价维护"
        detail = "完成%s%s %d 项" % (prefix, verb, n)
        if proc:
            detail += "，含新增工序 %d 道" % proc
        clauses.append({
            "text": detail,
            "short": "完成%s%s %d 项" % (prefix, verb, n),
            "priority": 91,
        })

    # 2) OA 表单 / 流程
    form_types = ("OA表单设置", "OA表单维护", "OA流程维护", "批处理表单", "OA账号维护")
    form_items = [e for e in items if (e.get("类型") or "") in form_types]
    if form_items:
        forms = []
        for e in form_items:
            for fm in FORM_RE.findall(_all(e)):
                fm = fm.strip()
                if len(fm) <= 16:
                    _dedup_add(forms, fm)
        shown = "".join("《%s》" % f for f in forms[:2])
        if shown:
            detail = "优化%s等 OA 表单字段、校验规则及业务流程" % shown
            short = "优化%s等 OA 表单" % ("《%s》" % forms[0])
        else:
            detail = "优化 OA 表单字段、校验规则及业务流程"
            short = "优化 OA 表单配置"
        clauses.append({"text": detail, "short": short, "priority": 88})

    rollback = [e for e in items if "回退" in _desc(e)]
    if rollback and form_items:
        clauses.append({
            "text": "处理 OA 表单及流程回退 %d 次" % len(rollback),
            "short": "处理流程回退 %d 次" % len(rollback),
            "priority": 66,
        })

    # 3) 报表、枚举、文档中心、考勤等配套配置
    misc_items = [e for e in items if (e.get("类型") or "") in
                  ("OA报表维护", "OA新增枚举", "OA文档中心维护", "考勤维护", "电子签名维护")]
    if misc_items:
        found = []
        for e in misc_items:
            t = e.get("类型") or ""
            tx = _all(e)
            if t == "OA报表维护" or "报表" in tx:
                _dedup_add(found, "报表查询字段")
            if t == "OA新增枚举":
                _dedup_add(found, "基础数据枚举")
            if t == "OA文档中心维护" or "文档中心" in tx:
                _dedup_add(found, "文档中心")
            if t == "考勤维护":
                _dedup_add(found, "考勤数据")
            if t == "电子签名维护":
                _dedup_add(found, "电子签名")
        if found:
            detail = "完善 OA %s等基础配置" % "、".join(found[:4])
        else:
            detail = "完善 OA 基础配置 %d 项" % len(misc_items)
        clauses.append({
            "text": detail,
            "short": "完善 OA 报表及基础配置",
            "priority": 72,
        })

    # 4) OA 培训
    train_items = [e for e in items if "培训" in _all(e)]
    if train_items:
        clauses.append({
            "text": "开展 OA 系统及常用表单培训 %d 场" % len(train_items),
            "short": "开展 OA 培训 %d 场" % len(train_items),
            "priority": 84,
        })
    return clauses


# ---------------------------------------------------------------- IT 运维板块
def build_it(items):
    clauses = []

    # 1) 电脑故障现象（蓝屏、死机、花屏、无法开机、卡顿等）
    sym_rules = [
        ("蓝屏", ("蓝屏",)),
        ("死机", ("死机",)),
        ("花屏", ("花屏",)),
        ("黑屏", ("黑屏",)),
        ("无法开机", ("无法开机", "开不了机", "不能开机")),
        ("卡顿", ("卡顿", "卡死", "很卡")),
        ("无法使用", ("无法使用", "无法操作", "无法正常使用", "用不了", "不能用")),
    ]
    syms = []
    for e in items:
        tx = _all(e)
        t = e.get("类型") or ""
        if not any(k in tx for k in ("电脑", "主机", "笔记本", "台式")) and t not in ("硬件维护", "系统维护", "软件维护"):
            continue
        if "打印机" in tx and "电脑" not in tx:
            continue
        if "云桌面" in tx:
            continue
        for name, kws in sym_rules:
            if any(k in tx for k in kws):
                _dedup_add(syms, name)
    if syms:
        def _pick(limit):
            picked = [s for s in (n for n, _ in sym_rules) if s in syms][:limit]
            return "处理电脑%s等故障" % "、".join(picked)
        clauses.append({"text": _pick(4), "short": _pick(2), "priority": 96})

    # 2) 打印机维护
    printer_items = [e for e in items
                     if (e.get("类型") or "") == "打印机维护" or "打印机" in _all(e)]
    if printer_items:
        acts = []
        for e in printer_items:
            tx = _all(e)
            for name, kws in [("加粉", ("加粉",)), ("换碳带", ("碳带",)), ("换硒鼓", ("硒鼓",)),
                              ("硒鼓清零", ("清零",)), ("调整进纸", ("进纸", "打歪"))]:
                if any(k in tx for k in kws):
                    _dedup_add(acts, name)
        n = len(printer_items)
        order = ["加粉", "换碳带", "换硒鼓", "硒鼓清零", "调整进纸"]
        acts.sort(key=lambda a: order.index(a) if a in order else 99)
        if acts:
            detail = "完成打印机%s等维护 %d 次" % ("、".join(acts[:4]), n)
            short = "完成打印机%s等维护" % "、".join(acts[:2])
        else:
            detail = "处理打印机故障 %d 次" % n
            short = "处理打印机故障"
        clauses.append({"text": detail, "short": short, "priority": 92})

    # 3) 网络 / WiFi / VPN
    net_items = [e for e in items
                 if any(k in _all(e) for k in ("网络", "网线", "wifi", "WiFi", "WIFI", "内网", "VPN", "断网", "交换机"))]
    if net_items:
        has_line = any("网线" in _all(e) for e in net_items)
        detail = "处理网络及 WiFi、VPN 连接故障 %d 次" % len(net_items)
        if has_line:
            detail += "，完成网线布设"
        short = "处理网络及 WiFi 连接故障"
        if has_line:
            short += "、布设网线"
        clauses.append({"text": detail, "short": short, "priority": 88})

    # 4) 硬件维修 / 升级
    hw_items = [e for e in items if (e.get("类型") or "") in ("硬件维护", "新增设备")]
    acts = []
    hw_order = ["升级内存", "更换硬盘", "维修主板", "更换显卡", "更换主板电池",
                "加装散热风扇", "清灰除尘", "新装电脑", "调配电脑"]
    for e in hw_items:
        tx = _all(e)
        for name, kws in [
            ("升级内存", ("内存",)), ("更换硬盘", ("硬盘",)), ("维修主板", ("主板",)),
            ("更换显卡", ("显卡",)), ("更换主板电池", ("纽扣电池", "电池",)),
            ("加装散热风扇", ("散热", "风扇")), ("清灰除尘", ("清灰",)),
            ("新装电脑", ("新增设备", "安装电脑", "新增电脑")), ("调配电脑", ("收拾", "调配")),
        ]:
            if any(k in tx for k in kws):
                _dedup_add(acts, name)
    acts.sort(key=lambda a: hw_order.index(a) if a in hw_order else 99)
    if hw_items:
        if acts:
            detail = "完成电脑%s等硬件维护" % "、".join(acts[:4])
            short = "完成电脑%s等硬件维护" % "、".join(acts[:2])
        else:
            detail = "完成电脑硬件维护 %d 次" % len(hw_items)
            short = "完成电脑硬件维护"
        clauses.append({"text": detail, "short": short, "priority": 87})

    # 5) 软件 / 系统
    sw_items = [e for e in items if (e.get("类型") or "") in
                ("软件维护", "软件安装", "系统维护", "M3设置", "权限",
                 "邮箱设置", "共享盘维护", "备份文件", "资料备份", "电子签名维护")]
    # 软硬件板块都扫一遍「重装/重转电脑」（这两种写法在数据里都有）
    for e in items:
        tx = _all(e)
        if ("重装" in tx or "重转" in tx) and "电脑" in tx and e not in sw_items:
            sw_items.append(e)
    if sw_items:
        acts = []
        for e in sw_items:
            tx = _all(e)
            if ("重装" in tx or "重转" in tx) and "电脑" in tx:
                _dedup_add(acts, "重装系统")
            if (e.get("类型") or "") in ("软件安装",) or "安装" in tx or "下载" in tx:
                _dedup_add(acts, "软件安装")
            if any(k in tx for k in ("权限", "授权", "致信", "开通")):
                _dedup_add(acts, "软件权限开通")
            if any(k in tx for k in ("M3", "致信登录")):
                _dedup_add(acts, "M3系统登录处理")
            if any(k in tx for k in ("邮箱",)):
                _dedup_add(acts, "邮箱配置")
            if any(k in tx for k in ("共享盘",)):
                _dedup_add(acts, "共享盘维护")
            if any(k in tx for k in ("备份",)):
                _dedup_add(acts, "数据备份")
            if e.get("类型") == "电子签名维护":
                _dedup_add(acts, "电子签名维护")
            if any(k in tx for k in ("WPS", "wps", "微信", "UG", "powermill", "PowerMill", "软件", "卸载")):
                _dedup_add(acts, "软件故障处理")
        n = len(sw_items)
        if acts:
            detail = "完成%s等软件及系统维护 %d 项" % ("、".join(acts[:4]), n)
            short = "完成%s等软件及系统维护" % "、".join(acts[:2])
        else:
            detail = "完成软件及系统维护 %d 项" % n
            short = "完成软件及系统维护"
        clauses.append({"text": detail, "short": short, "priority": 85})

    # 6) 云桌面
    vdi_items = [e for e in items if "云桌面" in _all(e)]
    if vdi_items:
        clauses.append({
            "text": "处理云桌面黑屏、显示异常问题 %d 次" % len(vdi_items),
            "short": "处理云桌面显示异常",
            "priority": 78,
        })

    # 7) 外设及办公设备（键盘鼠标、扫描、固话、电子看板、门禁）
    per_items = []
    for e in items:
        tx = _all(e)
        if "打印机" in tx:
            continue
        if any(k in tx for k in ("键盘", "鼠标", "扫描", "固话", "水晶头", "电子看板", "门禁", "显示器")):
            per_items.append(e)
    if per_items:
        syms = []
        for e in per_items:
            tx = _all(e)
            if "键盘" in tx or "鼠标" in tx:
                _dedup_add(syms, "键盘鼠标")
            if "扫描" in tx:
                _dedup_add(syms, "扫描")
            if "固话" in tx or "水晶头" in tx or "电话" in tx:
                _dedup_add(syms, "固话")
            if "电子看板" in tx or "看板" in tx:
                _dedup_add(syms, "电子看板")
            if "门禁" in tx:
                _dedup_add(syms, "门禁")
            if "显示器" in tx:
                _dedup_add(syms, "显示器")
        if syms:
            detail = "解决%s等外设及办公设备问题" % "、".join(syms[:4])
            short = "解决%s等外设及办公设备问题" % "、".join(syms[:2])
        else:
            detail = "解决外设及办公设备问题 %d 次" % len(per_items)
            short = "解决外设及办公设备问题"
        clauses.append({"text": detail, "short": short, "priority": 80})
    return clauses


# ---------------------------------------------------------------- 行政及其他板块
def build_admin(items):
    clauses = []

    plate = [e for e in items if "车牌" in _all(e)]
    if plate:
        clauses.append({
            "text": "完成车牌授权 %d 辆" % len(plate),
            "short": "完成 %d 辆车牌授权" % len(plate),
            "priority": 90,
        })

    hire = [e for e in items if (e.get("类型") or "") == "员工入职办理"]
    leave = [e for e in items if (e.get("类型") or "") == "员工离职办理"]
    meal_role = [e for e in items if "报餐角色" in _all(e)]
    if hire or leave or meal_role:
        # 入职记录里通常本身就写着"创建报餐角色"，不重复计一遍；单独存在的才提出
        extra_role = [e for e in meal_role if e not in hire]
        bits_d, bits_s = [], []
        if hire:
            bits_d.append("入职 %d 人" % len(hire))
        if leave:
            bits_d.append("离职 %d 人" % len(leave))
        if bits_d:
            detail = "办理员工%s" % "、".join(bits_d)
            short = "办理入离职手续 %d 人" % (len(hire) + len(leave))
            if extra_role:
                detail += "，创建报餐角色 %d 个" % len(extra_role)
        else:
            detail = "创建报餐角色 %d 个" % len(extra_role)
            short = "创建报餐角色 %d 个" % len(extra_role)
        clauses.append({"text": detail, "short": short, "priority": 89})

    canteen = [e for e in items if (e.get("类型") or "") == "订餐数据维护"]
    if canteen:
        clauses.append({
            "text": "完成订餐数据维护 %d 项" % len(canteen),
            "short": "完成订餐数据维护",
            "priority": 78,
        })

    purchase = [e for e in items if (e.get("类型") or "") == "月度采购"]
    if purchase:
        clauses.append({
            "text": "完成月度采购物品领取",
            "short": "完成月度采购",
            "priority": 76,
        })

    meetings = [e for e in items if (e.get("类型") or "") == "开会"]
    if meetings:
        names = []
        for e in meetings:
            for fm in FORM_RE.findall(_desc(e)):
                _dedup_add(names, "《%s》" % fm)
        if names:
            detail = "参加%s等会议培训 %d 场" % ("".join(names[:2]), len(meetings))
            short = "参加%s等会议培训" % names[0]
        else:
            detail = "参加各类会议培训 %d 场" % len(meetings)
            short = "参加各类会议培训"
        clauses.append({"text": detail, "short": short, "priority": 68})

    # 其余零散行政事务：按关键词归并成可读短语
    misc = [e for e in items if (e.get("类型") or "") in
            ("记录", "帮忙", "指导", "其他", "手机号用错了")]
    handled_ids = set()
    for lst in (plate, canteen, purchase, meetings, meal_role):
        for e in lst:
            handled_ids.add(id(e))
    found = []
    for e in misc:
        if id(e) in handled_ids:
            continue
        tx = _all(e)
        hit = None
        for kws, ph in [
            (("消防", "演练"), "消防演练资料整理"), (("体检",), "协助公司体检"),
            (("未完结", "流程"), "未完结流程整理导出"), (("图片", "打包"), "资料整理归档"),
            (("键盘",), "IT 物资整理"), (("盘点",), "物资盘点"), (("培训",), "培训资料准备"),
            (("导出", "报表"), "数据导出"),
        ]:
            if all(k in tx for k in kws):
                hit = ph
                break
        if hit:
            _dedup_add(found, hit)
    if found:
        clauses.append({
            "text": "协助完成%s" % "、".join(found[:3]),
            "short": "协助完成%s" % found[0],
            "priority": 72,
        })
    elif len(misc) >= 2:
        clauses.append({
            "text": "完成日常协助及临时事务 %d 项" % len(misc),
            "short": "完成日常协助事务",
            "priority": 64,
        })
    return clauses


# ---------------------------------------------------------------- 成文
SECTION_TITLES = [
    ("key", "本月重点"),
    ("oa", "OA系统优化"),
    ("it", "IT运维"),
    ("admin", "行政及其他"),
]


def _build_groups(items):
    buckets = {"key": [], "oa": [], "it": [], "admin": []}
    for e in items:
        buckets[section_of(e)].append(e)
    builders = {"key": build_key, "oa": build_oa, "it": build_it, "admin": build_admin}
    groups = []
    for key, title in SECTION_TITLES:
        clauses = builders[key](buckets[key])
        groups.append((title, clauses))
    return groups


def _render(groups, mode):
    paragraphs = []
    for title, clauses in groups:
        if not clauses:
            continue
        field = "text" if mode == "detail" else "short"
        body = "；".join(c[field] for c in clauses if c.get(field))
        if body:
            paragraphs.append("%s：%s。" % (title, body))
    return "\n\n".join(paragraphs)


# 精简版每个板块最多保留的条数，避免某一板块（尤其 IT 运维）把字数吃光
COMPACT_CAP = {"本月重点": 2, "OA系统优化": 3, "IT运维": 4, "行政及其他": 3}


def build_summary(year, month, items, mode="compact", limit=200):
    """根据本月事件列表生成工作陈述。

    items: 当月事件 dict 列表（字段：日期/时间/类型/事件描述/备注...）
    mode:  'compact' 精简版（≤limit 字） | 'detail' 详细版
    """
    if not items:
        return "本月暂无工作记录。"
    groups = _build_groups(items)

    if mode == "detail":
        text = _render(groups, "detail")
        if not text:
            return "本月暂无工作记录。"
        return text

    # 精简版：每个板块先按优先级只留前几条，再整体按优先级从低到高删减直到不超过 limit
    for title, clauses in groups:
        cap = COMPACT_CAP.get(title, 3)
        if len(clauses) > cap:
            keep = sorted(clauses, key=lambda c: c.get("priority", 0), reverse=True)[:cap]
            keep_ids = {id(c) for c in keep}
            clauses[:] = [c for c in clauses if id(c) in keep_ids]

    while True:
        text = _render(groups, "compact")
        if len(text) <= limit:
            return text
        candidates = []
        for gi, (title, clauses) in enumerate(groups):
            for ci, c in enumerate(clauses):
                candidates.append((c.get("priority", 0), gi, ci))
        if not candidates:
            return text[:limit]
        min_prio = min(c[0] for c in candidates)
        # 同优先级时优先去掉靠后板块的条目
        _, gi, ci = max([c for c in candidates if c[0] == min_prio], key=lambda c: c[1])
        groups[gi][1].pop(ci)
