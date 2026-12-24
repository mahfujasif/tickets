"""Reference selection and trusted metadata binding for Phase 05 reasoning requests."""
import json
from datetime import timedelta

from resolveai.agents.contracts import Diagnosis, ResolutionDraft
from resolveai.models.domain import utc_now
from resolveai.tools.contracts import ToolStatus
from resolveai.agents.gateway import SemanticFailure
from resolveai.tools.registry import required_diagnostics
from resolveai.agents.cleanup import cleanup_amount


def detail(field, kind, reason, actual, expected, *, index=None, allowed=None):
    return {"field": field, "reference_type": kind, "reason": reason, "index": index,
            "expected_type": expected, "actual_type": type(actual).__name__, "in_catalogue": allowed}


def reject(rule, item, *, retryable=False):
    raise SemanticFailure(rule, "Select only supplied references and fields from the catalogue. Omit only application-bound metadata.",
                          retryable=retryable, details=[item])


def check_ids(values, allowed, field, kind, rule, *, require=True, defer_format=False):
    if not isinstance(values, list):
        if defer_format:
            return
        reject(rule, detail(field, kind, "invalid_type", values, "list"), retryable=True)
    for index, value in enumerate(values):
        if not isinstance(value, str):
            reject(rule, detail(field, kind, "invalid_type", value, "str", index=index))
        if value not in allowed:
            reject(rule, detail(field, kind, "unknown", value, "str", index=index, allowed=False))
    if defer_format:
        return
    if require and not values:
        reject(rule, detail(field, kind, "absent", values, "nonempty list"), retryable=True)
    if len(set(values)) != len(values):
        reject(rule, detail(field, kind, "duplicated", values, "unique list", allowed=True), retryable=True)


def observation_catalogue(observations):
    return [{"evidence_id": item.result_id, "tool_id": item.tool_id, "fields": item.observations} for item in observations]


def citation_catalogue(observations):
    return {f"{item.result_id}:{field}": {"evidence_id": item.result_id, "tool_id": item.tool_id,
                                         "field": field, "value": item.observations[field]}
            for item in observations for field in sorted(item.observations)}


def article_catalogue(cited):
    return [{"article_id": identifier, "version": version} for identifier, version in sorted(cited)]


def constrain_schema(result, schema, observations, cited, tools, category):
    if schema not in (Diagnosis, ResolutionDraft):
        return
    props = result["properties"]
    ids = sorted({item.result_id for item in observations})
    props["evidence_ids"]["items"] = {"type": "string", "enum": ids}
    if schema == Diagnosis:
        support = result["$defs"]["ObservationCitation"]
        support["properties"]["evidence_id"] = {"type": "string", "enum": ids}
        support["properties"]["field"] = {"type": "string", "enum": sorted({field for item in observations for field in item.observations})}
        support["properties"]["observation_id"] = {"type": "string", "enum": sorted(citation_catalogue(observations))}
        support["required"] = ["observation_id"]
        props["evidence_ids"]["description"] = "Optional summary of selected support IDs; application derives it if omitted."
        result["required"].remove("evidence_ids")
    else:
        citation = result["$defs"]["Citation"]
        citation["properties"]["article_id"] = {"type": "string", "enum": sorted({identifier for identifier, _ in cited})}
        citation["properties"]["version"] = {"type": "integer", "enum": sorted({version for _, version in cited})}
        citation["required"].remove("version")
        props["verification_tools"]["items"] = {"type": "string", "enum": sorted({name for tool in tools for name in required_diagnostics(tool.id, category)})}
        result["required"].remove("verification_tools")


