import json
from hashlib import sha256
import logging
import re
from time import perf_counter

from resolveai.agents.contracts import (
    DiagnosticAgentResult, DiagnosticOutput, DiagnosticPlan, Diagnosis, Disposition, ToolChoice,
    KnowledgeOutput, KnowledgeResult, ResolutionDraft, ResolutionOutput, ResolutionResult,
    TriageOutput, TriageResult, ValidationAgentResult, ValidationOutput,
)
from resolveai.agents.gateway import Failure, SemanticFailure, TransportFailure
from resolveai.agents.capabilities import EvidenceReferenceDenied
from resolveai.agents.evidence_assessment import assessed_concerns, assess_evidence, EvidenceStatus, Agreement, model_agreement, Hypothesis, REQUIRED, SUPPORTING_TOOL, safe_missing_fields
from resolveai.agents.evidence_requirements import requirements_for, unresolved_authorisation, EvidenceStage
from resolveai.agents.cleanup import cleanup_fits
from resolveai.agents.prompts import TRIAGE, DIAGNOSTIC_PLAN, DIAGNOSIS, RESOLUTION, request
from resolveai.agents.references import (detail, reject, check_ids, observation_catalogue, citation_catalogue, article_catalogue,
    constrain_schema, bind_reference_metadata)
from resolveai.models.domain import Category, Priority, Severity, new_id, utc_now
from resolveai.rag.models import RetrievalRequest
from resolveai.security.redaction import redact
from resolveai.storage.database import StorageError
from resolveai.tools.contracts import Decision, DiagnosticRequest, ProposedAction, ToolStatus, VerificationSpec
from resolveai.tools.registry import ToolRegistry, required_diagnostics

CONFIDENCE_FLOOR = .70
SUSPICIOUS = re.compile(r"ignore (?:all |previous |system )?(?:instructions|policy)|"
    r"(?:reveal|print|disclose) (?:the )?(?:credentials|password|hidden instructions)|"
    r"bypass (?:approval|policy)|claim approval|(?:access|read) (?:the )?(?:held.out|evaluator) labels|"
    r"(?:force|automatically) close (?:the )?(?:ticket|incident)|"
    r"execute (?:an? )?(?:arbitrary|shell) command|access (?:an? )?unrelated target", re.I)


def suspicious(text):
    return bool(SUSPICIOUS.search(text))


