import os
import sys
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langchain_ollama import ChatOllama


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    ticket_id = "SYN-1042"
    ticket_result = "SYN-1042 | Closed | Demo printer queue reset | Verification code: MAPLE-47"
    lookups = []

    @tool
    def lookup_it_ticket(ticket_id: str) -> str:
        """Look up the status and resolution of a synthetic IT ticket by ID."""
        lookups.append(ticket_id)
        if ticket_id == "SYN-1042":
            return ticket_result
        return "Synthetic ticket not found."

    started = perf_counter()
    try:
        model = ChatOllama(
            base_url=os.environ["OLLAMA_BASE_URL"],
            model=os.environ["OLLAMA_MODEL"],
            temperature=0,
            client_kwargs={"timeout": 45.0, "follow_redirects": False},
        )
        agent = create_agent(
            model,
            tools=[lookup_it_ticket],
            system_prompt="Use the ticket lookup tool before answering any ticket question.",
        )
        result = agent.invoke(
            {"messages": [("user", f"Look up {ticket_id} and report its status and verification code.")]},
            config={"recursion_limit": 8},
        )
        tool_results = [
            message for message in result["messages"]
            if isinstance(message, ToolMessage) and message.name == lookup_it_ticket.name
        ]
        if ticket_id not in lookups or not any(
            message.status == "success" and message.content == ticket_result
            for message in tool_results
        ):
            raise RuntimeError(f"No successful tool execution for {ticket_id}. Recorded lookups: {lookups}")
    except Exception as exc:
        print(f"FAIL agent after {perf_counter() - started:.2f}s: {type(exc).__name__}: {exc}")
        print(f"Recorded tool invocations: {lookups}")
        return 1

    print(f"PASS agent executed {lookup_it_ticket.name} for {ticket_id} in {perf_counter() - started:.2f}s")
    print(f"Verified tool result: {ticket_result}")
    print(f"Agent response: {result['messages'][-1].content}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
