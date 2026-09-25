from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class QueueMessage:
    receipt: str
    body: dict[str, Any]
    reason: str | None = None  # dead-letter messages only: why the message got there


class JobQueue(Protocol):
    def enqueue(self, body: dict[str, Any]) -> None: ...

    def receive(self, max_messages: int) -> list[QueueMessage]: ...

    def extend_visibility(self, receipt: str, seconds: int) -> None: ...

    def ack(self, receipt: str) -> None: ...

    def dead_letter(self, message: QueueMessage, reason: str) -> None: ...

    def receive_dead_letters(self, max_messages: int) -> list[QueueMessage]: ...

    def ack_dead_letter(self, receipt: str) -> None: ...


@dataclass(frozen=True)
class SqsJobQueue:
    """SQS Standard + DLQ (ADR 0002). Unexercised until the deploy slice."""

    client: Any
    queue_url: str
    dead_letter_queue_url: str
    wait_seconds: int = 20  # short polling returns empty on a non-empty queue

    def enqueue(self, body: dict[str, Any]) -> None:
        self.client.send_message(QueueUrl=self.queue_url, MessageBody=json.dumps(body))

    def receive(self, max_messages: int) -> list[QueueMessage]:
        response = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=self.wait_seconds,
        )
        received = []
        for message in response.get("Messages", []):
            try:
                body = json.loads(message["Body"])
            except json.JSONDecodeError as error:
                # One unreadable body must not cost the other nine their delivery.
                self._to_dead_letter(
                    receipt=message["ReceiptHandle"],
                    body=message["Body"],
                    reason=f"unreadable body: {error}",
                )
                continue
            received.append(QueueMessage(receipt=message["ReceiptHandle"], body=body))
        return received

    def extend_visibility(self, receipt: str, seconds: int) -> None:
        self.client.change_message_visibility(
            QueueUrl=self.queue_url, ReceiptHandle=receipt, VisibilityTimeout=seconds
        )

    def ack(self, receipt: str) -> None:
        self.client.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt)

    def dead_letter(self, message: QueueMessage, reason: str) -> None:
        self._to_dead_letter(receipt=message.receipt, body=message.body, reason=reason)

    def receive_dead_letters(self, max_messages: int) -> list[QueueMessage]:
        """Both ways in: the runner's own `dead_letter` wraps {body, reason}; SQS's redrive
        policy moves the original body unwrapped once maxReceiveCount is exceeded."""
        response = self.client.receive_message(
            QueueUrl=self.dead_letter_queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=self.wait_seconds,
        )
        received = []
        for message in response.get("Messages", []):
            try:
                parsed = json.loads(message["Body"])
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict) and isinstance(parsed.get("body"), dict):
                body, reason = parsed["body"], parsed.get("reason")
            elif isinstance(parsed, dict) and "job_id" in parsed:
                body, reason = parsed, "redrive policy exceeded"
            else:
                # Nothing a runner can settle: an unreadable body names no Job.
                self.ack_dead_letter(message["ReceiptHandle"])
                continue
            received.append(
                QueueMessage(receipt=message["ReceiptHandle"], body=body, reason=reason)
            )
        return received

    def ack_dead_letter(self, receipt: str) -> None:
        self.client.delete_message(QueueUrl=self.dead_letter_queue_url, ReceiptHandle=receipt)

    def _to_dead_letter(self, *, receipt: str, body: Any, reason: str) -> None:
        # A ReceiptHandle is spent the moment the message is deleted, so the DLQ
        # carries the payload itself or a redrive has nothing to replay.
        self.client.send_message(
            QueueUrl=self.dead_letter_queue_url,
            MessageBody=json.dumps({"body": body, "reason": reason}),
        )
        self.ack(receipt)
