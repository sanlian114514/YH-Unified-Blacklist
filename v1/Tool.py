# 顺序即展示顺序
CATEGORIES = {
    0:  {"en": "default", "cn": "默认"},
    101: {"en": "ad",      "cn": "营销广告"},
    201: {"en": "massive", "cn": "数量炸群"},
    202: {"en": "ban", "cn": "引诱封群"},
    203: {"en": "panic", "cn": "恐慌炸群"},
    204: {"en": "topic", "cn": "话题炸群"},
    205: {"en": "insult",  "cn": "人身攻击"},
    206: {"en": "bother",  "cn": "骚扰"},
    301: {"en": "scam",    "cn": "诈骗"},
    302: {"en": "porn",    "cn": "色情"},
    303: {"en": "doxing",  "cn": "开盒"},
    304: {"en": "rumor",  "cn": "时政不实信息"},
}

# 反查表：en / cn -> num，一次构建，处处复用
_EN2NUM = {v["en"]: k for k, v in CATEGORIES.items()}
_CN2NUM = {v["cn"]: k for k, v in CATEGORIES.items()}

def to_num(cate):
    if cate is None:
        return None

    # 数字：int 或纯数字字符串
    if type(cate) is int or (isinstance(cate, str) and cate.isdecimal() and len(cate) <= 3):
        n = int(cate)
        return n if n in CATEGORIES else None

    if isinstance(cate, str):
        s = cate.strip()

        # 英文名
        if s in _EN2NUM:
            return _EN2NUM[s]
        # 中文名
        if s in _CN2NUM:
            return _CN2NUM[s]

    return None


def to_en(cate, default=None):
    """任意形态 -> 英文 key"""
    n = to_num(cate)
    return CATEGORIES[n]["en"] if n is not None else default


def to_cn(cate, default="默认", with_num=False):
    """任意形态 -> 中文展示名，默认带编号如 '炸群(5)'"""
    n = to_num(cate)
    if n is None:
        return default
    cn = CATEGORIES[n]["cn"]
    return f"{cn}({n})" if with_num else cn