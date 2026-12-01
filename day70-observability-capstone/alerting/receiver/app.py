import json
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from prometheus_client import (
    Counter,
    generate_latest,
    CONTENT_TYPE_LATEST,
)


app = FastAPI(title="Day 70 Notification Receiver")


NOTIFICATIONS = Counter(
    "day70_alert_notifications_total",
    "Alertmanager webhook notifications accepted",
    ["channel", "state"],
)

ALERTS_RECEIVED = Counter(
    "day70_alert_events_total",
    "Individual alert entries received in webhook notifications",
    ["channel", "state"],
)


CHANNELS = ("critical", "warning", "default")
STATES = ("firing", "resolved")


for channel in CHANNELS:
    for state in STATES:
        NOTIFICATIONS.labels(
            channel=channel,
            state=state,
        )

        ALERTS_RECEIVED.labels(
            channel=channel,
            state=state,
        )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(
        content=generate_latest(),
        headers={
            "Content-Type": CONTENT_TYPE_LATEST,
        },
    )


@app.post("/{channel}")
def receive_notification(channel: str, payload: dict):

    if channel not in CHANNELS:
        raise HTTPException(
            status_code=404,
            detail="Unknown notification channel",
        )

    state = payload.get("status")
    alerts = payload.get("alerts")

    if state not in STATES:
        raise HTTPException(
            status_code=400,
            detail="Invalid notification state",
        )

    if not isinstance(alerts, list) or not alerts:
        raise HTTPException(
            status_code=400,
            detail="Missing alert entries",
        )

    for alert in alerts:
        if (
            not isinstance(alert, dict)
            or alert.get("status") not in STATES
        ):
            raise HTTPException(
                status_code=400,
                detail="Invalid alert entry",
            )

    event = {
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "level": (
            "WARNING"
            if state == "firing"
            else "INFO"
        ),

        "service": "day70-notification-receiver",
        "event": "alert_notification_received",

        "channel": channel,
        "notification_state": state,

        "receiver": payload.get("receiver"),
        "group_key": payload.get("groupKey"),
        "alert_count": len(alerts),

        "alerts": [
            {
                "status": alert.get("status"),
                "labels": alert.get("labels"),
                "annotations": alert.get("annotations"),
                "fingerprint": alert.get("fingerprint"),
                "starts_at": alert.get("startsAt"),
                "ends_at": alert.get("endsAt"),
            }
            for alert in alerts
        ],
    }

    print(json.dumps(event), flush=True)

    NOTIFICATIONS.labels(
        channel=channel,
        state=state,
    ).inc()

    for alert in alerts:
        ALERTS_RECEIVED.labels(
            channel=channel,
            state=alert["status"],
        ).inc()

    return {
        "accepted": True,
        "channel": channel,
        "state": state,
        "alert_count": len(alerts),
    }
