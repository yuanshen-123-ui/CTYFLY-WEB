"""供 QQ 机器人等外部调用方使用的航路查询接口。

与前端使用的 /api/nav/routes/plan 不同：这里不要求登录，也不做单接口限流；
如果配置了 BOT_API_TOKEN，则要求请求头 X-API-Key。建议生产环境至少配置一个
随机 Token，避免被公开扫描后无限刷航路计算。
"""
from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from ..config import BOT_API_TOKEN
from . import navdata

router = APIRouter(prefix="/api/bot/nav", tags=["bot-nav"])


class BotRouteBody(BaseModel):
    origin: str = Field(..., min_length=3, max_length=4)
    destination: str = Field(..., min_length=3, max_length=4)
    originRunway: str | None = Field(None, max_length=8)
    destinationRunway: str | None = Field(None, max_length=8)
    sid: str | None = Field(None, max_length=16)
    star: str | None = Field(None, max_length=16)


def _auth(x_api_key: str | None) -> None:
    if not BOT_API_TOKEN:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, BOT_API_TOKEN):
        raise HTTPException(401, "X-API-Key 无效")


def _norm_icao(value: str) -> str:
    value = (value or "").strip().upper()
    if len(value) < 3 or len(value) > 4 or not all(ch.isalnum() for ch in value):
        raise HTTPException(400, "机场代码必须是 3–4 位 ICAO/IATA 代码")
    return value


def _payload(body: BotRouteBody) -> dict:
    return {
        "origin": _norm_icao(body.origin),
        "destination": _norm_icao(body.destination),
        **body.model_dump(exclude_none=True, exclude={"origin", "destination"}),
    }


def _compact(data: dict) -> dict:
    alternatives = [
        item.get("routeString")
        for item in data.get("alternatives", [])
        if isinstance(item, dict) and item.get("routeString")
    ]
    return {
        "ok": True,
        "cycle": data.get("cycle"),
        "origin": data.get("origin"),
        "destination": data.get("destination"),
        "route": data.get("routeString"),
        "sid": data.get("sid"),
        "star": data.get("star"),
        "costs": data.get("costs"),
        "alternatives": alternatives,
    }


async def _recommend(origin: str, destination: str) -> tuple[dict, dict]:
    """自动推荐起降跑道与 SID/STAR 程序。

    sidecar 按 METAR 风向选跑道，再从该跑道支持的程序里挑与航路网连通性最好的一个。
    推荐失败不阻断航路查询（回退为直飞加入/进近）。
    """

    async def one(path: str, params: dict) -> dict:
        try:
            return await navdata.proxy_get(path, params) or {}
        except Exception:  # noqa: BLE001 - 推荐失败不影响主流程
            return {}

    sid_rec, star_rec = await asyncio.gather(
        one(f"/api/airports/{origin}/recommend", {"dest": destination}),
        one(f"/api/airports/{destination}/recommendDest", {"origin": origin}),
    )
    return sid_rec, star_rec


async def _plan(body: BotRouteBody, full: bool) -> dict:
    payload = _payload(body)
    origin, destination = payload["origin"], payload["destination"]

    # 未显式指定 SID/STAR 时自动推荐跑道与程序（调用方只传机场也能拿到完整离场/进场程序）
    sid_rec: dict = {}
    star_rec: dict = {}
    if not payload.get("sid") or not payload.get("star"):
        sid_rec, star_rec = await _recommend(origin, destination)

    if not payload.get("sid") and sid_rec.get("sid"):
        rec_runway = sid_rec.get("runway")
        explicit = payload.get("originRunway")
        if not explicit or str(explicit).upper() == str(rec_runway).upper():
            payload["sid"] = sid_rec["sid"]
            if not explicit and rec_runway:
                payload["originRunway"] = rec_runway

    if not payload.get("star") and star_rec.get("star"):
        rec_runway = star_rec.get("runway")
        explicit = payload.get("destinationRunway")
        if not explicit or str(explicit).upper() == str(rec_runway).upper():
            payload["star"] = star_rec["star"]
            if not explicit and rec_runway:
                payload["destinationRunway"] = rec_runway

    data = await navdata.proxy_post("/api/routes", payload)
    return data if full else _compact(data)


@router.get("/route")
async def bot_route_get(
    origin: str = Query(..., min_length=3, max_length=4),
    destination: str = Query(..., min_length=3, max_length=4),
    originRunway: str | None = Query(None, max_length=8),
    destinationRunway: str | None = Query(None, max_length=8),
    sid: str | None = Query(None, max_length=16),
    star: str | None = Query(None, max_length=16),
    full: bool = Query(False),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
):
    """GET 版本，适合 QQ 机器人直接拼 URL 调用。"""
    _auth(x_api_key)
    body = BotRouteBody(
        origin=origin,
        destination=destination,
        originRunway=originRunway,
        destinationRunway=destinationRunway,
        sid=sid,
        star=star,
    )
    return await _plan(body, full)


@router.post("/route")
async def bot_route_post(
    body: BotRouteBody,
    full: bool = Query(False),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
):
    """POST 版本，适合需要提交较长程序名或完整结构的调用方。"""
    _auth(x_api_key)
    return await _plan(body, full)