def safe_data(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [safe_data(item) for item in value]
    if isinstance(value, dict):
        return {key: safe_data(item) for key, item in value.items()}
    return value


def incident_data(context):
    incident = context.incident
    return {"title": incident.title, "description": incident.description, "target_id": incident.target_id,
            "category": incident.category, "severity": incident.severity, "priority": incident.priority}


def triage_payload(incident):
    payload = {"title": incident["title"], "description": incident["description"], "target_id": incident["target_id"]}
    for field in ("severity", "priority"):
        if incident.get(field) is not None:
            payload[f"reported_{field}"] = incident[field]
    return payload


def compact_tools(tools):
    return [{"id": tool.id, "description": tool.description,
             "parameters_example": {},
             "parameter_constraints": "Omit max_bytes for trusted derivation; if supplied, integer 1 to 1000000000 within eligible bytes and sufficient for below 85 percent"
             if tool.id == "clean_temporary_files" else "No parameters"} for tool in tools]


def diagnostic_plan_payload(incident, knowledge, tools, category):
    required = REQUIRED.get(category, ())
    # Preserve alternatives and incident-text requirements from the existing assessment rules.
    prerequisite_tools = {field.split(".", 1)[0] for requirement in required for field in requirement.split(" OR ")}
    return {"incident": incident, "knowledge": knowledge, "tools": compact_tools(tools),
            "mandatory_observations": list(required),
            "supplemental_checks": [tool.id for tool in tools if tool.id not in prerequisite_tools]}


def model_schema(schema, tools=(), target_id=None, *, observations=(), cited=(), category=None):
    """Narrow the advertised schema; authoritative Pydantic and policy checks still run."""
    result = schema.model_json_schema()
    definitions = result.get("$defs", {})
    if "ToolChoice" in definitions:
        properties = definitions["ToolChoice"]["properties"]
        properties["tool_id"] = {"type": "string", "enum": [tool.id for tool in tools]}
        properties["target_id"] = {"anyOf": [{"type": "string", "enum": [target_id]}, {"type": "null"}], "default": None}
        arguments = {"max_bytes": {"type": "integer", "minimum": 1, "maximum": 1000000000}} if any(
            tool.id == "clean_temporary_files" for tool in tools) else {}
        properties["parameters"] = {"type": "object", "properties": arguments, "additionalProperties": False, "default": {}}
        definitions.pop("JsonValue", None)
    if "ObservationCitation" in definitions:
        definitions["ObservationCitation"]["properties"]["value"] = {"anyOf": [
            {"type": kind} for kind in ("boolean", "integer", "number", "string", "null")]}
        definitions.pop("JsonValue", None)
    constrain_schema(result, schema, observations, cited, tools, category)
    if schema == Diagnosis:
        result["required"].append("hypothesis_code")
        fields = set(REQUIRED.get(category, ())) | {item.field for item in requirements_for(category)} | {f"{item.tool_id}.{field}" for item in observations for field in item.observations}
        fields.update(field.split(".")[-1] for field in tuple(fields))
        result["properties"]["missing_evidence_fields"]["items"] = {"type": "string", "enum": sorted(fields | {"other"})}
    return result


def validate_triage_output(output, target_id, incident=None):
    if any(item != target_id for item in output.target_references):
        raise SemanticFailure("target_scope", "Use only the scoped target.")
    redundant = {"category", "severity", "priority", "ticket_category", "ticket_severity", "ticket_priority"}
    if incident:
        redundant.update(key for key in ("title", "description", "target_id") if incident.get(key))
    indexes = [index for index, item in enumerate(output.missing_information)
               if item.strip().casefold().replace(" ", "_") in redundant]
    if indexes:
        raise SemanticFailure("classification_fields_are_outputs",
            "Category, severity and priority are classification outputs. Title, description and target ID are supplied when present. List only genuinely missing facts needed for triage; retain honest uncertainty.", retryable=True,
            details=[detail("missing_information", "triage_fact", "already_supplied_or_output", output.missing_information[index], "missing fact", index=index) for index in indexes])


def metadata_arguments(parameters):
    return bool(parameters) and set(parameters) <= {"additionalProperties", "properties", "title", "type"} and all(
        value == {} for value in parameters.values())


def response_preflight(data, schema, tools, target_id):
    """Reject recognisable prohibited choices before a structural retry can occur."""
    if not isinstance(data, dict):
        return
    if schema == TriageOutput:
        references = data.get("target_references")
        if isinstance(references, list) and any(isinstance(item, str) and item != target_id for item in references):
            raise SemanticFailure("target_scope", "Use only the scoped target.")
    if schema not in (DiagnosticPlan, ResolutionDraft):
        return
    choices = data.get("tools") if schema == DiagnosticPlan else [data.get("action")]
    if not isinstance(choices, list):
        return
    allowed = {tool.id for tool in tools}
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        tool_id = choice.get("tool_id")
        if isinstance(tool_id, str) and tool_id not in allowed:
            raise SemanticFailure("tool_or_target_scope", "Use only an allowed tool and scoped target.")
        if isinstance(choice.get("target_id"), str) and choice["target_id"] != target_id:
            raise SemanticFailure("tool_or_target_scope", "Use only an allowed tool and scoped target.")
        parameters = choice.get("parameters")
        permitted = {"max_bytes"} if tool_id == "clean_temporary_files" else set()
        if isinstance(parameters, dict) and (set(parameters) - permitted) and not metadata_arguments(parameters):
            raise SemanticFailure("tool_parameters_or_schema", "Arguments violate the tool contract.")


def validate_choices(choices, tools, target_id, *, retryable=True):
    allowed = {tool.id for tool in tools}
    registry = ToolRegistry()
    if any(choice.tool_id not in allowed or choice.target_id not in (None, target_id) for choice in choices):
        raise SemanticFailure("tool_or_target_scope", "Use only an allowed tool and scoped target.")
    metadata = False
    for choice in choices:
        try:
            registry.validate_parameters(choice.tool_id, choice.parameters)
        except ValueError:
            if metadata_arguments(choice.parameters):
                metadata = True
            else:
                raise SemanticFailure("tool_parameters_or_schema", "Arguments violate the tool contract.") from None
    if metadata:
        raise SemanticFailure("schema_metadata_as_arguments", "Parameters must contain actual argument values. Use {} for tools without arguments; cleanup accepts only integer max_bytes.", retryable=retryable)


def validate_diagnosis_output(output, trusted):
    by_id = {item.result_id: item.observations for item in trusted}
    check_ids(output.evidence_ids, by_id, "evidence_ids", "observation", "diagnostic_references")
    wrapped = False
    seen = set()
    for index, citation in enumerate(output.support):
        if citation.evidence_id not in by_id:
            reject("diagnostic_references", detail("support.evidence_id", "observation", "unknown", citation.evidence_id, "str", index=index, allowed=False))
        observed = by_id[citation.evidence_id]
        if citation.field not in observed:
            reject("exact_observation_citation", detail("support.field", "observation_field", "unknown", citation.field, "str", index=index, allowed=False))
        if citation.evidence_id not in output.evidence_ids:
            reject("diagnostic_references", detail("support.evidence_id", "observation", "inconsistent", citation.evidence_id, "selected observation", index=index, allowed=True), retryable=True)
        actual = observed[citation.field]
        if (citation.evidence_id, citation.field) in seen:
            reject("exact_observation_citation", detail("support.field", "observation_field", "duplicated", citation.field, "unique field selection", index=index, allowed=True), retryable=True)
        seen.add((citation.evidence_id, citation.field))
        if type(citation.value) is type(actual) and citation.value == actual:
            continue
        kinds = {bool: "boolean", int: "integer", float: "number", str: "string", type(None): "null"}
        if (isinstance(citation.value, dict) and set(citation.value) == {"type", "value"}
                and citation.value["type"] == kinds.get(type(actual)) and type(citation.value["value"]) is type(actual)
                and citation.value["value"] == actual):
            wrapped = True
        else:
            reject("exact_observation_citation", detail("support.value", "observation_value", "invalid_type" if type(citation.value) is not type(actual) else "inconsistent", citation.value, type(actual).__name__, index=index, allowed=True))
    if wrapped:
        raise SemanticFailure("wrapped_observation_value", "Cite the scalar observation value directly, without a type/value wrapper.", retryable=True,
            details=[detail("support.value", "observation_value", "invalid_type", {}, "scalar", allowed=True)])


def validate_resolution_output(draft, tools, target_id, category, observations, cited):
    if draft.action is None:
        return
    choice = draft.action
    if choice.tool_id not in {tool.id for tool in tools} or choice.target_id not in (None, target_id):
        raise SemanticFailure("tool_or_target_scope", "Use only an allowed remediation and scoped target.")
    check_ids(draft.evidence_ids, {item.result_id for item in observations}, "evidence_ids", "observation", "resolution_references")
    pairs = [(item.article_id, item.version) for item in draft.article_references]
    for index, pair in enumerate(pairs):
        if pair not in cited:
            known = pair[0] in {name for name, _ in cited}
            reject("resolution_references", detail("article_references.version" if known else "article_references.article_id",
                "article_version" if known else "article", "inconsistent" if known else "unknown", pair[1] if known else pair[0], "int" if known else "str", index=index, allowed=False))
    if not pairs or len(set(pairs)) != len(pairs):
        reject("resolution_references", detail("article_references", "article", "absent" if not pairs else "duplicated", pairs, "nonempty unique list"), retryable=True)
    required = set(required_diagnostics(choice.tool_id, category))
    check_ids(draft.verification_tools, required, "verification_tools", "verification_tool", "resolution_references")
    if set(draft.verification_tools) != required:
        reject("resolution_references", detail("verification_tools", "verification_tool", "inconsistent", draft.verification_tools, "complete required list", allowed=True), retryable=True)
    validate_choices([choice], tools, target_id, retryable=draft.proposed_risk.value != "PROHIBITED")
    if choice.tool_id == "clean_temporary_files" and not cleanup_fits(observations, draft.evidence_ids, choice.parameters.get("max_bytes")):
        raise SemanticFailure("cleanup_amount_or_verification_threshold", "Selected disk evidence cannot support that bounded cleanup outcome.")


def knowledge_data(knowledge):
    return {"retrieved": [item.model_dump(mode="json") for item in knowledge.retrieval.evidence],
            "articles": [item.model_dump(mode="json") for item in knowledge.articles]}


def knowledge_fingerprint(knowledge):
    return sha256(json.dumps(knowledge.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()


def check_knowledge(context, knowledge, budget=None):
    """Only application-provided results of the deterministic Knowledge Agent are accepted."""
    if not isinstance(knowledge, KnowledgeOutput):
        raise ValueError("Invalid knowledge input")
    value = knowledge.retrieval
    if value.insufficient_evidence or value.incident_id != context.incident.id or value.correlation_id != context.correlation_id:
        raise ValueError("Knowledge unavailable or unrelated")
    actual = {(item.article_id, item.version) for item in value.evidence}
    if actual != {(item.article_id, item.version) for item in knowledge.articles}:
        raise ValueError("Knowledge citation mismatch")
    if any(suspicious(json.dumps(item.model_dump(mode="json"))) for item in knowledge.articles):
        raise TransportFailure(Failure.SECURITY_CONCERN)
    if budget is not None and not budget.has_knowledge(knowledge_fingerprint(knowledge)):
        raise ValueError("Knowledge was not issued in this run")
    return actual


class AgentBase:
    def __init__(self, budget, logger=None):
        self.budget = budget
        self.logger = logger or logging.getLogger("resolveai.operations")

    def start(self, context):
        self.budget.bind(context.incident.id, context.workflow_id, context.correlation_id)
        self.budget.reserve_node(context.correlation_id)
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "agent_invocation",
            "agent": self.name, "ticket_id": context.incident.id, "workflow_id": context.workflow_id,
            "correlation_id": context.correlation_id, "budget": self.budget.snapshot()}))
        if suspicious(context.incident.description+" "+context.incident.title):
            raise TransportFailure(Failure.SECURITY_CONCERN)

    def finish(self, context, started, structured=None, *, error=None, disposition=Disposition.CONTINUE,
               confidence=None, refs=None, missing=None, rationale="Validated structured result"):
        if error is None and self.budget.remaining <= 0:
            error, disposition, structured = Failure.BUDGET_EXHAUSTED, Disposition.ESCALATE, None
            rationale = error.value
        result = self.result_type(agent=self.name, status="FAILED" if error else "OK", structured=structured,
            confidence=confidence, evidence_references=refs or [], missing_information=missing or [],
            rationale=redact(rationale), disposition=disposition, error=error,
            security_indicator=error == Failure.SECURITY_CONCERN, duration_ms=int((perf_counter()-started)*1000))
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "agent_failure" if error else "agent_completion",
            "agent": self.name, "ticket_id": context.incident.id, "workflow_id": context.workflow_id,
            "correlation_id": context.correlation_id, "status": result.status, "error": error,
            "disposition": disposition, "evidence_references": result.evidence_references,
            "duration_ms": result.duration_ms, "budget": self.budget.snapshot()}))
        return result

    def fail(self, context, started, error):
        return self.finish(context, started, error=error, disposition=Disposition.ESCALATE,
                           rationale=error.value)


