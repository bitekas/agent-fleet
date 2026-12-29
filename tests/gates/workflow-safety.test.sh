#!/usr/bin/env bash
# workflow-safety gate: every workflow triggers on push and workflow_dispatch only,
# never on pull_request or pull_request_target; every job runs on one of the two
# self-hosted label sets; read-only permissions; no secret; no job may take longer than
# the Linux runner lets it. The rules, their reasons,
# the negative control and the exit codes are in gates.py (check_workflow_safety and
# its header).
exec python3 "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/gates.py" workflow-safety
