from resolveai.models.domain import FailureFixture, Incident, Model, ScenarioFixture, SimulatedTarget, TargetState
from resolveai.storage.database import Conflict, Database, Denied, NotFound


class SimulatorControls(Model):
    suspicious: bool = False
    shared: bool = False
    cpu_service_caused: bool = False
    missing_information: bool = False
    failure: FailureFixture | None = None


def load_incident(connection, ticket_id):
    row = connection.execute("SELECT payload FROM incidents WHERE id=?", (ticket_id,)).fetchone()
    if not row:
        raise NotFound("Incident unavailable")
    return Incident.model_validate_json(row["payload"])


def load_target(connection, incident, target_id):
    if incident.target_id != target_id:
        raise Denied("Ticket target mismatch")
    row = connection.execute("SELECT payload FROM simulated_targets WHERE id=?", (target_id,)).fetchone()
    if not row:
        raise NotFound("Simulated target unavailable")
    target = SimulatedTarget.model_validate_json(row["payload"])
    if target.owner != incident.caller:
        raise Denied("Synthetic ownership mismatch")
    return target


def controls(connection, target_id):
    row = connection.execute("SELECT payload FROM simulation_controls WHERE target_id=?", (target_id,)).fetchone()
    if not row:
        raise Denied("Target not registered by simulation administrator")
    return SimulatorControls.model_validate_json(row["payload"])


def mutate_target(connection, target, patch):
    state = TargetState.model_validate({**target.state.model_dump(), **patch})
    updated = SimulatedTarget.model_validate({**target.model_dump(), "state": state.model_dump(), "version": target.version+1})
    changed = connection.execute("UPDATE simulated_targets SET version=?,payload=? WHERE id=? AND version=?",
                                 (updated.version, updated.model_dump_json(), target.id, target.version))
    if changed.rowcount != 1:
        raise Conflict("Target state changed")
    return updated


class SimulatorAdmin:
    """Trusted fixture setup interface, separate from tool dispatch."""
    def __init__(self, db: Database):
        self.db = db
        db.initialize_tools()

    def initialize(self, ticket_id, target: SimulatedTarget, settings: SimulatorControls | None = None):
        target = SimulatedTarget.model_validate(target.model_dump())
        settings = SimulatorControls.model_validate((settings or SimulatorControls()).model_dump())
        with self.db.transaction() as connection:
            incident = load_incident(connection, ticket_id)
            if incident.target_id != target.id or incident.caller != target.owner:
                raise Denied("Ticket target mismatch")
            if connection.execute("SELECT 1 FROM simulated_targets WHERE id=?", (target.id,)).fetchone():
                raise Conflict("Target already initialized")
            connection.execute("INSERT INTO simulated_targets VALUES(?,?,?)",
                               (target.id, target.version, target.model_dump_json()))
            connection.execute("INSERT INTO simulation_controls VALUES(?,?)",
                               (target.id, settings.model_dump_json()))

    def initialize_fixture(self, ticket_id, fixture: ScenarioFixture):
        # Cause metadata is derived from trusted curated fixture lineage, not labels.
        self.initialize(ticket_id, fixture.target, SimulatorControls(
            cpu_service_caused=fixture.lineage in {"worker-saturation", "cpu-critical"},
            missing_information=bool(fixture.missing_information), failure=fixture.failure))

    def reset_fixture(self, ticket_id, fixture: ScenarioFixture):
        self.reset(ticket_id, fixture.target, SimulatorControls(
            cpu_service_caused=fixture.lineage in {"worker-saturation", "cpu-critical"},
            missing_information=bool(fixture.missing_information), failure=fixture.failure))

    def reset(self, ticket_id, initial: SimulatedTarget, settings: SimulatorControls | None = None):
        """Restore initial state with a new version; old evidence/approvals stay invalid."""
        with self.db.transaction() as connection:
            incident = load_incident(connection, ticket_id)
            target = load_target(connection, incident, initial.id)
            if initial.type != target.type or initial.owner != target.owner or initial.privileged != target.privileged or initial.criticality != target.criticality:
                raise Denied("Reset cannot change identity or risk metadata")
            mutate_target(connection, target, initial.state.model_dump())
            connection.execute("UPDATE simulation_controls SET payload=? WHERE target_id=?",
                               ((settings or SimulatorControls()).model_dump_json(), target.id))
