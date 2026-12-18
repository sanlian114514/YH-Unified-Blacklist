"""
云湖统一黑名单 主程序
"""

import asyncio
from ErisPulse import sdk
from ErisPulse.Core import HttpRequest, client, adapter
from ErisPulse.Core.Event import message, command, notice, Event
logger = sdk.logger

from v1 import To, Ws, Tool, migrate
from json import JSONDecodeError
import time

ADMIN = "867108240"

USER = {}
CATE = {}
TOKENS = {}

_INVALID = object()
class ShowError(Exception):
    def __init__(self, msg, code=400):
        self.msg = msg
        self.code = code
        super().__init__(msg)


# ===========================================
# P1 初始化
# ===========================================
@sdk.lifecycle.on("core.init.complete")
async def ReactToInitEvent(ep):
    global USER,CATE,TOKENS

    # 0. 迁移（只跑一次）
    migrate.migrate_from_v1(sdk, logger)

    # 1. 储存转内存
    data = sdk.storage.get_multi(sdk.storage.keys())
    for key, record in data.items():
        if key=="token":
            TOKENS = record
        elif key.startswith("b:"):
            _add_user(record["user_id"], record["category"], record)
    logger.info("USER,CATE表已加载")

    # 2. 定时清理系统
    # 登记清理线程
    @sdk.Cron.on_trigger
    async def ReactToCron(info):
        label = info["label"]
        if label=="CleanData":
            pass # 清理代码
            yh = adapter.get("yunhu")
            await yh.Send.To(ADMIN, "group").Text("已经调用了清理线程")# 文字可调

    # 发起定时任务
    tasks = sdk.Cron.list_tasks()
    if not any(task.get("label")=="CleanData" and task.get("source")=="Initialize" for task in tasks):
        sdk.Cron.cron(
            expression="0 0 * * 1",
            callback_data={"type": "clean_data"},
            timezone="Asia/Shanghai",
            max_runs=0,
            label="CleanData",
            source="Initialize",
        )
        logger.info("首次创建定时清理任务")
    else:
        logger.info("已有任务，不重复创建")

# ===========================================
# P2 功能区
# ===========================================
# 1. 基础动作
def _get_user(uid):
    return USER.get(uid, None)

def _add_user(uid, cate, record):
    # USER表
    if uid not in USER:
        USER[uid] = {}
    USER[uid][cate] = record

    # CATE表
    if cate not in CATE:
        CATE[cate] = {}
    CATE[cate][uid] = record

def _dlt_user(uid, cate):
    # USER表
    if uid in USER:
        USER[uid].pop(cate, None)
        if not USER[uid]:
            USER.pop(uid, None)

    # CATE表
    if cate in CATE:
        CATE[cate].pop(uid, None)
        if not CATE[cate]:
            CATE.pop(cate, None)


# 2. 添加黑名单
async def do_add(uid, reason, operator, cate="default"):
    ret = await To.getUserInfo(uid)
    if not ret.get("data", {}).get("user", {}).get("userId"):
        raise ShowError("请检查uid，该用户不存在")

    record = {
        "user_id": str(uid),
        "user_name": ret["data"]["user"]["nickname"],
        "category": cate,
        "reason": str(reason),
        "operator": str(operator),
        "created_at": time.time()
    }

    sdk.storage.set(f"b:{uid}:{cate}", record)
    _add_user(uid, cate, record)

    return record


# 3. 删除黑名单
async def do_del(uid, cate=None):
    if uid not in USER:
        return None

    if cate==None:
        cates = list(USER[uid].keys())
    else:
        cates = [cate]
    
    for cate in cates:
        sdk.storage.delete(f"b:{uid}:{cate}")
        _dlt_user(uid, cate)


# 小工具
def _to_external(record):
    return {
        "userId": record["user_id"],
        "userName": record["user_name"],
        "category": record["category"],
        "reason": record["reason"],
        "operator": record["operator"],
        "createdAt": record["created_at"],
        "username": record["user_name"], # 兼容旧
        "created_at": record["created_at"], # 兼容旧
    }

def _cate_val(cate, default="default", invalid=None):
    if cate is None:
        return default
    en = Tool.to_en(cate)
    return en if en is not None else invalid

def _cate_cn(cate, default="默认"):
    return Tool.to_cn(cate, default=default)

# ===========================================
# P3 路由
# ===========================================

@sdk.router.app.exception_handler(JSONDecodeError)
async def on_json_error(request, exc: JSONDecodeError):
    logger.error(f"非法Json {request.method} {request.url.path}", exc_info=exc)
    return {"msg": "非法Json", "data": {"error": str(exc)}}, 400

@sdk.router.app.exception_handler(ShowError)
async def on_show_error(request, exc: ShowError):
    return {"msg": exc.msg, "data": {}}, exc.code

@sdk.router.app.exception_handler(Exception)
async def on_any(request, exc: Exception):
    logger.error(f"未捕获异常 {request.method} {request.url.path}", exc_info=exc)
    return JSONResponse({"msg": "错误", "data": {"Exception": str(exc)}}, status_code=500)

