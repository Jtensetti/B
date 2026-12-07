"""Preview enum values cross typed boundaries only in a declared variant."""


def guard_enum(value, variants, check_payload, mismatch):
    if type(value) is not dict:
        raise mismatch()
    tag = value.get("__tag")
    payload = value.get("__args")
    if type(tag) is not str or tag not in variants or type(payload) is not list:
        raise mismatch()
    fields = variants[tag]
    if len(fields) != len(payload):
        raise mismatch()
    return {"__tag": tag, "__args": [check_payload(item, field) for item, field in zip(payload, fields)]}
