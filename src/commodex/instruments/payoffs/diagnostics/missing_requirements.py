def missing_requirements(result):
    return tuple(r.input_name for r in result.outstanding_requirements if r.required)
