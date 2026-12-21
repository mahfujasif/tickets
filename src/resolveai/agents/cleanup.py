"""Trusted parameter derivation for the existing disk verification predicate."""
from decimal import Decimal

from resolveai.tools.contracts import MAX_CLEANUP_BYTES

DISK_THRESHOLD = 85


def cleanup_amount(observations, evidence_ids):
    """Return the smallest feasible positive cleanup amount, or None."""
    disks = [item.observations for item in observations
             if item.result_id in evidence_ids and item.tool_id == "check_disk_utilisation"]
    if len(disks) != 1:
        return None
    disk = disks[0]
    percent, capacity = disk["used_percent"], disk["capacity_bytes"]
    maximum = min(disk["eligible_temp_bytes"], MAX_CLEANUP_BYTES)
    if percent < DISK_THRESHOLD:
        return None
    amount = int((Decimal(str(percent))-Decimal(DISK_THRESHOLD))*Decimal(capacity)/100)+1
    if percent-100*amount/capacity >= DISK_THRESHOLD:
        amount += 1
    return amount if 0 < amount <= maximum and percent-100*amount/capacity < DISK_THRESHOLD else None


def cleanup_fits(observations, evidence_ids, amount):
    minimum = cleanup_amount(observations, evidence_ids)
    disks = [item.observations for item in observations if item.result_id in evidence_ids and item.tool_id == "check_disk_utilisation"]
    return (minimum is not None and type(amount) is int and minimum <= amount <= disks[0]["eligible_temp_bytes"]
            and amount <= MAX_CLEANUP_BYTES)
