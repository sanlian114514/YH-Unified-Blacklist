"""
云湖统一黑名单 主程序
"""

import asyncio
import os
import time
from uuid import uuid4
from json import JSONDecodeError

from fastapi.responses import JSONResponse
from ErisPulse import sdk
from ErisPulse.Core import HttpRequest, adapter
from ErisPulse.Core.Event import command, Event
from ErisPulse.Core.Bases.errors import ErisPulseError

from v1 import To, Ws, Tool, migrate

logger = sdk.logger

ADMIN = "867108240"

USER = {}
CATE = {}
TOKENS = Ws.manager.tokens
LEGACY_VIEW = os.getenv("BLACKLIST_LEGACY_VIEW") == "1"
WRITE_LOCK = asyncio.Lock()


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
    data = await asyncio.to_thread(migrate.migrate_from_v1, sdk.storage)
    USER.clear()
    CATE.clear()
    TOKENS.clear()
    TOKENS.update(data.get("token") or {})
    for key, record in data.items():
        if key.startswith("b:"):
            _add_user(record["user_id"], record["category"], record)
    logger.info(f"已加载 {len(USER)} 名用户、{len(TOKENS)} 个 Token")

    if not hasattr(sdk, "Cron"):
        logger.warning("Cron 未启用，无法执行定时清理")
        return

    @sdk.Cron.on_trigger
    async def ReactToCron(info):
        if info["label"] == "CleanData" and info["source"] == "Initialize":
            await cleanup_list()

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


def _delete_keys(keys):
    with sdk.storage.transaction():
        for key in keys:
            if not sdk.storage.delete(key):
                raise RuntimeError(f"删除黑名单失败：{key}")


async def _remove_records(records):
    keys = [migrate.record_key(r["user_id"], r["category"]) for r in records]
    await asyncio.to_thread(_delete_keys, keys)
    for record in records:
        _dlt_user(record["user_id"], record["category"])


async def _notify(text, method="Markdown", target=ADMIN, kind="group"):
    yh = adapter.get("yunhu")
    if not yh or not yh.enabled_accounts:
        return
    try:
        send = yh.Send.To(target, kind)
        await getattr(send, method)(text)
    except (ErisPulseError, OSError, RuntimeError, ValueError) as exc:
        logger.warning(f"云湖通知失败：{exc}")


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

def _category(params, default=None):
    cate = params.get("cate")
    category = params.get("category")
    if cate is None and category is None:
        return default
    result = Tool.to_en(category if category is not None else cate)
    if result is None or (cate is not None and Tool.to_en(cate) != result):
        raise ShowError("category参数错误")
    return result


def _cate_cn(cate, default="默认"):
    return Tool.to_cn(cate, default=default)

# ===========================================
# P3 路由
# ===========================================

@sdk.router.app.exception_handler(JSONDecodeError)
async def on_json_error(request, exc: JSONDecodeError):
    return JSONResponse({"msg": "非法Json", "data": {"error": str(exc)}}, status_code=400)

@sdk.router.app.exception_handler(ShowError)
async def on_show_error(request, exc: ShowError):
    return JSONResponse({"msg": exc.msg, "data": {}}, status_code=exc.code)

@sdk.router.app.exception_handler(Exception)
async def on_any(request, exc: Exception):
    logger.error(f"未捕获异常 {request.method} {request.url.path}", exc_info=exc)
    return JSONResponse({"msg": "错误", "data": {}}, status_code=500)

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

    
@v1.get("/init")
async def handle_init(request: HttpRequest):
    async with WRITE_LOCK:
        if TOKENS:
            return {"msg": "success", "data": {}}
        # 仅允许本机首次领取，禁止通过公网初始化机器人凭据。
        if not request.client or request.client.host not in ("127.0.0.1", "::1"):
            raise ShowError("无效的IP", 403)
        bots = ("39032934", "98963403", "77341955", "30858771", "76965303")
        issued = {bot: str(uuid4()) for bot in bots}
        tokens = {token: bot for bot, token in issued.items()}
        if not await sdk.storage.aset("token", tokens):
            raise RuntimeError("初始化 Token 失败")
        TOKENS.update(tokens)
        return {"msg": "success", "data": issued}


async def _change_params(request):
    botid = auth(request)
    body = await request.json()
    if not isinstance(body, dict) or "userId" not in body or "reason" not in body:
        raise ShowError("参数错误")
    return str(body["userId"]), str(body["reason"]), _category(body), str(body.get("operator", botid))


# =============== Add ===============
async def weadd(uid, reason, category, operator):
    cate = Tool.to_en(category) if category is not None else "default"
    if cate is None:
        raise ShowError("category参数错误")
    if not uid.isdecimal():
        raise ShowError("用户不存在")

    def check_duplicate():
        if cate in USER.get(uid, {}) or (LEGACY_VIEW and category is None and uid in USER):
            raise ShowError("用户已在黑名单中")

    check_duplicate()
    result = await To.getUserInfo(uid)
    user = (result.get("data") or {}).get("user")
    if not user or not user.get("userId"):
        raise ShowError("用户不存在")

    async with WRITE_LOCK:
        check_duplicate()  # 等待云湖查询期间可能已被其他请求添加
        record = {
            "user_id": uid, "user_name": user["nickname"], "category": cate,
            "reason": reason, "operator": str(operator), "created_at": time.time(),
        }
        if not await sdk.storage.aset(migrate.record_key(uid, cate), record):
            raise RuntimeError("写入黑名单失败")
        _add_user(uid, cate, record)

    if not LEGACY_VIEW or len(USER[uid]) == 1:
        await Ws.manager.broadcast({"event": "new_blacklist", "data": _to_external(record)})
    return record


