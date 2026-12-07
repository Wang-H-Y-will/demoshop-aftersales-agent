"""Requested values absent from reviewed catalog must never become facts."""
import re

def declared_gap(query):
    from .knowledge import documents
    # Asking whether a document provides/promises a field is answerable with
    # its explicit limitation. Asking for the missing value is not.
    if re.search(r'(?:已经|是否|有没有|能否|能).*?(?:给出|承诺|推断|编造)|(?:未给出|没有给出)',query):return None
    checks=[
        (r'CPU|处理器.*型号','CAT-002'),(r'保温.*(?:多久|小时)|保温时间','CAT-007'),
        (r'防水(?:等级|标准)','CAT-003'),(r'帆布袋.*(?:尺寸|承重|长宽|厘米)|DS-G004.*(?:尺寸|承重|长宽)','CAT-008'),
        (r'(?:显示器|DS-E004).*(?:分辨率|接口|HDMI)','CAT-004'),
        (r'(?:手机壳|保护壳|DS-G001).*(?:适配|支持哪|哪一代)','CAT-005'),
        (r'(?:键盘|DS-E005).*蓝牙版本','CAT-009'),
        (r'(?:鼠标|DS-E006).*(?:续航|充电.*小时)','CAT-010'),
        (r'(?:台灯|DS-E007).*(?:色温|多少K)','CAT-011'),
        (r'(?:充电线|DS-E008).*(?:功率|多少瓦)','CAT-012'),
        (r'(?:支架|DS-G005).*(?:尺寸|承重|几公斤)','CAT-013'),
        (r'(?:笔袋|DS-G006).*(?:容量|多少支)','CAT-014'),
        (r'(?:收纳盒|DS-G007).*食品.*(?:证书|报告|编号)','CAT-015'),
        (r'(?:擦拭布|DS-G008).*(?:认证|报告|号码)','CAT-016'),
        (r'(?:读卡器|DS-E009).*(?:传输速度|每秒|防水等级|支持哪些手机|手机支持表)','CAT-017'),
        (r'(?:数字键盘|DS-E010).*(?:防水等级|宏功能|软件兼容表)','CAT-018'),
        (r'(?:方格笔记本|DS-G009).*(?:克重|渗墨|检测数据|认证编号)','CAT-019'),
        (r'(?:抽绳收纳袋|DS-G010).*(?:承重|几公斤|尺寸|长宽|食品接触.*报告|耐高温.*数据)','CAT-020'),
    ]
    docs={d['clause_id']:d for d in documents()}
    for pattern,cid in checks:
        if cid in docs and re.search(pattern,query,re.I) and re.search(r'未.*(?:给定|提供)|没有.*承诺|不承诺|不能.*推断|(?:需|须).*核实|未给定',docs[cid]['text']):
            return {'reason':'requested_field_not_provided','source_clause':cid}
    return None
