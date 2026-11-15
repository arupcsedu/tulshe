"""Allowlisted operational fields; user text and URLs never enter telemetry."""
ALLOWED={"event","status","stage","engine","profile","release_id","duration_ms","input_units","output_units","unit","gpu_seconds","retry_count","error_code"}

def operational_fields(value):
    return {key:item for key,item in value.items() if key in ALLOWED and isinstance(item,(str,int,float,bool,type(None)))}