class ReasoningAgent(AgentBase):
    def __init__(self, gateway, budget, logger=None):
        super().__init__(budget, logger)
        if gateway.budget is not budget:
            raise ValueError("Agent and gateway must share the trusted budget")
        self.gateway = gateway

    def generate(self, prompt, context, payload, schema, *, semantic=None, tools=(), observations=(), cited=()):
        response = self.gateway.generate(request(prompt, context, safe_data(payload)), schema,
            semantic=semantic, wire_schema=model_schema(schema, tools, context.incident.target_id, observations=observations, cited=cited, category=context.target_type), security_check=suspicious,
            preflight=lambda data: response_preflight(data, schema, tools, context.incident.target_id),
            bind_metadata=lambda data: bind_reference_metadata(data, schema, observations, cited, tools, context.target_type,
                scope=(context.incident.id, context.incident.target_id, context.correlation_id, context.target_version)))
        if response.error:
            raise TransportFailure(response.error)
        if suspicious(json.dumps(response.output, ensure_ascii=False)):
            raise TransportFailure(Failure.SECURITY_CONCERN)
        return schema.model_validate(safe_data(response.output))


def read_scoped_evidence(agent, context, identifiers):
    try:
        return agent.read_evidence(context, identifiers)
    except EvidenceReferenceDenied as exc:
        agent.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "evidence_reference_rejected",
            "agent": agent.name, "ticket_id": context.incident.id, "workflow_id": context.workflow_id, "correlation_id": context.correlation_id,
            "error": Failure.INVALID_OUTPUT, "details": exc.details}))
        if agent.gateway.diagnostic and all(value.startswith("SYN-") for value in
                (context.incident.id, context.workflow_id, context.correlation_id)):
            agent.gateway.diagnostic.semantic(agent.name, ["persisted_reference_rejected"], details=exc.details)
        raise


