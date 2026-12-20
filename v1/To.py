from ErisPulse.Core import client
from proto.proto.full_pb import GetUserRequest, GetUserResponse # protobuf 相关内容


async def getUserInfo(userId: str):
    """获取用户信息 - chatgo 接口版本"""
    response = await client.get(
        f'https://chat-web-go.jwzhd.com/v1/user/homepage?userId={userId}'
    )
    return await response.json()

async def getUser(userId: str) -> GetUserResponse:
    """获取用户信息 - 用户 API 接口版本"""
    pb = GetUserRequest(
        id=userId
    )
    payload = pb.to_binary()
    response = await client.post(
        f"https://chat-go.jwzhd.com/v1/user/get-user",
        headers={"token": "11451419180"},
        data = payload
    )
    return GetUserResponse.from_binary(await response.read())