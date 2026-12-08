"""Instagram API（Instagram ログイン版・公式）で画像を投稿する

必要なもの: プロアカウント（ビジネス or クリエイター）、権限 instagram_business_basic と
instagram_business_content_publish。画像は JPEG で、公開URLに置いておく。
"""
from __future__ import annotations

import re
import time

import requests

from .writer import strip_pr


class InstagramError(RuntimeError):
    pass


class InstagramClient:
    def __init__(self, access_token: str, user_id: str = "me",
                 api_base: str = "https://graph.instagram.com/v27.0", session=None, sleep=time.sleep):
        self.token = access_token
        self.user_id = user_id
        self.base = api_base.rstrip("/")
        self.s = session or requests.Session()
        self.sleep = sleep

    def _request(self, method: str, path: str, params: dict) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        params["access_token"] = self.token
        r = self.s.request(method, f"{self.base}/{path}", params=params, timeout=60)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error") if isinstance(data.get("error"), dict) else {}
            detail = {k: err.get(k) for k in ("type", "code", "error_subcode", "error_user_title", "error_user_msg", "fbtrace_id")
                      if err.get(k) not in (None, "")}
            msg = err.get("message") or r.text
            raise InstagramError(f"{method} {path} が失敗: {r.status_code} {msg} {detail}")
        return data

    def create_image_container(self, image_url: str, caption: str) -> str:
        return self._request("POST", f"{self.user_id}/media", {"image_url": image_url, "caption": caption})["id"]

    def wait_ready(self, container_id: str, timeout: float = 300, interval: float = 10) -> None:
        """画像の取り込みが終わるまで待つ（公式の目安: 最大5分）"""
        waited = 0.0
        while True:
            status = self._request("GET", container_id, {"fields": "status_code"}).get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"コンテナ {container_id} が {status}")
            if waited >= timeout:
                raise InstagramError(f"コンテナ {container_id} の処理が {timeout} 秒で終わらない")
            self.sleep(interval)
            waited += interval

    def publish(self, container_id: str) -> str:
        return self._request("POST", f"{self.user_id}/media_publish", {"creation_id": container_id})["id"]

    def post_image(self, image_url: str, caption: str) -> str:
        cid = self.create_image_container(image_url, caption)
        self.wait_ready(cid)
        return self.publish(cid)

    def refresh_token(self) -> dict:
        """長期トークン（60日）を延長する。作ってから24時間以上たっている必要がある"""
        r = self.s.get("https://graph.instagram.com/refresh_access_token",
                       params={"grant_type": "ig_refresh_token", "access_token": self.token}, timeout=60)
        if r.status_code >= 400:
            raise InstagramError(f"トークン更新が失敗: {r.status_code} {r.text}")
        return r.json()


# ---------- キャプション ----------
CAPTION_MAX = 2200
HASHTAG_MAX = 30


def to_instagram_text(text: str) -> str:
    """スレッズ向けの「リプ欄から」を、インスタ向けの「プロフィールのリンクから」に言い換える"""
    text = text.replace("リプ欄のリンク", "プロフィールのリンク")
    return text.replace("リプ欄", "プロフィールのリンク集")


def make_caption(text: str, has_links: bool, hashtags: list[str]) -> str:
    """スレッズの本文からインスタのキャプションを作る（URL は押せないので消す）"""
    body = to_instagram_text(strip_pr(text))
    body = re.sub(r"https?://\S+", "", body).strip()
    parts = []
    if has_links:
        parts.append("【PR】")
    parts.append(body)
    if has_links:
        parts.append("▼リンクはプロフィールのリンク集にまとめています\n※楽天アフィリエイトのリンクです")
    tags = [t if t.startswith("#") else f"#{t}" for t in hashtags][:HASHTAG_MAX]
    if tags:
        parts.append(" ".join(tags))
    caption = "\n\n".join(parts)
    if len(caption) > CAPTION_MAX:
        raise ValueError(f"キャプションが {len(caption)} 字で長すぎる（上限 {CAPTION_MAX}）")
    return caption