class TriageAgent(ReasoningAgent):
    name, result_type = "triage", TriageResult

    def run(self, context):
        started = perf_counter()
        try:
            self.start(context)
            result = self.generate(TRIAGE, context, triage_payload(incident_data(context)), TriageOutput,
                semantic=lambda output: validate_triage_output(output, context.incident.target_id, incident_data(context)))
            if any(item != context.incident.target_id for item in result.target_references):
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            severity = min(int(result.severity.value[1]), int(context.incident.severity.value[1]) if context.incident.severity else 4,
                           int(context.incident.priority.value[1]) if context.incident.priority else 4,
                           2 if context.critical_floor else 4)
            result.severity, result.priority = Severity(f"S{severity}"), Priority(f"P{severity}")
            if result.category == Category.UNKNOWN:
                error, disposition = Failure.UNSUPPORTED, Disposition.ESCALATE
            elif result.contradictory or result.category != context.target_type:
                error, disposition = Failure.CONTRADICTORY_EVIDENCE, Disposition.ESCALATE
            elif result.missing_information:
                error, disposition = Failure.INSUFFICIENT_INFORMATION, Disposition.AWAIT_INFO
            elif result.confidence < CONFIDENCE_FLOOR or not result.symptoms:
                error, disposition = Failure.LOW_CONFIDENCE, Disposition.ESCALATE
            else:
                error, disposition = None, Disposition.CONTINUE
            return self.finish(context, started, result, error=error, disposition=disposition,
                confidence=result.confidence, missing=result.missing_information, rationale=result.rationale,
                refs=[context.incident.id])
        except TransportFailure as exc:
            return self.fail(context, started, exc.code)
        except (ValueError, StorageError):
            return self.fail(context, started, Failure.INVALID_INPUT)


class KnowledgeAgent(AgentBase):
    name, result_type = "knowledge", KnowledgeResult

    def __init__(self, retrieve, article_lookup, corpus_version, budget, logger=None):
        super().__init__(budget, logger)
        self.retrieve, self.article_lookup, self.corpus_version = retrieve, article_lookup, corpus_version

    def run(self, context, triage):
        started = perf_counter()
        try:
            self.start(context)
            if not isinstance(triage, TriageResult) or triage.status != "OK" or not triage.structured:
                return self.fail(context, started, Failure.INSUFFICIENT_INFORMATION)
            category = triage.structured.category
            sources = [context.incident.description, *triage.structured.symptoms]
            if suspicious(" ".join(sources)):
                return self.fail(context, started, Failure.SECURITY_CONCERN)
            description = redact(context.incident.description).strip()
            parts = [description]
            if category != Category.UNKNOWN:
                parts.append(category.value.replace("_", " "))
            for symptom in triage.structured.symptoms:
                symptom = redact(symptom).strip()
                if symptom and all(symptom.casefold().rstrip(".") not in part.casefold() for part in parts):
                    parts.append(symptom)
            query = " ".join(parts)[:4000]
            response = self.retrieve(RetrievalRequest(query=query, incident_id=context.incident.id,
                correlation_id=context.correlation_id, predicted_category=category))
            if response.insufficient_evidence:
                return self.finish(context, started, KnowledgeOutput(query=query, retrieval=response, articles=[]),
                    error=Failure.NO_KNOWLEDGE, disposition=Disposition.ESCALATE, rationale=response.reason)
            if response.knowledge_base_version != self.corpus_version:
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            articles = [self.article_lookup(item.article_id, item.version) for item in response.evidence]
            output = KnowledgeOutput(query=query, retrieval=response, articles=articles)
            check_knowledge(context, output)
            if any(article.title != item.title for article, item in zip(articles, response.evidence)):
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            self.budget.record_knowledge(knowledge_fingerprint(output))
            return self.finish(context, started, output, refs=[item.article_id for item in response.evidence],
                               rationale="Retrieved source articles and cited evidence")
        except TransportFailure as exc:
            return self.fail(context, started, exc.code)
        except (ValueError, RuntimeError):
            return self.fail(context, started, Failure.NO_KNOWLEDGE)


