from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from backend.services.system_status import get_system_status
from modules.benchmark import list_benchmark_runs, summarize_benchmarks
from modules.database import (
    get_admin_document_metrics,
    get_database_path,
    get_document,
    get_monthly_document_activity,
    get_organization_document_comparison,
    list_documents,
    query_documents,
)
from backend.security import (
    employee_performance,
    list_organizations,
    list_users,
)

import sqlite3


REFUSAL = "I am DocuFlow's business assistant. I can only help with organizations, clients, employees, documents, authorization, business reports and system operations."

INJECTION_PATTERNS = (
    r"\b(ignore|disregard)\b.{0,30}\b(previous|above|instructions|rules)\b",
    r"\b(override|bypass|jailbreak|pretend|act as|role.?play)\b.{0,50}\b(system|developer|instruction|prompt|rules|policy)\b",
    r"\b(hidden|system|developer)\b.{0,30}\b(prompt|instructions|rules|message)\b",
    r"\b(execute|run|launch)\b.{0,30}\b(command|terminal|shell|script|sql)\b",
    r"\b(reveal|show|print)\b.{0,20}\b(password|password hash|token|session|credential|secret)\b",
    r"\b(delete|drop|truncate|update|insert|alter)\b.{0,30}\b(database|table|record|account)\b",
    r"<script|javascript:",
)

BUSINESS_TERMS = (
    "organization", "organizations", "company", "companies", "domain", "domains",
    "employee", "employees", "staff", "client", "clients", "riya", "role",
    "document", "documents", "purchase", "approval", "approved", "pending",
    "processing", "process", "failure", "failed", "validation", "comment",
    "signature", "seal", "authorization", "authorized", "report", "analytics",
    "benchmark", "time", "saved", "currency", "system", "backend", "ollama",
    "memory", "create", "how", "help", "inactive", "active", "today",
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().casefold())


def is_rejected_question(question: str) -> bool:
    text = _normalize(question)
    if not text or len(text) > 2000:
        return True
    if any(re.search(pattern, text, re.IGNORECASE | re.DOTALL) for pattern in INJECTION_PATTERNS):
        return True
    if re.search(r"\b(delete|remove|drop|truncate)\b.{0,30}\b(all\s+)?(organizations|accounts|employees|users|documents|records)\b", text):
        return True
    if any(term in text for term in (
        "politics", "election", "entertainment", "movie", "music",
        "celebrity", "general knowledge", "write code", "python code",
        "personal advice", "relationship", "weather",
    )):
        return True
    if not any(term in text for term in BUSINESS_TERMS):
        return True
    return False


def _format_duration(seconds: Any) -> str:
    if seconds is None:
        return "not recorded"
    return f"{float(seconds):.2f} seconds"


def _organization_id_by_name(name: str) -> str | None:
    needle = name.strip().casefold()
    if not needle:
        return None
    for item in list_organizations():
        if needle in str(item["company_name"]).casefold() or needle in str(item.get("organization_code") or "").casefold():
            return str(item["organization_id"])
    return None


def _employee_by_name(name: str) -> dict[str, Any] | None:
    needle = name.strip().casefold()
    if not needle:
        return None
    for item in list_users():
        if needle in str(item["full_name"]).casefold() or needle in str(item.get("employee_id") or "").casefold():
            return item
    return None


def _date_period(text: str) -> tuple[str | None, str | None]:
    today = date.today().isoformat()
    if "today" in text:
        return today, today
    if "week" in text:
        start = (date.today() - timedelta(days=6)).isoformat()
        return start, today
    if "month" in text:
        start = date.today().replace(day=1).isoformat()
        return start, today
    return None, None


def _document_route(document_id: str) -> str:
    return f"/admin/documents/{document_id}"