@v1.post("/add")
async def handle_add(request: HttpRequest):
    record = await weadd(*await _change_params(request))
    uid = record["user_id"]

    await _notify(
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
    cate = Tool.to_en(category) if category is not None else None
    if category is not None and cate is None:
        raise ShowError("category参数错误")
    async with WRITE_LOCK:
        user = USER.get(uid)
        if not user or (cate is not None and cate not in user):
            raise ShowError("用户不在黑名单中")
        records = [user[cate]] if cate else list(user.values())
        await _remove_records(records)

    deleted_at = time.time()
    if LEGACY_VIEW:
        # 旧端以用户为主键，只有最后一个分类移除时才能发送删除事件。
        events = [] if uid in USER else records[:1]
    else:
        events = records
    for record in events:
        external = _to_external(record)
        external.update(reason=reason, operator=operator, deleteAt=deleted_at, created_at=deleted_at)
        await Ws.manager.broadcast({"event": "del_blacklist", "data": external})
    return {"user_name": records[0]["user_name"], "category": cate}


@v1.post("/del")
async def handle_del(request: HttpRequest):
    uid, reason, category, operator = await _change_params(request)
    result = await wedel(uid, reason, category, operator)

    await _notify(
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
def _visible_records(records):
    if LEGACY_VIEW and records:
        return (next(iter(records.values())),)
    return records.values()


def welist(uid=None, cate=None):
    if cate:
        records = CATE.get(cate, {})
        if uid:
            return [_to_external(records[uid])] if uid in records else []
        return [_to_external(r) for r in records.values()]
    users = (USER.get(uid, {}),) if uid else USER.values()
    return [_to_external(r) for records in users for r in _visible_records(records)]


def data_sync(since: float, until: float) -> list[dict]:
    return [
        _to_external(record)
        for records in USER.values()
        for record in _visible_records(records)
        if since <= record["created_at"] <= until
    ]


Ws.manager.sync_handler = data_sync

@v1.get("/list")
async def handle_list(request: HttpRequest):
    params = request.query_params
    uid = params.get("userId") or params.get("userid")
    recordlist = welist(uid, _category(params))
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
    await ep.reply(_list_html(), method="Html")


def _list_html():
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

    return html


# 旧版云湖回调地址，沿用原有来源限制及群管理权限。
BOT_HOSTS = {
    "192.144.130.26", "82.157.170.175", "8.140.51.215", "81.70.146.99",
    "120.53.8.151", "8.140.254.106", "127.0.0.1", "::1",
}


@v1.post("/bot")
async def handle_bot(request: HttpRequest):
    if not request.client or request.client.host not in BOT_HOSTS:
        raise ShowError("无效的IP", 403)
    body = await request.json()
    try:
        event_type = body["header"]["eventType"]
        if event_type != "message.receive.instruction":
            return {"msg": "success", "data": {}}
        event = body["event"]
        message = event["message"]
        name = message["commandName"]
        sender = event["sender"]
        operator = str(sender["senderId"])
        group = event.get("chat", event)["chatType"] == "group"
        target = str(message["chatId"]) if group else operator
        kind = "group" if group else "user"
        text = message["content"].get("text", "")
    except (KeyError, TypeError, AttributeError):
        raise ShowError("参数错误") from None

    if name == "黑名单列表":
        await _notify(_list_html(), "Html", target, kind)
    elif name in ("添加黑名单", "移除黑名单"):
        if not group or not _is_admin(target) or sender.get("senderUserLevel") not in ("owner", "administrator", "admin"):
            reply = "你没有权限使用这条指令。"
        elif not isinstance(text, str) or len(params := text.split(maxsplit=1)) != 2:
            reply = "参数错误"
        else:
            add = name == "添加黑名单"
            action = weadd if add else wedel
            try:
                await action(params[0], params[1], None, operator)
                reply = "已添加" if add else "已移除"
            except ShowError as exc:
                if exc.msg == "用户不存在":
                    raise
                reply = exc.msg
        await _notify(reply, "Text", target, kind)
    return {"msg": "success", "data": {}}


# ===========================================
# P4 清理加速
# ===========================================
async def cleanup_list():
    cleaned = []
    for uid in list(USER.keys()):
        try:
            ret = await To.getUser(uid)
        except (ErisPulseError, OSError, ValueError) as e:
            logger.warning(f"查询 {uid} 失败，跳过：{e}")
            continue

        # 4402 用户不存在,7100 用户已封禁
        if ret.status.code == 4402 or (ret.status.code == 7100 and ret.data.ban_until_timestamp):
            cleaned.append(uid)

    if not cleaned:
        logger.info("清理完成：无需清理")
        return []

    async with WRITE_LOCK:
        cleaned = [uid for uid in cleaned if uid in USER]
        if not cleaned:
            return []
        await _remove_records([r for uid in cleaned for r in USER[uid].values()])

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
    await _notify(msg, "Html")

    logger.info(f"自动清理完成，共移除 {len(cleaned)} 个用户")
    return cleaned

# ===================================
# Concluded. Start!
# ===================================
async def main():
    await sdk.run(keep_running=True)

if __name__ == "__main__":
    asyncio.run(main())