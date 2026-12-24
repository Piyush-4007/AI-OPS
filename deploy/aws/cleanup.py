"""Runs every five minutes. After the deadline it deletes the node, then the cluster."""
import os
from datetime import datetime, timezone

import boto3

eks = boto3.client("eks")
NAME = os.environ["NAME"]


def handler(event, _):
    deadline = datetime.fromisoformat(os.environ["DEADLINE"])
    if datetime.now(timezone.utc) < deadline and not event.get("now"):
        return f"waiting until {deadline.isoformat()}"
    try:
        status = eks.describe_nodegroup(clusterName=NAME, nodegroupName=NAME)["nodegroup"]["status"]
        if status != "DELETING":
            eks.delete_nodegroup(clusterName=NAME, nodegroupName=NAME)
        return "deleting node"
    except eks.exceptions.ResourceNotFoundException:
        pass
    try:
        if eks.describe_cluster(name=NAME)["cluster"]["status"] != "DELETING":
            eks.delete_cluster(name=NAME)
        return "deleting cluster"
    except eks.exceptions.ResourceNotFoundException:
        return "nothing left"
