class AppError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code if code is not None else status_code


def ok(data=None, message: str = "ok") -> dict:
    return {"code": 200, "message": message, "data": data}
