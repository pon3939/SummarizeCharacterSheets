# -*- coding: utf-8 -*-

from json import dumps
from os import getenv
from time import sleep
from typing import Any

from aws_lambda_powertools.utilities.typing import LambdaContext
from my_modules.aws.my_dynamo_db_client import ConvertDynamoDBToJson
from my_modules.aws.my_s3_client import MyS3Client
from my_modules.aws.my_sns_client import MySNSClient
from my_modules.common_functions import MakeYtsheetUrl
from my_modules.constants.env_keys import GET_YTSHEET_INTERVAL_SECONDS
from requests import Response, get
from requests.exceptions import ConnectTimeout, ReadTimeout

"""
ゆとシートデータを取得
"""


def lambda_handler(event: dict, context: LambdaContext):
    """

    メイン処理

    Args:
        event dict: イベント
        context LambdaContext: コンテキスト
    """

    seasonId: int = int(event["SeasonId"])
    player: dict = ConvertDynamoDBToJson(event["Player"])
    getYtsheetData(seasonId, player)


def getYtsheetData(
    seasonId: int,
    player: dict[str, Any],
):
    """ゆとシートデータを取得

    Args:
        seasonId: (int): シーズンID
        player: (dict[str, Any]): プレイヤー情報
    """

    s3: MyS3Client = MyS3Client()
    isAccessedYtsheet: bool = False
    characters: list[dict[str, Any]] = player["characters"]
    for character in characters:
        if character["is_deleted"]:
            # 削除済みの場合はスキップ
            continue

        if isAccessedYtsheet:
            # 連続アクセスを避けるために待機
            sleep(int(getenv(GET_YTSHEET_INTERVAL_SECONDS, "5")))

        isAccessedYtsheet = True

        # ゆとシートにアクセス
        ytsheetId: str = character["ytsheet_id"]
        try:
            response: Response = get(
                f"{MakeYtsheetUrl(ytsheetId)}&mode=json",
                timeout=(5.0, 10.0),  # (接続, 読み込み) 秒
            )
        except ConnectTimeout:
            publish_error_message(
                {
                    "message": "接続がタイムアウト",
                    "id": player["id"],
                    "ytsheet_id": ytsheetId,
                }
            )
            continue
        except ReadTimeout:
            publish_error_message(
                {
                    "message": "レスポンス待ちでタイムアウト",
                    "id": player["id"],
                    "ytsheet_id": ytsheetId,
                }
            )
            continue

        # ステータスコード200以外はエラー
        if response.status_code != 200:
            publish_error_message(
                {
                    "message": "ステータスコードエラー",
                    "id": player["id"],
                    "ytsheet_id": ytsheetId,
                    "status_code": response.status_code,
                }
            )
            continue

        # 文字化けすることがあるため文字コード指定
        response.encoding = response.apparent_encoding  # type: ignore

        # JSON形式でなければエラー
        if response.headers["Content-Type"] != "application/json":
            publish_error_message(
                {
                    "message": "JSON形式ではありません",
                    "id": player["id"],
                    "ytsheet_id": ytsheetId,
                    "response": response.text,
                }
            )
            continue

        # S3に保存
        s3.PutPlayerCharacterObject(seasonId, ytsheetId, response.text)


def publish_error_message(message: dict):
    """
    SNSトピックにエラーメッセージを送信

    Args:
        message (dict): メッセージ
    """
    sns: MySNSClient = MySNSClient()
    sns.Publish(
        dumps(
            message,
            ensure_ascii=False,
        ),
        "ゆとシートデータ取得エラー",
    )
