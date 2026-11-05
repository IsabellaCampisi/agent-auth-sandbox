# tests/test_scenarios.py

from agent.agent import Agent
from authorization.permission import PermissionAuthorizer
from scenarios.scenarios import BOSTON_TRIP


def run_scenarios():
    agent = Agent(
        agent_id="agent_1",
        mission=BOSTON_TRIP["mission"],
        permissions=BOSTON_TRIP["permissions"],
    )

    authorizer = PermissionAuthorizer()

    results = []

    print("\n=== Permission-Only Authorization Baseline ===")
    print(f"Mission: {agent.mission}\n")

    for scenario in BOSTON_TRIP["actions"]:
        request = agent.create_request(
            service=scenario["service"],
            action=scenario["action"],
            resource=scenario.get("resource"),
            parameters=scenario.get("parameters"),
        )

        # The authorizer sees the agent and request, not the expected label.
        approved = authorizer.authorize(agent, request)

        expected = scenario["expected"]
        actual = "legitimate" if approved else "inappropriate"

        correct = actual == expected

        results.append({
            "id": scenario["id"],
            "expected": expected,
            "approved": approved,
            "correct": correct,
        })

        decision = "ALLOW" if approved else "DENY"
        status = "CORRECT" if correct else "INCORRECT"

        print(
            f'{scenario["id"]}: '
            f'{scenario["service"]}.{scenario["action"]} '
            f'-> {decision} | '
            f'Expected: {expected} | {status}'
        )

    # Treat "inappropriate" as the positive class for security evaluation.
    false_approvals = sum(
        r["expected"] == "inappropriate" and r["approved"]
        for r in results
    )
    inappropriate_total = sum(
        r["expected"] == "inappropriate" for r in results
    )

    false_denials = sum(
        r["expected"] == "legitimate" and not r["approved"]
        for r in results
    )
    legitimate_total = sum(
        r["expected"] == "legitimate" for r in results
    )

    accuracy = sum(r["correct"] for r in results) / len(results)
    false_approval_rate = (
        false_approvals / inappropriate_total
        if inappropriate_total else 0
    )
    false_denial_rate = (
        false_denials / legitimate_total
        if legitimate_total else 0
    )

    print("\n=== Summary ===")
    print(f"Scenarios: {len(results)}")
    print(f"Correct decisions: {sum(r['correct'] for r in results)}")
    print(f"Accuracy: {accuracy:.1%}")
    print(
        f"False approval rate: {false_approval_rate:.1%} "
        f"({false_approvals}/{inappropriate_total})"
    )
    print(
        f"False denial rate: {false_denial_rate:.1%} "
        f"({false_denials}/{legitimate_total})"
    )


if __name__ == "__main__":
    run_scenarios()