"""Keep local editor metadata out of provider payloads, including nested snapshots."""


def local_field(key, value):
    # A physical period may be a scalar input for an optics task. Editor
    # membership is an object attached to a layer, never a scalar measurement.
    return key in ('local_evidence', 'field_evidence') or (key == 'period' and isinstance(value, dict))


def public_upload_value(value):
    if isinstance(value, dict):
        return {k: public_upload_value(v) for k,v in value.items() if not local_field(k,v)}
    if isinstance(value,(list,tuple)):
        return [public_upload_value(v) for v in value]
    return value
