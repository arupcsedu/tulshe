from fastapi import HTTPException

def fail(status, code, message, **details):
    raise HTTPException(status, detail={"code": code, "message": message, "details": details},
                        headers={"Retry-After": "2"} if status == 429 else None)
