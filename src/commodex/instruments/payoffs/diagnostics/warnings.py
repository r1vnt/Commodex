def warning_codes(result):
    return tuple(d.code for d in result.diagnostics if d.severity.value in ("warning", "error"))
