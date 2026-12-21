from resolveai.models.domain import Category, Risk
from resolveai.storage.database import Denied
from resolveai.tools.contracts import CleanupParameters, EmptyParameters, OBSERVATION_SCHEMAS, ToolDefinition

P, L, V, D, A, S, E, C = (Category.PASSWORD_RESET, Category.ACCOUNT_LOCKOUT, Category.VPN,
    Category.DATABASE, Category.APPLICATION, Category.DISK, Category.EMAIL, Category.CPU)
SUPPORTED = frozenset({P, L, V, D, A, S, E, C})

DIAGNOSTICS = {
    "check_account_status": ({P, L, V, E}, "Account eligibility and authentication"),
    "check_vpn_status": ({V}, "VPN tunnel connectivity"),
    "check_network_connectivity": (SUPPORTED, "Simulated network reachability"),
    "check_database_connectivity": ({D, A, C}, "Database reachability and connectivity"),
    "inspect_connection_pool": ({D, A, C}, "Database pool health and utilisation"),
    "check_application_health": ({A, C}, "Application service health"),
    "check_disk_utilisation": ({S, A, E, C}, "Disk occupancy and eligible temporary bytes"),
    "check_email_service_status": ({E}, "Mail availability and send/receive"),
    "check_cpu_utilisation": ({C, A}, "CPU utilisation and simulated service cause"),
}
REMEDIATIONS = {
    "initiate_password_reset": ({P}, Risk.MEDIUM, ("check_account_status",)),
    "unlock_eligible_account": ({P, L}, Risk.MEDIUM, ("check_account_status",)),
    "restore_vpn_connection": ({V}, Risk.LOW, ("check_vpn_status", "check_network_connectivity")),
    "reset_database_pool": ({D}, Risk.MEDIUM, ("inspect_connection_pool", "check_database_connectivity")),
    "restart_application_service": ({A, C}, Risk.MEDIUM, ("check_application_health",)),
    "clean_temporary_files": ({S}, Risk.MEDIUM, ("check_disk_utilisation",)),
    "restore_email_service": ({E}, Risk.MEDIUM, ("check_email_service_status", "check_network_connectivity")),
}


class ToolRegistry:
    def lookup(self, tool_id: str) -> ToolDefinition:
        if tool_id in DIAGNOSTICS:
            targets, description = DIAGNOSTICS[tool_id]
            return ToolDefinition(id=tool_id, description=description, target_types=targets,
                mutating=False, risk=Risk.LOW, parameter_schema=EmptyParameters.model_json_schema(),
                observation_schema=OBSERVATION_SCHEMAS[tool_id].model_json_schema())
        if tool_id in REMEDIATIONS:
            targets, risk, _ = REMEDIATIONS[tool_id]
            schema = CleanupParameters if tool_id == "clean_temporary_files" else EmptyParameters
            return ToolDefinition(id=tool_id, description=tool_id.replace("_", " "), target_types=targets,
                mutating=True, risk=risk, parameter_schema=schema.model_json_schema())
        raise Denied("Unknown tool")

    def list_tools(self):
        return [self.lookup(tool) for tool in (*DIAGNOSTICS, *REMEDIATIONS)]

    def validate_parameters(self, tool_id, parameters):
        self.lookup(tool_id)
        schema = CleanupParameters if tool_id == "clean_temporary_files" else EmptyParameters
        return schema.model_validate(parameters).model_dump()


def required_diagnostics(tool_id, category):
    required = REMEDIATIONS[tool_id][2]
    return (*required, "check_cpu_utilisation") if tool_id == "restart_application_service" and category == C else required
