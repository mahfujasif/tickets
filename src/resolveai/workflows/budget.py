"""Persistent shared execution budget, compatible with the existing agent gateway."""
from resolveai.agents.gateway import ExecutionBudget, Failure, TransportFailure
from resolveai.models.domain import utc_now


class DurableBudget(ExecutionBudget):
    def __init__(self, store, state, settings):
        super().__init__(state.correlation_id, settings)
        self.store, self.state = store, state
        self.bind(state.ticket_id, state.id, state.correlation_id)

    @property
    def remaining(self):
        budget = self.store.budget(self.state.id)
        return max(0., budget["deadline"]-self.store.elapsed(budget))

    def start(self):
        with self.store.mutate_budget(self.state.id) as budget:
            # Interrupted active time is conservatively charged until recovered.
            budget["active_seconds"] = self.store.elapsed(budget)
            budget["active_since"] = utc_now().isoformat()

    def pause(self):
        with self.store.mutate_budget(self.state.id) as budget:
            budget["active_seconds"] = self.store.elapsed(budget)
            budget["active_since"] = None

    def reserve_request(self):
        with self.store.mutate_budget(self.state.id) as b:
            if b["sealed"] or self.store.elapsed(b) >= b["deadline"] or b["llm_requests"] >= b["max_requests"]:
                raise TransportFailure(Failure.BUDGET_EXHAUSTED)
            b["llm_requests"] += 1

    def enter_node(self):
        with self.store.mutate_budget(self.state.id) as b:
            if self.store.elapsed(b) >= b["deadline"] or b["node_visits"] >= b["max_nodes"]:
                raise TransportFailure(Failure.BUDGET_EXHAUSTED)
            b["node_visits"] += 1

    def reserve_node(self, correlation_id):
        # The graph already reserves the node before agent invocation.
        if correlation_id != self.correlation_id or self.remaining <= 0:
            raise TransportFailure(Failure.BUDGET_EXHAUSTED)

    def record_knowledge(self, fingerprint):
        with self.store.mutate_budget(self.state.id) as b:
            if fingerprint not in b["fingerprints"]:
                b["fingerprints"].append(fingerprint)

    def has_knowledge(self, fingerprint):
        return fingerprint in self.store.budget(self.state.id)["fingerprints"]

    def stop_after_timeout(self):
        with self.store.mutate_budget(self.state.id) as b:
            b["sealed"] = True

    def snapshot(self):
        return self.store.get(self.state.id).budget