def bind_reference_metadata(data, schema, observations, cited, tools, category, *, scope=None):
    """Resolve only omitted derived fields; never replace supplied selections or values."""
    if not isinstance(data, dict) or schema not in (Diagnosis, ResolutionDraft):
        return data
    by_id = {}
    fingerprints = {}
    for index, item in enumerate(observations):
        fingerprint = json.dumps(item.model_dump(mode="json"), sort_keys=True)
        if item.result_id in fingerprints and fingerprints[item.result_id] != fingerprint:
            reject("diagnostic_references", detail("persisted_observations", "observation", "conflicting_metadata", item.result_id, "one trusted record", index=index, allowed=False))
        fingerprints[item.result_id] = fingerprint
        if scope is not None and (item.ticket_id, item.target_id, item.correlation_id, item.target_version) != scope:
            reject("diagnostic_references", detail("persisted_observations", "observation", "inconsistent_scope", item.result_id, "current scoped observation", index=index, allowed=False))
        now = utc_now()
        if item.status != ToolStatus.OK or not now-timedelta(minutes=5) <= item.observed_at <= now:
            reject("diagnostic_references", detail("persisted_observations", "observation", "stale_or_failed", item.result_id, "fresh successful observation", index=index, allowed=False))
        by_id[item.result_id] = item.observations
    rule = "diagnostic_references" if schema == Diagnosis else "resolution_references"
    # Check supplied IDs before any metadata binding, including structurally incomplete responses.
    if "evidence_ids" in data:
        check_ids(data["evidence_ids"], by_id, "evidence_ids", "observation", rule,
                  require=schema == Diagnosis or data.get("action") is not None, defer_format=True)
    if schema == Diagnosis:
        selected = []
        catalogue = citation_catalogue(observations)
        support = data.get("support")
        if isinstance(support, list):
            for index, entry in enumerate(support):
                if not isinstance(entry, dict):
                    continue
                if "observation_id" in entry:
                    selection = entry.pop("observation_id")
                    if not isinstance(selection, str) or selection not in catalogue:
                        reject("exact_observation_citation", detail("support.observation_id", "observation_field", "unknown", selection, "catalogue ID", index=index, allowed=False))
                    for key in ("evidence_id", "field"):
                        actual = catalogue[selection][key]
                        if key in entry and entry[key] != actual:
                            reject("exact_observation_citation", detail(f"support.{key}", "observation_field", "inconsistent", entry[key], "matching catalogue field", index=index, allowed=True))
                        entry[key] = actual
                identifier = entry.get("evidence_id")
                field = entry.get("field")
                if not isinstance(identifier, str) or identifier not in by_id:
                    reject(rule, detail("support.evidence_id", "observation", "absent" if identifier is None else "unknown", identifier, "str", index=index, allowed=False))
                if not isinstance(field, str) or field not in by_id[identifier]:
                    reject("exact_observation_citation", detail("support.field", "observation_field", "absent" if field is None else "unknown", field, "str", index=index, allowed=False))
                selected.append(identifier)
                actual = by_id[identifier][field]
                if "value" not in entry:
                    entry["value"] = actual
                else:
                    supplied = entry["value"]
                    kinds = {bool: "boolean", int: "integer", float: "number", str: "string", type(None): "null"}
                    wrapped = (isinstance(supplied, dict) and set(supplied) == {"type", "value"}
                               and supplied["type"] == kinds.get(type(actual)) and type(supplied["value"]) is type(actual)
                               and supplied["value"] == actual)
                    if not wrapped and (type(supplied) is not type(actual) or supplied != actual):
                        reject("exact_observation_citation", detail("support.value", "observation_value", "invalid_type" if type(supplied) is not type(actual) else "inconsistent", supplied, type(actual).__name__, index=index, allowed=True))
            if "evidence_ids" not in data and selected:
                data["evidence_ids"] = list(dict.fromkeys(selected))
    elif data.get("action") is None and "action" in data and "verification_tools" not in data:
        data["verification_tools"] = []
    elif isinstance(data.get("action"), dict):
        allowed_articles = {identifier for identifier, _ in cited}
        references = data.get("article_references")
        if isinstance(references, list):
            for index, entry in enumerate(references):
                if not isinstance(entry, dict):
                    continue
                identifier = entry.get("article_id")
                if not isinstance(identifier, str) or identifier not in allowed_articles:
                    reject(rule, detail("article_references.article_id", "article", "absent" if identifier is None else "unknown", identifier, "str", index=index, allowed=False))
                versions = {version for name, version in cited if name == identifier}
                if "version" not in entry and len(versions) == 1:
                    entry["version"] = next(iter(versions))
                elif "version" in entry and (type(entry["version"]) is not int or entry["version"] not in versions):
                    reject(rule, detail("article_references.version", "article_version", "invalid_type" if type(entry["version"]) is not int else "inconsistent", entry["version"], "int", index=index, allowed=False))
        tool_id = data["action"].get("tool_id")
        if isinstance(tool_id, str) and tool_id in {tool.id for tool in tools}:
            required = required_diagnostics(tool_id, category)
            if "verification_tools" not in data:
                data["verification_tools"] = list(required)
            else:
                check_ids(data["verification_tools"], set(required), "verification_tools", "verification_tool", rule, defer_format=True)
    # Resolution evidence is a set of authorised result IDs, not repeated observations.
    # All supplied IDs have already been checked, including repeated and unknown IDs.
    if schema == ResolutionDraft and isinstance(data.get("evidence_ids"), list):
        values = data["evidence_ids"]
        if len(values) > 12:
            reject(rule, detail("evidence_ids", "observation", "too_many_references", values, "at most 12 supplied IDs", allowed=True))
        data["evidence_ids"] = sorted(set(values))
        action = data.get("action")
        if isinstance(action, dict) and action.get("tool_id") == "clean_temporary_files" and ("parameters" not in action or action["parameters"] == {}):
            amount = cleanup_amount(observations, data["evidence_ids"])
            if amount is None:
                reject(rule, detail("action.parameters.max_bytes", "cleanup", "unachievable", None, "feasible bounded integer"))
            action["parameters"] = {"max_bytes": amount}
    return data
