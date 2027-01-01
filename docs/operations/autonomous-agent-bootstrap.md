# Autonomous operations bootstrap

## Objective
Make repository maintenance resumable and unattended while preserving the project's no-merge/no-deploy boundary.

## Current state
The repository already has scheduled GitHub Actions audits and research workflows. Those workflows can inspect and test repository state, but they do not by themselves provide an AI coding agent that can diagnose failures, edit files, and open Draft PRs.

## Required activation dependency
A repository-authorized coding-agent runner must be connected to this repository. It must support:
- scheduled or queue-triggered execution;
- reading issues, PRs, workflow runs and logs;
- editing a branch and opening Draft PRs;
- using a repository instruction file (`AGENTS.md`);
- bounded retries and durable task handoff;
- GitHub Actions permissions limited to contents/pull-requests/issues as needed.

The runner's model credential must be stored in GitHub Actions/organization secrets, never committed or pasted into chat. The exact secret name and workflow syntax must come from the selected runner's official integration instructions; do not guess them.

## Autonomous operating window
After the runner is configured, schedule work in the user's requested overnight window (00:00–10:00 China Standard Time), with bounded parallelism. Keep audit/test jobs separate from production data collection. Resume unfinished tasks from GitHub issues/PRs/artifacts.

## Approval boundary
The agent may create branches, edit code/tests/docs, run checks, and open Draft PRs. It must not merge, deploy, alter production settings, or launch formal full-market/full-history collection. Human approval remains required for those actions.

## Activation status
- [x] Repository-wide agent operating contract added in `AGENTS.md`.
- [ ] Select and connect an AI coding-agent runner.
- [ ] Add its official, verified workflow integration and secret configuration.
- [ ] Run a supervised pilot on one shared defect, then enable the unattended schedule.
- [ ] Verify that a failed run resumes without duplicate work and that safety boundaries hold.

Until the runner integration is installed and verified, this bootstrap is not a claim that autonomous code repair is active.