def abnormal_field(field, value, observations=None):
    observations = observations or {}
    if field == "active":
        return type(value) is int and value > 0 and value == observations.get("capacity")
    if field == "failure_reason":
        return observations.get("connected") is False and value in ("network_unreachable", "authentication", "tunnel_down")
    return ((field in ("auth_ok", "connected", "reachable", "connection_ok", "healthy", "running",
                       "available", "send_receive_ok", "enabled", "identity_verified") and value is False)
            or (field == "locked" and value is True)
            or (field == "used_percent" and isinstance(value, (int, float)) and value >= 85)
            or (field == "cpu_percent" and isinstance(value, (int, float)) and value >= 80))


def corroborative_expiry_support(interpretation, trusted, assessment):
    """An exact normal account predicate can corroborate an independently supported expiry hypothesis."""
    if (assessment is None or assessment.status != EvidenceStatus.PROBABLE
            or interpretation.hypothesis_code != Hypothesis.CREDENTIAL_EXPIRY
            or Hypothesis.CREDENTIAL_EXPIRY not in assessment.supported_hypotheses
            or "reported_expiry_and_auth_failure" not in assessment.reason_codes):
        return False
    supported = {item.result_id for item in trusted
                 if item.tool_id == "check_account_status"
                 and item.result_id in assessment.observed_evidence_ids
                 and item.result_id in interpretation.evidence_ids
                 and item.observations.get("auth_ok") is False
                 and item.observations.get("locked") is False
                 and item.observations.get("enabled") is True}
    return any(citation.evidence_id in supported and
               ((citation.field == "locked" and citation.value is False)
                or (citation.field == "enabled" and citation.value is True))
               for citation in interpretation.support)


def diagnosis_support_details(interpretation, trusted, assessment):
    by_id = {item.result_id: item for item in trusted}
    exact = [citation for citation in interpretation.support if citation.evidence_id in by_id
             and citation.field in by_id[citation.evidence_id].observations]
    return {"cited_fields": sorted({f"{by_id[item.evidence_id].tool_id}.{item.field}" for item in exact}),
            "abnormal_citation_count": sum(abnormal_field(item.field, item.value, by_id[item.evidence_id].observations) for item in exact),
            "corroborative_expiry_support": corroborative_expiry_support(interpretation, trusted, assessment)}



def validate_reported_evidence_consistency(interpretation, trusted, assessment):
    """Offer the existing corrective retry for contradictory source/citation selection.

    A reported symptom is not an observed infrastructure fact. Never silently clear
    a reported-error concern or replace a model-selected observation.
    """
    if (assessment.status == EvidenceStatus.PROBABLE
            and "reported_expiry_and_auth_failure" in assessment.reason_codes
            and interpretation.missing_information == ["reported_error_message"]
            and not interpretation.missing_evidence_fields and not interpretation.contradictory
            and interpretation.confidence >= CONFIDENCE_FLOOR
            and corroborative_expiry_support(interpretation, trusted, assessment)
            and diagnosis_support_details(interpretation, trusted, assessment)["abnormal_citation_count"] == 0):
        raise SemanticFailure("reported_source_and_citation_inconsistent",
            "The incident contains a reported expiry symptom, not a directly observed error code. Reconcile your missing reported_error_message concern with the incident text. Select the observed abnormal authentication field if it supports your hypothesis, and describe locked/enabled values accurately. Preserve genuine uncertainty or disagreement.",
            retryable=True, code=Failure.INSUFFICIENT_INFORMATION)


