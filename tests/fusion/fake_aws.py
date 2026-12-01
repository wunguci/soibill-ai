"""In-memory stand-ins for the S3, DynamoDB and Lambda clients used by the Orchestrator.

They understand only the exact expressions the Orchestrator sends, and raise an error with a
botocore-like `response` for everything else, so a changed expression fails the tests loudly.
"""
from __future__ import annotations

import io
import json
import time
from typing import Any, Callable


class FakeClientError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.fail_delete = False
        self.deleted: list[str] = []

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeClientError("404")
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeClientError("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        if self.fail_delete:
            raise FakeClientError("InternalError")
        self.objects.pop(Key, None)
        self.deleted.append(Key)
        return {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[Key] = Body
        return {}

    def generate_presigned_post(self, Bucket, Key, Fields, Conditions, ExpiresIn):
        self.last_post = {"Key": Key, "Fields": Fields, "Conditions": Conditions, "ExpiresIn": ExpiresIn}
        return {"url": "https://upload.example", "fields": {**Fields, "key": Key}}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        assert op == "get_object" and ExpiresIn == 900
        return "https://get.example/" + Params["Key"]


_COUNT_UPDATE = "SET expires_at = if_not_exists(expires_at, :exp) ADD n :one"


class FakeDynamo:
    def __init__(self):
        self.items: dict[str, dict] = {}
        self.fail_put = 0  # number of check-item puts that fail
        self.fail_update = False

    def _n(self, key: str) -> int | None:
        item = self.items.get(key)
        return int(item["n"]["N"]) if item and "n" in item else None

    def update_item(self, TableName, Key, UpdateExpression, ConditionExpression,
                    ExpressionAttributeValues, ReturnValues=None):
        if self.fail_update:
            raise FakeClientError("ProvisionedThroughputExceededException")
        key = Key["check_id"]["S"]
        if UpdateExpression == "SET officer_decision = :d, officer_at = :t, officer_by = :u":  # officer decision
            assert ConditionExpression == "attribute_exists(check_id)"
            item = self.items.get(key)
            if not item:
                raise FakeClientError("ConditionalCheckFailedException")
            item["officer_decision"] = ExpressionAttributeValues[":d"]
            item["officer_at"] = ExpressionAttributeValues[":t"]
            item["officer_by"] = ExpressionAttributeValues[":u"]
            return {}
        if UpdateExpression == "SET result_json = :r":  # forensics result stored back (owner only)
            assert ConditionExpression == "owner_hash = :o"
            item = self.items.get(key)
            if not item or item.get("owner_hash") != ExpressionAttributeValues[":o"]:
                raise FakeClientError("ConditionalCheckFailedException")
            item["result_json"] = ExpressionAttributeValues[":r"]
            return {}
        values = {k: int(v["N"]) for k, v in ExpressionAttributeValues.items()}
        n = self._n(key)
        if UpdateExpression == _COUNT_UPDATE:
            bound = values.get(":limit", values.get(":cap"))
            assert ConditionExpression == "attribute_not_exists(n) OR n < :cap"
            if n is not None and n >= bound:
                raise FakeClientError("ConditionalCheckFailedException")
            item = self.items.setdefault(key, {"check_id": {"S": key}})
            item.setdefault("expires_at", {"N": str(values[":exp"])})
            item["n"] = {"N": str((n or 0) + 1)}
        elif UpdateExpression == "ADD n :one":  # lifetime counter: no expires_at, never resets
            assert ConditionExpression == "attribute_not_exists(n) OR n < :cap"
            if n is not None and n >= values[":cap"]:
                raise FakeClientError("ConditionalCheckFailedException")
            item = self.items.setdefault(key, {"check_id": {"S": key}})
            item["n"] = {"N": str((n or 0) + 1)}
        elif UpdateExpression == "ADD n :minus":
            assert ConditionExpression == "attribute_exists(n) AND n > :zero"
            if n is None or n <= 0:
                raise FakeClientError("ConditionalCheckFailedException")
            self.items[key]["n"] = {"N": str(n - 1)}
        else:
            raise FakeClientError("ValidationException")
        return {"Attributes": {"n": self.items[key]["n"]}} if ReturnValues == "UPDATED_NEW" else {}

    def put_item(self, TableName, Item, ConditionExpression=None):
        key = Item["check_id"]["S"]
        if ConditionExpression is not None:
            assert ConditionExpression == "attribute_not_exists(check_id)"
            if key in self.items:
                raise FakeClientError("ConditionalCheckFailedException")
        elif self.fail_put > 0:
            self.fail_put -= 1
            raise FakeClientError("InternalServerError")
        self.items[key] = json.loads(json.dumps(Item))
        return {}

    def query(self, TableName, IndexName, KeyConditionExpression, ExpressionAttributeValues,
              ScanIndexForward=True, Limit=None):
        assert IndexName == "queue_bucket-queue_time" and KeyConditionExpression == "queue_bucket = :q"
        rows = [i for i in self.items.values() if i.get("queue_bucket") == ExpressionAttributeValues[":q"]]
        rows.sort(key=lambda i: int(i["queue_time"]["N"]), reverse=not ScanIndexForward)
        out = [{k: i[k] for k in ("check_id", "queue_bucket", "queue_time")} for i in rows]
        return {"Items": json.loads(json.dumps(out[:Limit] if Limit else out))}

    def get_item(self, TableName, Key, ConsistentRead=False):
        item = self.items.get(Key["check_id"]["S"])
        return {"Item": json.loads(json.dumps(item))} if item else {}

    def delete_item(self, TableName, Key, ConditionExpression, ExpressionAttributeValues):
        key = Key["check_id"]["S"]
        assert ConditionExpression == "owner_hash = :o"
        item = self.items.get(key)
        if not item or item.get("owner_hash") != ExpressionAttributeValues[":o"]:
            raise FakeClientError("ConditionalCheckFailedException")
        del self.items[key]
        return {}


class FakeLambda:
    def __init__(self, handlers: dict[str, Callable[[dict], Any]]):
        self.handlers = handlers
        self.calls: list[tuple[str, dict, float]] = []

    def invoke(self, FunctionName, InvocationType, Payload):
        assert InvocationType == "RequestResponse"
        payload = json.loads(Payload.decode("utf-8"))
        self.calls.append((FunctionName, payload, time.perf_counter()))
        out = self.handlers[FunctionName](payload)
        if isinstance(out, Exception):
            return {"Payload": io.BytesIO(b'{"errorMessage": "x"}'), "FunctionError": "Unhandled"}
        return {"Payload": io.BytesIO(json.dumps(out).encode("utf-8"))}

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]
