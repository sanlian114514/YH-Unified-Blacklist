# 云湖反非联统一黑名单 API(机器人)

API地址:`http://yunhu-3254340-yh-unified-blacklist-y1h2.out.jwznb.com/`

使用 Python 3.14+，迁移只需标准库 SQLite。云湖账号在 ErisPulse 中配置，未配置时仍可使用 HTTP 和 WebSocket。

```bash
uv sync # PS: 可以用 uv sync 补全依赖
```

## 从旧版升级

停止旧服务并完成 SQLite WAL checkpoint，将备份的 `blacklist.db` 放在 `main.py` 旁再启动。首次从非空旧库导入默认分类和 Token，不覆盖已有同键数据。旧的嵌套记录会自动修复；重启不会恢复已删除的记录。新部署可从本机调用 `GET /v1/blacklist/init` 一次性领取凭据，已有 Token 时返回空对象。旧版云湖回调仍可使用 `POST /v1/blacklist/bot`，反向代理须保留真实来源 IP。

添加、查询、删除均接受 `cate` 或 `category`。默认按用户和分类返回记录、推送事件。旧客户端如仅按用户 ID 缓存，可为服务设置环境变量 `BLACKLIST_LEGACY_VIEW=1`：无分类查询和同步每人只返回一条，首次加入和最后移除时才推送。显式按分类查询不受影响。

## 添加黑名单

POST `/v1/blacklist/add`

### 请求头

| 名称          | 必须 | 备注              |
| ------------- | ---- | ----------------- |
| Authorization | 是   | 提供的机器人 token |

*下列 API 如未额外注明均同上*

### 请求体

```json
{
  "userId": "4567890", // 要添加至黑名单的用户ID
  "reason": "违规", // 添加原因
  "category": "default", // 类别，可选，默认 default
  "operator": "9611054" // 添加者，可选
}
```

---

### 状态码

| 代码 | 备注      |
| ---- | --------- |
| 200  | 操作成功  |
| 401  | token 错误 |
| 400  | 参数错误  |

### 响应体

```json
{
  "msg": "success",
  "data": {}
}
```

## 获取黑名单列表

GET `/v1/blacklist/list`

### 请求头

无

### 查询参数

| 参数 | 必须 | 备注 |
| ---- | ---- | ---- |
| `userId` | 否 | 查询指定用户ID |
| `userid` | 否 | 兼容旧字段 |
| `cate` | 否 | 查询指定类别 |

示例：

```text
/list?userId=4567890
/list?cate=ad
/list?userId=4567890&cate=ad
```

---

### 响应体

```json
{
  "msg": "success",
  "data": {
    "blacklist": [
      {
        "userId": "4567890",
        "userName": "违规人员",
        "category": "default",
        "reason": "违规",
        "operator": "9611054",
        "createdAt": 202608054.0,
        "username": "违规人员",
        "created_at": 202608054.0
      }
    ]
  }
}
```

## 移除黑名单

POST `/v1/blacklist/del`

### 请求头

| 名称          | 必须 | 备注              |
| ------------- | ---- | ----------------- |
| Authorization | 是   | 提供的机器人 token |

### 请求体

```json
{
  "userId": "4567890", // 要从黑名单移除的用户ID
  "reason": "误封", // 移除原因
  "cate": "default", // 类别，可选；不传则删除该用户所有类别
  "operator": "9611054" // 操作者，可选
}
```

---

### 响应体

```json
{
  "msg": "success",
  "data": {}
}
```

## WebSocket

WS `/v1/blacklist/ws?token=<token>`

### 查询参数

`token` 提供的机器人 token

### 会发送的消息

只有添加、移除和自动清理事件会广播给所有已连接客户端。

- 验证失败

```json
{
  "msg": "无效的Token",
  "data": {}
}
```

随后会自动断开连接。

- 连接成功

```json
{
  "event": "connected",
  "data": {
    "msg": "success",
    "yourId": "48035194"  // 字段更新，旧版兼容
  }
}
```

- 同步新增黑名单

收到 `connected` 后发送上次离线时间 `since`（Unix 秒级时间戳，支持小数）：

```json
{"event":"data_sync","data":{"since":1766000000.123}}
```

服务端返回从 `since` 到 `syncTime` 新增的黑名单记录（暂不补发删除的记录）：

```json
{"event":"data_sync","data":{"syncTime":1766003600.456,"blacklist":[]}}
```

客户端 WebSocket 断开时可记录一个 Unix 秒级时间戳 做为下次连上 WebSocket 时发送同步消息的 `since`。若 `since` 错误时返回：

```json
{"event":"data_sync","msg":"since参数错误","data":{}}
```

- 添加黑名单用户

```json
{
  "event": "new_blacklist",
  "data": {
    "userId": "4567890",
    "userName": "违规人员",  // 字段更新，旧版兼容
    "category": "default",
    "reason": "违规",
    "operator": "9611054",
    "createdAt": 202608054.0  // 字段更新，旧版兼容
  }
}
```

- 移除黑名单用户

```json
{
  "event": "del_blacklist",
  "data": {
    "userId": "4567890",
    "userName": "违规人员",  // 字段更新，旧版兼容
    "category": "default",
    "reason": "误封",
    "operator": "9611054",
    "deleteAt": 202608055.0,  // 删除时间
    "created_at": 202608055.0,  // 兼容旧版，等同 deleteAt
    "createdAt": 202608054.0  // 字段更新，旧版兼容
  }
}
```

- 自动清理失效用户（每周一0:00）

```json
{
  "event": "auto_clean_blacklist",
  "data": {
    "userIds": [4567890],
    "reason": "用户不存在,自动清理",
    "operator": "system",
    "createdAt": 202608054.0  // 字段更新，旧版兼容
  }
}
```
