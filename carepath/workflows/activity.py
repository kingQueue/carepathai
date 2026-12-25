"""The plain-language log of a workflow: one entry for each stage and each review decision.

It says what happened and what was decided, for a person who does not read JSON. Entries are
stored with the workflow. The server log gets the same sentences without the details, because the
details can name a condition or medication. A failure here never stops a workflow."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from functools import wraps

from django.core.exceptions import ValidationError
from django.db import DatabaseError
from langgraph.errors import GraphInterrupt

from carepath.models import WorkflowActivity, WorkflowRun

logger = logging.getLogger("carepath.activity")
Report = tuple[str, list[str], bool]  # message, details, needs a person's attention

STAGE_TITLES = {
    "coordinator": "Outline the work",
    "evidence_researcher": "Find the hospital policies",
    "care_operations": "Check the record and write the plan",
    "governance_gate": "Check the evidence and policy conflicts",
    "best_practice_writer": "Draft a best practice",
    "persist_best_practices": "Store the best practice",
    "safety_reviewer": "Review the plan for safety",
    "revise_operations_plan": "Correct the plan",
    "clarification_coordinator": "List the open questions",
    "discharge_document_writer": "Write the discharge document",
}
CHECKPOINT_TITLES = {
    "patient_id": "patient",
    "request": "request",
    "coordinator_plan": "outline",
    "evidence_research": "evidence",
    "operations_plan": "care plan",
    "policy_conflicts": "policy choice",
    "best_practice_proposal": "best practice",
    "safety_review": "safety review",
    "discharge_questions": "open questions",
}


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _verb(number: int, one: str, many: str) -> str:
    return one if number == 1 else many


def _coordinator(state: dict, update: dict) -> Report:
    return (
        "Outlined the work and chose what to search the policies for.",
        [
            update["coordinator_plan"]["objective"],
            f"Policy search: {update['coordinator_plan']['retrieval_query']}",
        ],
        False,
    )


def _evidence(state: dict, update: dict) -> Report:
    found = update["retrieved_evidence"]
    if not found:
        return "No hospital policy was found for this request.", [], True
    added = sum(bool(item.get("added_by_rule")) for item in found)
    message = f"Found {_count(len(found), 'policy section')}"
    message += (
        f", {added} of them chosen by fixed rules from the patient's record." if added else "."
    )
    return message, [f"{item['document_title']}: {item['section_title']}" for item in found], False


def _plan_message(plan: dict) -> str:
    fixed = sum(bool(item.get("rule_id")) for item in plan["actions"])
    extra = len(plan["actions"]) - fixed
    flags = len(plan["medication_safety_flags"])
    return (
        f"The plan has {_count(len(plan['actions']), 'action')}: {fixed} from fixed hospital rules "
        f"and {extra} written by the model. "
        + (
            f"{_count(flags, 'medication risk')} flagged."
            if flags
            else "No medication risk flagged."
        )
    )


def _plan_details(plan: dict) -> list[str]:
    return [
        *(
            f"{'Rule' if item.get('rule_id') else 'Model'}: {item['action']}"
            for item in plan["actions"]
        ),
        *(
            f"Medication risk: {', '.join(item['medications'])}. {item['concern']}"
            for item in plan["medication_safety_flags"]
        ),
    ]


def _operations(state: dict, update: dict) -> Report:
    failed = [item["name"].replace("_", " ") for item in update["tool_trace"] if not item["ok"]]
    message = _plan_message(update["operations_plan"])
    if failed:
        message = (
            f"{_count(len(failed), 'record check')} failed, so patient data is missing. {message}"
        )
    return (
        message,
        [
            *(f"Failed: {name}" for name in failed),
            *_plan_details(update["operations_plan"]),
        ],
        bool(failed),
    )


def _revision(state: dict, update: dict) -> Report:
    before = {item["action"] for item in state["operations_plan"]["actions"]}
    after = {item["action"] for item in update["operations_plan"]["actions"]}
    changes = [
        *(f"Added: {text}" for text in sorted(after - before)),
        *(f"Removed: {text}" for text in sorted(before - after)),
    ]
    return (
        "Applied the safety corrections. " + _plan_message(update["operations_plan"]),
        changes or ["No action changed."],
        False,
    )


def _governance(state: dict, update: dict) -> Report:
    checks = update["evidence_sufficiency"].get("checks", [])
    missing = [item["label"] for item in checks if not item["present"]]
    conflicts = update["policy_conflicts"]
    message = f"{len(checks) - len(missing)} of {len(checks)} kinds of evidence are present. "
    message += (
        f"{_count(len(conflicts), 'possible policy conflict')} found."
        if conflicts
        else "No policy conflict found."
    )
    return (
        message,
        [
            *(f"Missing: {item}" for item in missing),
            *(f"Conflict: {item['explanation']}" for item in conflicts),
        ],
        bool(missing or conflicts),
    )


def _safety(state: dict, update: dict) -> Report:
    review = update["safety_review"]
    problems = [*review["unsupported_claims"], *review["required_changes"]]
    details = [
        *(f"Must change: {item}" for item in problems),
        *(f"Note: {item}" for item in review["concerns"]),
    ]
    if not problems and review["safe_to_draft"]:
        return "The safety reviewer approved the plan.", details, False
    if not problems:
        return "The safety reviewer did not approve the plan and gave no correction.", details, True
    message = f"The safety reviewer asked for {_count(len(problems), 'change')}. "
    message += (
        "The plan was already corrected once, so a clinician must settle this."
        if state.get("plan_revisions")
        else "The plan is corrected next."
    )
    return message, details, True


def _questions(state: dict, update: dict) -> Report:
    questions = update["discharge_questionnaire"]["questions"]
    if not questions:
        return "No question is open for the clinician.", [], False
    number = len(questions)
    return (
        f"{_count(number, 'question')} {_verb(number, 'is', 'are')} open for the clinician.",
        [item["question"] for item in questions],
        False,
    )


def _document(state: dict, update: dict) -> Report:
    omitted = update["discharge_document"]["omitted_item_count"]
    message = "Wrote and encrypted the discharge document. A clinician must review it."
    if omitted:
        message += f" It leaves out {_count(omitted, 'unanswered question')}."
    if not state["safety_review"]["safe_to_draft"]:
        return (
            message + " The safety review did not approve the plan; the document says so.",
            [],
            True,
        )
    return message, [], False


def _proposals(state: dict, update: dict) -> Report:
    number = len(update["best_practice_proposals"]["proposals"])
    return f"Drafted {_count(number, 'best practice')} from the custom direction.", [], False


def _stored(state: dict, update: dict) -> Report:
    number = len(update["best_practice_save_results"])
    return f"Stored {_count(number, 'approved best practice')}.", [], False


REPORTS: dict[str, Callable[[dict, dict], Report]] = {
    "coordinator": _coordinator,
    "evidence_researcher": _evidence,
    "care_operations": _operations,
    "governance_gate": _governance,
    "best_practice_writer": _proposals,
    "persist_best_practices": _stored,
    "safety_reviewer": _safety,
    "revise_operations_plan": _revision,
    "clarification_coordinator": _questions,
    "discharge_document_writer": _document,
}


def record(
    workflow_id,
    stage: str,
    title: str,
    message: str = "",
    *,
    details: list[str] | None = None,
    status: str = WorkflowActivity.Status.DONE,
) -> WorkflowActivity | None:
    try:
        run = WorkflowRun.objects.filter(pk=workflow_id).first()
        if run is None:
            return None
        entry = WorkflowActivity.objects.create(
            workflow=run, stage=stage, title=title, message=message, details=details or [],
            status=status,
        )  # fmt: skip
    except (DatabaseError, ValidationError, ValueError) as exc:
        logger.warning("Activity entry for %s was not stored: %s", stage, type(exc).__name__)
        return None
    if message:
        logger.info("workflow %s | %s | %s", workflow_id, title, message)
    return entry


def _finish(entry: WorkflowActivity | None, started: float, status: str, report: Report) -> None:
    if entry is None:
        return
    entry.message, entry.details, _ = report
    entry.status, entry.seconds = status, round(time.monotonic() - started, 1)
    logger.info(
        "workflow %s | %s | %s (%.1f s)",
        entry.workflow_id, entry.title, entry.message, entry.seconds,
    )  # fmt: skip
    try:
        entry.save(update_fields=["message", "details", "status", "seconds"])
    except DatabaseError as exc:
        logger.warning("Activity entry was not updated: %s", type(exc).__name__)


def logged(stage: str, node: Callable[[dict], dict]) -> Callable[[dict], dict]:
    """The graph node, with an entry that shows it running and then what it did."""

    @wraps(node)
    def run(state):
        started = time.monotonic()
        entry = record(
            state["workflow_id"], stage, STAGE_TITLES[stage], status=WorkflowActivity.Status.RUNNING
        )
        try:
            update = node(state)
        except GraphInterrupt:
            raise
        except Exception as exc:
            _finish(
                entry, started, WorkflowActivity.Status.FAILED,
                (
                    f"This step failed and the workflow stopped ({type(exc).__name__}).",
                    [str(exc)[:500]],
                    True,
                ),
            )  # fmt: skip
            raise
        if entry is not None:
            try:
                report = REPORTS[stage](state, update)
            except (KeyError, TypeError, AttributeError) as exc:
                logger.warning("Activity report for %s failed: %s", stage, type(exc).__name__)
                report = ("Finished.", [], False)
            retries = sum(
                item.get("purpose") == "retry" for item in update.get("token_usage_history", [])
            )
            if retries:
                report = (
                    report[0],
                    [
                        *report[1],
                        "The model checked its first answer, found a problem and answered again.",
                    ],
                    report[2],
                )
            status = (
                WorkflowActivity.Status.ATTENTION if report[2] else WorkflowActivity.Status.DONE
            )
            _finish(entry, started, status, report)
        return update

    return run


def record_decision(run: WorkflowRun, checkpoint: str, *, automatic: bool, edited: bool) -> None:
    title = CHECKPOINT_TITLES.get(checkpoint, checkpoint.replace("_", " "))
    details = []
    status = WorkflowActivity.Status.DONE
    if not automatic:
        message = f"A person {'changed and approved' if edited else 'approved'} the {title}."
    elif checkpoint == "policy_conflicts":
        message = (
            "Continued automatically with the listed policy that has the shortest follow-up "
            "window. A clinician must confirm this choice."
        )
        status = WorkflowActivity.Status.ATTENTION
    elif checkpoint == "discharge_questions":
        questions = run.checkpoint_json.get("questions", [])
        message = "Continued automatically. No answer was made up."
        if questions:
            message = (
                f"Continued automatically with {_count(len(questions), 'question')} left "
                "unanswered. No answer was made up."
            )
            status = WorkflowActivity.Status.ATTENTION
    else:
        message = f"Continued automatically with the {title} as written. No person reviewed it."
    record(
        run.pk, f"review:{checkpoint}", f"Review the {title}", message,
        details=details, status=status,
    )  # fmt: skip


def serialize_activity(run: WorkflowRun) -> dict:
    return {
        "workflow_id": str(run.id),
        "status": run.status,
        "automatic": run.automatic,
        "entries": [
            {
                "id": entry.pk,
                "stage": entry.stage,
                "title": entry.title,
                "message": entry.message,
                "details": entry.details,
                "status": entry.status,
                "seconds": entry.seconds,
                "at": entry.created_at.isoformat(),
            }
            for entry in run.activity.all()
        ],
    }