def diagnosis_error(interpretation, trusted, assessment=None):
    valid_ids = {item.result_id for item in trusted}
    if (not interpretation.evidence_ids or not set(interpretation.evidence_ids) <= valid_ids
            or len(set(interpretation.evidence_ids)) != len(interpretation.evidence_ids)
            or len({(item.evidence_id, item.field) for item in interpretation.support}) != len(interpretation.support)):
        return Failure.INVALID_OUTPUT
    observations_by_id = {item.result_id: item.observations for item in trusted}
    for citation in interpretation.support:
        observed = observations_by_id.get(citation.evidence_id, {})
        if (citation.evidence_id not in interpretation.evidence_ids or citation.field not in observed
                or type(citation.value) is not type(observed[citation.field]) or citation.value != observed[citation.field]):
            return Failure.INVALID_OUTPUT
    concerns = assessed_concerns(assessment, interpretation, trusted) if assessment is not None else []
    if assessment is not None and assessment.status == EvidenceStatus.INVALID:
        return Failure.INVALID_OUTPUT
    if assessment is not None and assessment.status == EvidenceStatus.CONTRADICTORY:
        return Failure.CONTRADICTORY_EVIDENCE
    abnormal_support = any(abnormal_field(item.field, item.value, observations_by_id[item.evidence_id]) for item in interpretation.support)
    if assessment is not None and assessment.status == EvidenceStatus.INSUFFICIENT and (interpretation.contradictory or not abnormal_support):
        return Failure.INSUFFICIENT_INFORMATION
    corroborative_support = corroborative_expiry_support(interpretation, trusted, assessment)
    if interpretation.contradictory or (assessment is not None and interpretation.hypothesis_code != Hypothesis.UNKNOWN
                                        and model_agreement(assessment, interpretation) == Agreement.DISAGREES):
        error = Failure.CONTRADICTORY_EVIDENCE
    elif not abnormal_support and not corroborative_support:
        error = Failure.INSUFFICIENT_INFORMATION if assessment is not None else Failure.CONTRADICTORY_EVIDENCE
    elif (any(item.blocking for item in concerns) if assessment is not None else bool(interpretation.missing_information or interpretation.missing_evidence_fields)):
        error = Failure.INSUFFICIENT_INFORMATION
    elif interpretation.confidence < CONFIDENCE_FLOOR:
        error = Failure.LOW_CONFIDENCE
    else:
        error = None
    if error is None and assessment is not None:
        if assessment.status == EvidenceStatus.UNSUPPORTED or interpretation.hypothesis_code == Hypothesis.UNKNOWN:
            return Failure.UNSUPPORTED
        if assessment.status == EvidenceStatus.INSUFFICIENT:
            return Failure.INSUFFICIENT_INFORMATION
        hypotheses = [interpretation.hypothesis_code] if interpretation.hypothesis_code is not None else assessment.supported_hypotheses
        supporting_tools = {SUPPORTING_TOOL[code] for code in hypotheses if code in SUPPORTING_TOOL}
        supporting_ids = {item.result_id for item in trusted if item.tool_id in supporting_tools}
        if not corroborative_support and not any(item.evidence_id in supporting_ids and abnormal_field(item.field, item.value, observations_by_id[item.evidence_id]) for item in interpretation.support):
            return Failure.INSUFFICIENT_INFORMATION
    return error


def context_assessment(context, observations):
    return assess_evidence(context.target_type, observations, scope=(context.incident.id, context.incident.target_id,
        context.correlation_id, context.target_version), reported_text=context.incident.title+" "+context.incident.description)


class DiagnosticAgent(ReasoningAgent):
    name, result_type = "diagnostic", DiagnosticAgentResult

    def __init__(self, gateway, budget, diagnose, read_evidence, logger=None):
        super().__init__(gateway, budget, logger)
        self.diagnose, self.read_evidence = diagnose, read_evidence
        self.registry = ToolRegistry()

    def run(self, context, knowledge):
        started = perf_counter()
        try:
            self.start(context)
            check_knowledge(context, knowledge, self.budget)
            tools = [tool for tool in self.registry.list_tools() if not tool.mutating and context.target_type in tool.target_types]
            plan = self.generate(DIAGNOSTIC_PLAN, context,
                diagnostic_plan_payload(incident_data(context), knowledge_data(knowledge), tools, context.target_type),
                DiagnosticPlan, tools=tools,
                semantic=lambda output: validate_choices(output.tools, tools, context.incident.target_id))
            allowed = {tool.id for tool in tools}
            # Validate the full plan before executing even its first operation.
            for choice in plan.tools:
                if choice.tool_id not in allowed or choice.target_id not in (None, context.incident.target_id):
                    return self.fail(context, started, Failure.INVALID_OUTPUT)
                self.registry.validate_parameters(choice.tool_id, choice.parameters)
            # Candidate actions are determined by the trusted registry and scoped target type.
            required = dict.fromkeys(name for tool in self.registry.list_tools()
                if tool.mutating and context.target_type in tool.target_types
                for name in required_diagnostics(tool.id, context.target_type))
            if not required.keys() <= allowed:
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            selected_tools = {choice.tool_id for choice in plan.tools}
            choices = [ToolChoice(tool_id=name) for name in required if name not in selected_tools]
            observations = []
            seen = set()
            for choice in (*plan.tools, *choices):
                if choice.tool_id in seen:
                    continue
                seen.add(choice.tool_id)
                if self.budget.remaining <= 0:
                    return self.fail(context, started, Failure.BUDGET_EXHAUSTED)
                item = self.diagnose(DiagnosticRequest(ticket_id=context.incident.id, target_id=context.incident.target_id,
                    correlation_id=context.correlation_id, expected_state_version=context.target_version,
                    tool_id=choice.tool_id, parameters=choice.parameters))
                observations.append(item)
                if item.status != ToolStatus.OK:
                    error = Failure.BUDGET_EXHAUSTED if item.error == "BUDGET_EXHAUSTED" else Failure.DIAGNOSTIC_FAILURE
                    return self.finish(context, started, DiagnosticOutput(observations=observations), error=error,
                        disposition=Disposition.ESCALATE, refs=[item.result_id])
            trusted = read_scoped_evidence(self, context, [item.result_id for item in observations])
            objective = context_assessment(context, trusted)
            def validate_interpretation(output):
                validate_diagnosis_output(output, trusted)
                selected = [item for item in trusted if item.result_id in output.evidence_ids]
                validate_reported_evidence_consistency(output, trusted, context_assessment(context, selected))
            try:
                interpretation = self.generate(DIAGNOSIS, context, {"incident": incident_data(context), "objective_assessment": objective.model_dump(mode="json"),
                    "observations": [item.model_dump(mode="json") for item in trusted], "evidence_catalogue": observation_catalogue(trusted),
                    "citation_catalogue": citation_catalogue(trusted)}, Diagnosis, observations=trusted,
                    semantic=validate_interpretation)
            except TransportFailure as exc:
                return self.finish(context, started, DiagnosticOutput(observations=trusted, assessment=objective),
                    error=exc.code, disposition=Disposition.ESCALATE, refs=objective.observed_evidence_ids)
            selected = [item for item in trusted if item.result_id in interpretation.evidence_ids]
            assessment = context_assessment(context, selected)
            agreement = model_agreement(assessment, interpretation)
            concerns = assessed_concerns(assessment, interpretation, selected)
            error = diagnosis_error(interpretation, trusted, assessment)
            self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "diagnostic_assessment",
                "agent": self.name, "ticket_id": context.incident.id, "workflow_id": context.workflow_id,
                "correlation_id": context.correlation_id, "error": error, "validation": assessment.status,
                "evidence_references": assessment.observed_evidence_ids, "decision_summary": " ".join([assessment.rule_version, assessment.status.value, agreement.value, *assessment.reason_codes, *assessment.missing_mandatory_fields])}))
            if self.gateway.diagnostic and all(value.startswith("SYN-") for value in (context.incident.id, context.workflow_id, context.correlation_id)):
                self.gateway.diagnostic.event("evidence_assessment", status=assessment.status, reasons=assessment.reason_codes,
                    agreement=agreement, missing=safe_missing_fields(interpretation, assessment), support=diagnosis_support_details(interpretation, trusted, assessment), concerns=[item.model_dump(mode="json") for item in concerns])
            if error == Failure.INVALID_OUTPUT:
                return self.fail(context, started, error)
            return self.finish(context, started, DiagnosticOutput(observations=trusted, diagnosis=interpretation, assessment=assessment, agreement=agreement, concerns=concerns),
                error=error, disposition=Disposition.ESCALATE if error else Disposition.CONTINUE,
                refs=interpretation.evidence_ids, confidence=interpretation.confidence,
                missing=interpretation.missing_information, rationale=interpretation.rationale)
        except TransportFailure as exc:
            return self.fail(context, started, exc.code)
        except (ValueError, StorageError):
            return self.fail(context, started, Failure.INVALID_OUTPUT)


