from dataclasses import dataclass

# you know I must do this
@dataclass
class Result[T]:
    success: bool
    return_value: T | None
    error_msg: str | None

    def is_faulty(self):
        return self.success is False

    def unwrap(self) -> T:
        assert self.return_value is not None
        return self.return_value

def ok[T](ret: T = None) -> Result[T]:
    return Result(success=True, return_value=ret, error_msg=None)

def err[T = None](error_msg: str) -> Result[T]:
    return Result(success=False, return_value=None, error_msg=error_msg)

# define some error messages
ERR_GENERIC_ERROR = "Generic error"

ERR_BAD_REQUEST_TYPE = "Bad request type"
ERR_BAD_REQUEST = "Bad request"
ERR_SEED_UNEXPECTED_TYPE = "Unexpected seed type"

# define some responses
FAILURE = err(ERR_GENERIC_ERROR)
SUCCESS = ok(None)
BAD_REQUEST_RESULT = err(ERR_BAD_REQUEST)