v1 = sdk.router.group("v1", prefix="/blacklist")

def auth(request: HttpRequest) -> str:
    token = request.headers.get("Authorization", "").strip()
    if not token:
        raise ShowError("无效的Token", 401)

    botid = TOKENS.get(token)
    if not botid:
        raise ShowError("无效的Token", 401)

    return botid

def _is_admin(gid):
    if isinstance(ADMIN, str):
        return gid==ADMIN
    else:
        return gid in ADMIN

    
# =============== Add ===============
async def weadd(uid, reason, category, operator):
    cate = _cate_val(category)
    if not cate:
        raise ShowError("category参数错误")

    if cate in USER.get(uid, {}):
        raise ShowError("该用户已在此类别黑名单中")
    
    record = await do_add(uid, reason, operator, cate)

    await Ws.manager.broadcast({
        "event": "new_blacklist",
        "data": _to_external(record)
    })
    return record


@v1.post("/add")
async def handle_add(request: HttpRequest):
    botid = auth(request)
    body = await request.json()
    if any(p not in body for p in ["userId", "reason"]):
        raise ShowError("缺少参数")

    uid = str(body["userId"])
    record = await weadd(
        uid=uid, 
        reason=body.get("reason"), 
        category=body.get("category"), 
        operator = body.get("operator") or botid
    )

    await adapter.get("yunhu").Send.To(ADMIN, "group").Markdown(
        f"#### **{record['user_name']}**(`{uid}`)被加入" # 无换行
        f"{_cate_cn(record['category'])}黑名单\n"
        f"原因：`{record['reason']}`  \n"
        f"操作人：**{record['operator']}**"
    )
    return {"msg": "success", "data": {}}

@command(
    "添加黑名单",
    args="<uid:str> <reason:str> [cate:str=默认]"
)
async def handle_add_yunhu(ep:Event, uid:str, reason:str, cate:str="默认"):
    logger.debug(f"{uid},{reason},{cate}")

    raw = ep.get_raw()["event"]
    if not _is_admin(ep.get_group_id()) or raw['sender'].get("senderUserLevel")=="member":
        await ep.reply("无权限使用本指令")
        return

    try:
        record = await weadd(uid, reason, cate, ep.get_user_id())
        await ep.reply(f"操作成功，加入{_cate_cn(record['category'])}黑名单")
    except ShowError as e:
        await ep.reply(f"{e.msg}，操作失败")
    


# =============== Del ===============
async def wedel(uid, reason, category, operator):
    if uid not in USER:
        raise ShowError("用户不在黑名单中")

    cate = _cate_val(category, None, invalid=_INVALID)
    if cate is _INVALID:
        raise ShowError("category参数错误")
    # 到这里，cate仅可能为str/None

    records = list(USER[uid].values())

    await do_del(uid, cate)

    for record in records:
        external = _to_external(record)
        external["reason"] = reason
        external["operator"] = operator
        external["deleteAt"] = time.time()

        name = record['user_name']
        await Ws.manager.broadcast({
            "event": "del_blacklist",
            "data": external
        })

    return {
        "user_id": uid,
        "user_name": name,
        "category": cate, # str|none
        "reason": reason,
        "operator": operator
    }


@v1.post("/del")
async def handle_del(request: HttpRequest):
    botid = auth(request)
    body = await request.json()
    if any(p not in body for p in ["userId", "reason"]):
        raise ShowError("缺少参数")

    uid = str(body.get("userId"))
    reason = body.get("reason")
    category = body.get("cate")
    operator = body.get("operator") or botid

    result = await wedel(uid, reason, category, operator)

    await adapter.get("yunhu").Send.To(ADMIN, "group").Markdown(
        f"#### **{result['user_name']}**(`{uid}`)被移除"
        f"{_cate_cn(result['category'], default="全部类别")}黑名单\n"
        f"原因：`{reason}`  \n"
        f"操作人：**{operator}**"
    )

    return {"msg": "success", "data": {}}


@command(
    "移除黑名单", 
    args="<uid:str> <reason:str> [cate:str=全部]"
)
async def handle_del_yunhu(ep: Event, uid: str, reason: str, cate: str = "全部"):
    if cate == "全部":
        cate = None
    raw = ep.get_raw()["event"]
    if not _is_admin(ep.get_group_id()) or raw['sender'].get("senderUserLevel")=="member":
        await ep.reply("无权限使用本指令")
        return

    try:
        result = await wedel(uid, reason, cate, ep.get_user_id())
        await ep.reply(f"操作成功，移除{_cate_cn(result['category'], default="全部类别")}黑名单")
    except ShowError as e:
        await ep.reply(f"{e.msg}，操作失败")