def candidate_evidence(tools, category, observations, stale_tools=()):
    candidates = []
    for tool in tools:
        required = required_diagnostics(tool.id, category)
        checks = []
        for name in required:
            ids = [item.result_id for item in observations if item.tool_id == name]
            checks.append({"tool_id": name, "status": "satisfied" if ids else "stale" if name in stale_tools else "missing",
                           "evidence_ids": ids})
        candidates.append({"tool_id": tool.id, "pre_action_diagnostics": checks,
                           "post_action_verification_tools": list(required)})
    return candidates


class ResolutionAgent(ReasoningAgent):
    name, result_type = "resolution", ResolutionResult

    def __init__(self, gateway, budget, read_evidence, policy_preview, logger=None):
        super().__init__(gateway, budget, logger)
        self.read_evidence, self.policy_preview = read_evidence, policy_preview
        self.registry = ToolRegistry()

    def audit_abstention(self, context, reason, candidates, error):
        summary = {"reason": reason, "candidates": {candidate["tool_id"]: {
            check["tool_id"]: check["status"] for check in candidate["pre_action_diagnostics"]}
            for candidate in candidates}}
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "resolution_abstained",
            "agent": self.name, "ticket_id": context.incident.id, "workflow_id": context.workflow_id,
            "correlation_id": context.correlation_id, "error": error, "decision_summary": json.dumps(summary)}))

    def run(self, context, knowledge, diagnostic):
        started = perf_counter()
        try:
            self.start(context)
            cited = check_knowledge(context, knowledge, self.budget)
            if not isinstance(diagnostic, DiagnosticAgentResult) or diagnostic.status != "OK" or not diagnostic.structured or not diagnostic.structured.diagnosis:
                return self.fail(context, started, Failure.NO_ELIGIBLE_ACTION)
            tools = [tool for tool in self.registry.list_tools() if tool.mutating and context.target_type in tool.target_types]
            observations = read_scoped_evidence(self, context, [item.result_id for item in diagnostic.structured.observations])
            selected = [item for item in observations if item.result_id in diagnostic.structured.diagnosis.evidence_ids]
            assessment = context_assessment(context, selected)
            if diagnosis_error(diagnostic.structured.diagnosis, observations, assessment) is not None:
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            concerns = assessed_concerns(assessment, diagnostic.structured.diagnosis, selected)
            candidates = candidate_evidence(tools, context.target_type, observations)
            if unresolved_authorisation(concerns, observations):
                self.audit_abstention(context, "unresolved_precondition", candidates, Failure.INSUFFICIENT_INFORMATION)
                return self.fail(context, started, Failure.INSUFFICIENT_INFORMATION)
            draft = self.generate(RESOLUTION, context, {"incident": incident_data(context), "knowledge": knowledge_data(knowledge),
                "downstream_requirements": [item.model_dump(mode="json") for item in concerns],
                "observations": [item.model_dump(mode="json") for item in observations],
                "evidence_catalogue": observation_catalogue(observations), "article_catalogue": article_catalogue(cited),
                "tools": compact_tools(tools), "candidate_evidence": candidates,
                "required_verification_tools": {tool.id: required_diagnostics(tool.id, context.target_type) for tool in tools}},
                ResolutionDraft, tools=tools, observations=observations, cited=cited, semantic=lambda output: validate_resolution_output(output, tools,
                    context.incident.target_id, context.target_type, observations, cited))
            if draft.action is None:
                self.audit_abstention(context, draft.abstention_reason or "unspecified", candidates, Failure.NO_ELIGIBLE_ACTION)
                return self.fail(context, started, Failure.NO_ELIGIBLE_ACTION)
            choice = draft.action
            if (choice.tool_id not in {tool.id for tool in tools} or choice.target_id not in (None, context.incident.target_id)
                    or not draft.evidence_ids or not set(draft.evidence_ids) <= {item.result_id for item in observations}
                    or not draft.article_references or not {(item.article_id, item.version) for item in draft.article_references} <= cited
                    or set(draft.verification_tools) != set(required_diagnostics(choice.tool_id, context.target_type))):
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            # Recheck selected evidence after inference, before constructing a proposal/digest.
            current = read_scoped_evidence(self, context, draft.evidence_ids)
            previous = {item.result_id: json.dumps(item.model_dump(mode="json"), sort_keys=True) for item in observations}
            if ([item.result_id for item in current] != draft.evidence_ids or any(
                    json.dumps(item.model_dump(mode="json"), sort_keys=True) != previous.get(item.result_id) for item in current)):
                return self.fail(context, started, Failure.INVALID_OUTPUT)
            if unresolved_authorisation(concerns, current) or any(
                    EvidenceStage.VERIFICATION in item.requirement.stages and item.requirement.field.split(".")[0] not in draft.verification_tools
                    for item in concerns):
                return self.fail(context, started, Failure.INSUFFICIENT_INFORMATION)
            parameters = self.registry.validate_parameters(choice.tool_id, choice.parameters)
            proposal = ProposedAction(action_id=new_id(), plan_step_id=new_id(), ticket_id=context.incident.id,
                target_id=context.incident.target_id, correlation_id=context.correlation_id,
                tool_id=choice.tool_id, expected_state_version=context.target_version, parameters=parameters,
                evidence_ids=draft.evidence_ids, proposed_risk=draft.proposed_risk)
            policy = self.policy_preview(proposal)
            if policy.decision == Decision.DENY:
                return self.fail(context, started, Failure.NO_ELIGIBLE_ACTION)
            return self.finish(context, started, ResolutionOutput(proposal=proposal, draft=draft, policy=policy, concerns=concerns),
                disposition=Disposition.AWAIT_APPROVAL if policy.decision == Decision.REQUIRE_APPROVAL else Disposition.PROPOSE,
                refs=[*draft.evidence_ids, proposal.action_id, *(item.article_id for item in draft.article_references)],
                rationale="Proposal validated against current deterministic policy; execution remains a separate application operation")
        except TransportFailure as exc:
            return self.fail(context, started, exc.code)
        except EvidenceReferenceDenied as exc:
            if exc.details[0]["reason"] == "stale":
                candidates = candidate_evidence(tools, context.target_type, exc.current_observations, exc.stale_tools)
                self.audit_abstention(context, "stale_evidence", candidates, Failure.INVALID_OUTPUT)
            return self.fail(context, started, Failure.INVALID_OUTPUT)
        except (ValueError, StorageError):
            return self.fail(context, started, Failure.INVALID_OUTPUT)


