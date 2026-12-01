def checkin_data(checkin):
    return {
        "id": str(checkin.id),
        "label": checkin.label,
        "due_on": checkin.due_on.isoformat(),
        "outcome": checkin.outcome,
        "outcome_label": checkin.get_outcome_display() if checkin.outcome else "",
        "note": checkin.note,
        "completed_at": checkin.completed_at.isoformat()
        if checkin.completed_at
        else "",
    }


def case_data(case, detail=False):
    checkins = sorted(case.checkins.all(), key=lambda c: (c.due_on, c.label))
    upcoming = next((c for c in checkins if not c.completed_at), None)
    data = {
        "id": str(case.id),
        "lead_id": str(case.lead_id),
        "client_name": case.lead.client.name,
        "assignee_name": case.lead.assignee.user.name,
        "discharged_on": case.discharged_on.isoformat(),
        "status": case.status,
        "status_label": case.get_status_display(),
        "next_checkin": checkin_data(upcoming) if upcoming else None,
        "readmission_id": str(case.readmission_id) if case.readmission_id else "",
        "version": case.version,
    }
    if detail:
        data["checkins"] = [checkin_data(c) for c in checkins]
    return data