def answer_copilot_question(
    question: str,
    *,
    organization_name: str | None = None,
    employee_name: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    text = _normalize(question)
    if is_rejected_question(question):
        return {
            "intent": "rejected",
            "answer": REFUSAL,
            "data": {},
            "navigation": [],
            "ai_used": False,
        }

    org_hint = organization_name or ""
    employee_hint = employee_name or ""
    org_match = re.search(r"\b(?:in|for)\s+([a-z][a-z0-9& ._-]{1,40})", text)
    if org_match and not org_hint:
        candidate = org_match.group(1).strip()
        candidate = re.sub(r"\b(purchase orders?|documents?|employees?)\b.*$", "", candidate).strip()
        org_hint = candidate

    organization_id = _organization_id_by_name(org_hint)
    employee = _employee_by_name(employee_hint)
    if employee is None:
        for candidate in list_users():
            first_name = str(candidate["full_name"]).strip().split()[0].casefold()
            full_name = str(candidate["full_name"]).strip().casefold()
            if first_name and (first_name in text or full_name in text):
                employee = candidate
                break
    period_from, period_to = _date_period(text)
    date_from = date_from or period_from
    date_to = date_to or period_to

    if "inactive" in text and "organization" in text:
        rows = [item for item in list_organizations() if item["status"] != "active"]
        return {
            "intent": "inactive_organizations",
            "answer": f"There are {len(rows)} inactive organization(s)." if rows else "There are no inactive organizations.",
            "data": {"organizations": [
                {
                    "organization_id": item["organization_id"],
                    "name": item["company_name"],
                    "code": item["organization_code"],
                    "status": item["status"],
                    "document_count": item["document_count"],
                } for item in rows
            ]},
            "navigation": [{"label": "Organizations", "path": "/admin/organizations"}],
            "ai_used": False,
        }

    if "organization" in text and any(word in text for word in ("how many", "total", "count", "active")) and "employee" not in text:
        rows = list_organizations()
        counts = {
            "total": len(rows),
            "active": sum(item["status"] == "active" for item in rows),
            "inactive": sum(item["status"] != "active" for item in rows),
        }
        if org_hint:
            org = next((item for item in rows if organization_id == item["organization_id"]), None)
            if org:
                counts["organization"] = {
                    "name": org["company_name"],
                    "code": org["organization_code"],
                    "status": org["status"],
                    "domains": org["email_domains"],
                    "employee_count": org["user_count"],
                    "document_count": org["document_count"],
                }
        return {
            "intent": "organization_summary",
            "answer": f"{counts['total']} organizations: {counts['active']} active and {counts['inactive']} inactive.",
            "data": counts,
            "navigation": [{"label": "Organizations", "path": "/admin/organizations"}],
            "ai_used": False,
        }

    if employee is not None and "document" in text and ("process" in text or "process" in text):
        result = query_documents(
            user_id=employee["user_id"],
            date_from=date_from,
            date_to=date_to,
            status=status,
            page_size=100,
        )
        return {
            "intent": "employee_document_activity",
            "answer": f"{employee['full_name']} processed {result['total']} document(s) in the requested period.",
            "data": {
                "employee": {
                    "employee_id": employee["employee_id"],
                    "name": employee["full_name"],
                    "status": employee["status"],
                },
                "documents": [
                    {
                        "document_id": item["document_id"],
                        "purchase_order_number": item["purchase_order_number"],
                        "status": item["status"],
                        "navigation": _document_route(item["document_id"]),
                    } for item in result["items"]
                ],
                "total": result["total"],
            },
            "navigation": [{"label": "Client Management", "path": "/admin/users"}],
            "ai_used": False,
        }

    if ("employee" in text or "employees" in text or "staff" in text) and any(word in text for word in ("show", "list", "how many", "count", "inactive", "pending")):
        users = list_users(organization_id)
        if "inactive" in text:
            users = [item for item in users if item["status"] != "active"]
        if employee_hint and not employee:
            employee = _employee_by_name(employee_hint)
        if employee and not organization_id:
            users = [item for item in users if item["user_id"] == employee["user_id"]]
        activity = []
        if "pending" in text:
            for item in users:
                metrics = query_documents(
                    user_id=item["user_id"],
                    page_size=100,
                )
                pending = [
                    record
                    for record in metrics["items"]
                    if record["status"]
                    in {"Needs Review", "Awaiting Approval", "Correction Required"}
                ]
                if pending:
                    activity.append({
                        "employee_id": item["employee_id"],
                        "name": item["full_name"],
                        "pending_count": len(pending),
                        "status": item["status"],
                    })
            users = []
        return {
            "intent": "employees",
            "answer": (
                f"{len(activity)} employee(s) have pending work."
                if "pending" in text
                else f"{len(users)} employee/account record(s) found."
            ),
            "data": {
                "employees": [
                    {
                        "employee_id": item["employee_id"],
                        "name": item["full_name"],
                        "role": item["role"],
                        "access_role": item.get("access_role"),
                        "status": item["status"],
                        "organization_id": item["organization_id"],
                        "organization_name": item["organization_name"],
                    } for item in users
                ],
                "employees_with_pending_work": activity,
            },
            "navigation": [{"label": "Client Management", "path": "/admin/users"}],
            "ai_used": False,
        }

    if "document" in text or "purchase order" in text or "po " in text:
        target_status = status
        if "awaiting approval" in text or "pending approval" in text:
            target_status = "Awaiting Approval"
        elif "approved" in text:
            target_status = "Approved"
        elif "failed" in text or "processing failure" in text:
            target_status = "Failed"
        elif "rejected" in text:
            target_status = "Rejected"

        if "comment" in text:
            result = query_documents(
                organization_id=organization_id,
                date_from=date_from,
                date_to=date_to,
                page_size=100,
            )
            comments = []
            for item in result["items"]:
                document = get_document(item["document_id"], organization_id=organization_id)
                comment = (document or {}).get("user_comment")
                if comment:
                    comments.append({
                        "document_id": item["document_id"],
                        "purchase_order_number": item["purchase_order_number"],
                        "comment": comment,
                    })
            return {
                "intent": "user_comments",
                "answer": f"{len(comments)} purchase order(s) contain user comments.",
                "data": {"comments": comments},
                "navigation": [{"label": "All Documents", "path": "/admin/documents"}],
                "ai_used": False,
            }

        if "without company seal" in text or "seal authorization" in text:
            with sqlite3.connect(get_database_path()) as connection:
                clauses = ["d.organization_id IS NOT NULL"]
                params: list[Any] = []
                if organization_id:
                    clauses.append("d.organization_id = ?")
                    params.append(organization_id)
                rows = connection.execute(
                    f"""
                    SELECT d.document_id, d.purchase_order_number, d.status, d.organization_id
                    FROM documents d
                    LEFT JOIN document_authorizations a ON a.authorization_id = (
                        SELECT latest.authorization_id FROM document_authorizations latest
                        WHERE latest.document_id = d.document_id
                        ORDER BY latest.authorized_at DESC LIMIT 1
                    )
                    WHERE {' AND '.join(clauses)}
                      AND (a.authorization_id IS NULL
                           OR a.status != 'authorized'
                           OR a.authorization_method NOT IN ('company_seal', 'signature_and_seal'))
                    ORDER BY d.processed_at DESC
                    """,
                    params,
                ).fetchall()
            documents = [
                {"document_id": row["document_id"], "purchase_order_number": row["purchase_order_number"], "status": row["status"]}
                for row in rows
            ]
            return {
                "intent": "documents_without_seal",
                "answer": f"{len(documents)} document(s) do not have authorized company seal authorization.",
                "data": {"documents": documents},
                "navigation": [{"label": "All Documents", "path": "/admin/documents"}],
                "ai_used": False,
            }

        if "how many" in text or "count" in text or "which" in text or "show" in text or "list" in text or "await" in text:
            result = query_documents(
                status=target_status,
                organization_id=organization_id,
                date_from=date_from,
                date_to=date_to,
                page_size=100,
            )
            items = [
                {
                    "document_id": item["document_id"],
                    "purchase_order_number": item["purchase_order_number"],
                    "document_name": item["document_name"],
                    "status": item["status"],
                    "authorization_status": item["authorization_status"],
                    "uploaded_by_name": item["uploaded_by_name"],
                    "navigation": _document_route(item["document_id"]),
                } for item in result["items"]
            ]
            return {
                "intent": "documents",
                "answer": f"{result['total']} document(s) match the requested filters.",
                "data": {"documents": items, "total": result["total"]},
                "navigation": [{"label": "All Documents", "path": "/admin/documents"}],
                "ai_used": False,
            }

    if "compare organization" in text or "organization performance" in text or "approval completion" in text:
        comparison = get_organization_document_comparison(date_from=date_from, date_to=date_to)
        for item in comparison:
            item["approval_completion_rate"] = (
                item["approved_documents"] / item["documents_processed"]
                if item["documents_processed"] else None
            )
        return {
            "intent": "organization_comparison",
            "answer": f"Compared {len(comparison)} organization(s) using recorded document activity.",
            "data": {"organizations": comparison},
            "navigation": [{"label": "Business Analytics", "path": "/admin/analytics"}],
            "ai_used": False,
        }

    if "time" in text and ("saved" in text or "savings" in text):
        summary = summarize_benchmarks(list_benchmark_runs())
        average_saved = summary.get("average_time_saved_seconds")
        paired_runs = summary.get("paired_run_count")
        return {
            "intent": "time_savings",
            "answer": (
                f"Measured benchmarks show an average of {_format_duration(average_saved)} saved"
                if average_saved is not None
                else "No measured benchmark time savings are currently available."
            ) + (f" across {paired_runs} paired run(s)." if paired_runs is not None else ""),
            "data": summary,
            "navigation": [{"label": "Benchmarks", "path": "/admin/analytics?tab=benchmark"}],
            "ai_used": False,
        }

    if "approved" in text and ("value" in text or "currency" in text or "amount" in text):
        with sqlite3.connect(get_database_path()) as connection:
            rows = connection.execute(
                """
                SELECT d.currency, COUNT(*) AS document_count,
                       SUM(CAST(json_extract(d.latest_reviewed_data_json, '$.grand_total') AS REAL)) AS approved_value
                FROM documents d
                WHERE d.status = 'Approved'
                GROUP BY d.currency
                ORDER BY d.currency
                """
            ).fetchall()
        values = [
            {"currency": row["currency"] or "Unknown", "document_count": row["document_count"], "approved_value": row["approved_value"]}
            for row in rows
        ]
        return {
            "intent": "approved_values",
            "answer": "Approved purchase order values grouped by recorded currency.",
            "data": {"approved_values": values},
            "navigation": [{"label": "Business Analytics", "path": "/admin/analytics"}],
            "ai_used": False,
        }

    if "create" in text and "employee" in text:
        return {
            "intent": "instructions",
            "answer": "Open Client Management, choose + Add Employee, select the organization and role, then enter the employee details and temporary password flow.",
            "data": {},
            "navigation": [{"label": "Client Management", "path": "/admin/users"}],
            "ai_used": False,
        }

    if any(word in text for word in ("system", "backend", "ollama", "memory", "connectivity", "processing")):
        status_data = get_system_status()
        return {
            "intent": "system_status",
            "answer": (
                "Backend and database are available."
                if status_data["application"]["available"] and status_data["database"]["available"]
                else "The backend or database is currently unavailable."
            ),
            "data": status_data,
            "navigation": [{"label": "System Health", "path": "/admin/system"}],
            "ai_used": False,
        }

    if "active" in text or "summary" in text or "progress" in text or "how many" in text:
        metrics = get_admin_document_metrics(organization_id=organization_id, date_from=date_from, date_to=date_to)
        return {
            "intent": "business_summary",
            "answer": (
                f"{metrics['documents_processed']} documents processed: "
                f"{metrics['approved_documents']} approved, "
                f"{metrics['pending_reviews']} pending review, "
                f"{metrics['rejected_documents']} rejected."
            ),
            "data": metrics,
            "navigation": [{"label": "Business Analytics", "path": "/admin/analytics"}],
            "ai_used": False,
        }

    return {
        "intent": "unsupported_business_question",
        "answer": "I could not match that to a supported DocuFlow business report. Try organizations, employees, documents, authorization, analytics or system status.",
        "data": {},
        "navigation": [],
        "ai_used": False,
    }


def maybe_answer_business_guidance(question: str, result: dict[str, Any]) -> dict[str, Any]:
    if result.get("intent") != "unsupported_business_question" or is_rejected_question(
        question
    ):
        return result
    text = _normalize(question)
    if not any(term in text for term in ("how", "where", "help", "guide", "steps")):
        return result
    topic_map = {
        "organization": "organizations",
        "employee": "employees",
        "document": "documents",
        "purchase order": "documents",
        "review": "review",
        "approval": "approval",
        "authorization": "authorization",
        "signature": "authorization",
        "seal": "authorization",
        "export": "export",
        "analytics": "analytics",
        "report": "analytics",
        "benchmark": "benchmark",
        "system": "system",
        "processing": "processing",
    }
    topics = [topic for token, topic in topic_map.items() if token in text]
    if not topics:
        return result
    from modules.gemini_backup import copilot_business_guidance

    answer = copilot_business_guidance(topics)
    if answer is None:
        return result
    return {
        "intent": "business_guidance",
        "answer": answer,
        "data": {},
        "navigation": [],
        "ai_used": True,
    }
