"""Threads API（公式）で投稿・リプ・インサイト取得を行う"""
from __future__ import annotations

import time

import requests


class ThreadsError(RuntimeError):
    pass


class ThreadsClient:
    def __init__(self, access_token: str, user_id: str = "me",
                 api_base: str = "https://graph.threads.net/v1.0", session=None, sleep=time.sleep):
        self.token = access_token
        self.user_id = user_id
        self.base = api_base.rstrip("/")
        self.s = session or requests.Session()
        self.sleep = sleep

    # --- 低レベル ---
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
            # 原因を調べやすいよう、Meta が返す詳しい項目も残す（トークンは含まれない）
            detail = {k: err.get(k) for k in ("type", "code", "error_subcode", "error_user_title", "error_user_msg", "fbtrace_id")
                      if err.get(k) not in (None, "")}
            msg = err.get("message") or r.text
            raise ThreadsError(f"{method} {path} が失敗: {r.status_code} {msg} {detail}")
        return data

    def create_container(self, media_type: str, text: str | None = None, image_url: str | None = None,
                         reply_to_id: str | None = None, is_carousel_item: bool = False,
                         children: list[str] | None = None, topic_tag: str | None = None) -> str:
        params = {
            "media_type": media_type,
            "text": text,
            "image_url": image_url,
            "reply_to_id": reply_to_id,
            "is_carousel_item": "true" if is_carousel_item else None,
            "children": ",".join(children) if children else None,
            # トピックタグ（1投稿に1つ）。フォロワー外の人がトピックから見つけられるようにする
            "topic_tag": topic_tag,
        }
        try:
            return self._request("POST", f"{self.user_id}/threads", params)["id"]
        except ThreadsError as e:
            if not topic_tag:
                raise
            # トピックタグが原因で断られても投稿は止めない。タグなしでもう一度だけ試す
            print(f"トピックタグ「{topic_tag}」付きで失敗したので、タグなしでやり直す: {e}")
            params["topic_tag"] = None
            return self._request("POST", f"{self.user_id}/threads", params)["id"]

    def wait_ready(self, container_id: str, timeout: float = 120, interval: float = 5) -> None:
        """画像入りのコンテナは処理が終わるまで待ってから公開する"""
        waited = 0.0
        while True:
            data = self._request("GET", container_id, {"fields": "status,error_message"})
            status = data.get("status")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise ThreadsError(f"コンテナ {container_id} が {status}: {data.get('error_message')}")
            if waited >= timeout:
                raise ThreadsError(f"コンテナ {container_id} の処理が {timeout} 秒で終わらない")
            self.sleep(interval)
            waited += interval

    # 公開の直後に「Media Not Found」（subcode 4279009）が返ることがある。
    # 状態が FINISHED でもスレッズ側の準備が追いついていないだけなので、少し待ってやり直す
    PUBLISH_RETRY_WAITS = (10, 20, 30)

    def publish(self, container_id: str) -> str:
        for wait in (*self.PUBLISH_RETRY_WAITS, None):
            try:
                return self._request("POST", f"{self.user_id}/threads_publish", {"creation_id": container_id})["id"]
            except ThreadsError as e:
                if wait is None or "4279009" not in str(e):
                    raise
                print(f"公開がまだできない（{container_id}）。{wait}秒待ってやり直します")
                self.sleep(wait)
        raise AssertionError("ここには来ない")

    # --- 高レベル ---
    def post_text(self, text: str, reply_to_id: str | None = None, topic_tag: str | None = None) -> str:
        cid = self.create_container("TEXT", text=text, reply_to_id=reply_to_id, topic_tag=topic_tag)
        self.wait_ready(cid)
        return self.publish(cid)

    def post_image(self, text: str, image_url: str, reply_to_id: str | None = None,
                   topic_tag: str | None = None) -> str:
        cid = self.create_container("IMAGE", text=text, image_url=image_url, reply_to_id=reply_to_id,
                                    topic_tag=topic_tag)
        self.wait_ready(cid)
        return self.publish(cid)

    def followers_count(self) -> int | None:
        """アカウントのフォロワー数。取れなければ None（権限がないときなど）"""
        try:
            data = self._request("GET", f"{self.user_id}/threads_insights", {"metric": "followers_count"})
        except ThreadsError as e:
            print(f"フォロワー数が取れなかった: {e}")
            return None
        for m in data.get("data", []):
            if m.get("name") == "followers_count":
                value = (m.get("total_value") or {}).get("value")
                return int(value) if value is not None else None
        return None

    def insights(self, media_id: str) -> dict:
        """自分の投稿の数字（表示回数・いいね・リプなど）を取る"""
        data = self._request("GET", f"{media_id}/insights",
                             {"metric": "views,likes,replies,reposts,quotes,shares"})
        out = {}
        for m in data.get("data", []):
            values = m.get("values") or [{}]
            out[m["name"]] = m.get("total_value", {}).get("value", values[0].get("value", 0))
        return out

    def refresh_token(self) -> dict:
        """長期トークン（60日）を延長する。返り値の access_token を保存し直す"""
        r = self.s.get("https://graph.threads.net/refresh_access_token",
                       params={"grant_type": "th_refresh_token", "access_token": self.token}, timeout=60)
        if r.status_code >= 400:
            raise ThreadsError(f"トークン更新が失敗: {r.status_code} {r.text}")
        return r.json()