# =============== List ===============
def welist(uid = None, cate= None):
    recordlist = []

    if uid and cate:
        # 同时按 uid + cate 筛选
        record = USER.get(uid, {}).get(cate)
        if record:
            recordlist.append(record)

    elif uid:
        # 只按 uid 筛选：该用户的所有类别
        recordlist.extend(USER.get(uid, {}).values())

    elif cate:
        # 只按 cate 筛选：该类别下的所有用户
        recordlist.extend(CATE.get(cate, {}).values())

    else:
        # 无筛选：返回全部
        for user_records in USER.values():
            recordlist.extend(user_records.values())

    # 内部记录转外部格式
    recordlist = [_to_external(r) for r in recordlist]

    return recordlist

def data_sync(since: float, until: float) -> list[dict]:
    return [
        _to_external(record)
        for records in USER.values()
        for record in records.values()
        if since <= record["created_at"] <= until
    ]


Ws.manager.sync_handler = data_sync

@v1.get("/list")
def handle_list(request: HttpRequest):
    body = request.query_params
    uid = body.get("userId") or body.get("userid")
    if uid:
        uid = str(uid)

    cate = _cate_val(body.get("cate"), None, invalid=_INVALID)
    if cate is _INVALID:
        return {"msg": "category参数错误", "data": {}}, 400

    recordlist = welist(uid, cate)
    return {"msg": "success", "data": {"blacklist": recordlist}}

@command(
    "查询黑名单用户",
    args="<uid:str>"
)
async def handle_query_yunhu(ep:Event, uid:str):
    records = _get_user(uid)
    if not records:
        await ep.reply("用户不在黑名单")
    else:
        first = list(records.values())[0]
        msg = f"#### {first['user_name']}({uid})信息\n"
        for cate, record in records.items():
            msg += f"{_cate_cn(cate)}黑名单：{record['reason']} 操作人：{record['operator']}\n"
        await ep.reply(msg, method="markdown")


@command("黑名单列表")
async def handle_list_yunhu(ep:Event):
    recordlist = welist()

    headers = "".join(
        f'<th style="border: 1px solid #bb8fce; padding: 6px 12px;">{h}</th>'
        for h in ["用户", "类型", "原因", "操作人"]
    )
    rows_html = []
    for record in recordlist[:10]:
        userName = record.get("userName", "")
        userId = record.get("userId", "")
        category = _cate_cn(record.get("category", ""))
        reason = record.get("reason", "")
        operator = record.get("operator", "")

        cells = (
            f'<td style="border: 1px solid #d2b4de; padding: 6px 12px;">{userName}({userId})</td>'
            f'<td style="border: 1px solid #d2b4de; padding: 6px 12px;">{category}</td>'
            f'<td style="border: 1px solid #d2b4de; padding: 6px 12px;">{reason}</td>'
            f'<td style="border: 1px solid #d2b4de; padding: 6px 12px;">{operator}</td>'
        )
        rows_html.append(f"<tr>{cells}</tr>")
    rows_html = "\n      ".join(rows_html)

    html = f'''<details style="border: 1px solid #8e44ad; border-radius: 6px; padding: 8px; color: #4a235a; font-family: sans-serif; width: fit-content;">
  <summary style="cursor: pointer; font-weight: bold; color: #6c3483; outline: none;">共{len(recordlist)}条记录，以下为近10条</summary>
  <table style="margin-top: 10px; border-collapse: collapse; width: 100%; border: 1px solid #bb8fce;">
    <thead>
      <tr style="background: #d7bde2; color: #4a235a;">
        {headers}
      </tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>
</details>'''

    await ep.reply(html, method="Html")

# ===========================================
# P4 清理加速
# ===========================================
async def cleanup_list():
    cleaned = []
    for uid in list(USER.keys()):
        try:
            ret = await To.getUser(uid)
        except Exception as e:
            logger.warning(f"查询 {uid} 失败，跳过：{e}")
            continue

        # 4402 用户不存在,7100 用户已封禁
        if ret.status.code == 4402 or (ret.status.code == 7100 and ret.data.ban_until_timestamp):
            cleaned.append(uid)

    if not cleaned:
        logger.info("清理完成：无需清理")
        return []

    pairs = [
        (uid, cate)
        for uid in list(cleaned)
        for cate in list(USER.get(uid, {}).keys())
    ]
    if pairs:
        sdk.storage.delete_multi([f"b:{uid}.{cate}" for uid, cate in pairs])
        for uid, cate in pairs:
            _dlt_user(uid, cate)

    t = time.time()
    await Ws.manager.broadcast({
        "event": "auto_clean_blacklist",
        "data": {
            "userIds": cleaned,
            "reason": "用户不存在,自动清理",
            "operator": "system",
            "createdAt": t,
            "created_at": t
        }
    })

    msg = f'''<details>
<summary style="color: #8080ff;">自动清理的黑名单</summary>
<div>
    {" ".join(cleaned[:1000])}
</div>
</details>'''
    await adapter.get("yunhu").Send.To(ADMIN, "group").Html(msg)

    logger.info(f"自动清理完成，共移除 {len(cleaned)} 个用户")
    return cleaned

# ===================================
# Concluded. Start!
# ===================================
async def main():
    await sdk.run(keep_running=True)

if __name__ == "__main__":
    asyncio.run(main())