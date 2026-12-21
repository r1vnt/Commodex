def validate_report(report):
    metrics = dict(report.calculations)
    if report.status == "complete" and report.outstanding:
        raise ValueError("Completed payoff still has mandatory inputs")
    for total, known in (("total_weight", "realised_weight"), ("expected_count", "accepted_count")):
        if total in metrics and known in metrics and not 0 <= metrics[known] <= metrics[total]:
            raise ValueError("Inconsistent observation coverage")
    return report