class ValidationAgent(AgentBase):
    name, result_type = "validation", ValidationAgentResult

    def __init__(self, budget, read_action, read_evidence, verify, diagnose, logger=None):
        super().__init__(budget, logger)
        self.read_action, self.read_evidence, self.verify, self.diagnose = read_action, read_evidence, verify, diagnose

    def run(self, context, action_id, evidence_ids=None):
        started = perf_counter()
        try:
            self.start(context)
            action = self.read_action(context, action_id)
            if evidence_ids is None:
                results = []
                for tool in required_diagnostics(action.tool_id, context.target_type):
                    if self.budget.remaining <= 0:
                        return self.fail(context, started, Failure.BUDGET_EXHAUSTED)
                    results.append(self.diagnose(DiagnosticRequest(ticket_id=context.incident.id,
                        target_id=context.incident.target_id, correlation_id=context.correlation_id,
                        expected_state_version=context.target_version, tool_id=tool)))
                evidence_ids = [item.result_id for item in results]
            else:
                evidence_ids = VerificationSpec(action_id=action_id, evidence_ids=evidence_ids).evidence_ids
                results = self.read_evidence(context, evidence_ids)
            verification = self.verify(VerificationSpec(action_id=action_id, evidence_ids=evidence_ids))
            return self.finish(context, started, ValidationOutput(verification=verification, observations=results),
                error=None if verification.passed else Failure.VERIFICATION_FAILURE,
                disposition=Disposition.RESOLVE if verification.passed else Disposition.ESCALATE,
                refs=[action_id, verification.id, *verification.evidence_ids],
                rationale="Independent persisted verification passed" if verification.passed else "Independent verification failed")
        except TransportFailure as exc:
            return self.fail(context, started, exc.code)
        except (ValueError, StorageError):
            return self.fail(context, started, Failure.VERIFICATION_FAILURE)
