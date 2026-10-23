from dataclasses import dataclass

# you know I must do this
@dataclass
class Result[T]:
    success: bool
    return_value: T | None
    error_msg: str | None
    send_to: bool = False

# define some error messages
ERR_GENERIC_ERROR = "Generic error"

ERR_BAD_REQUEST_TYPE = "Bad request type"
ERR_BAD_REQUEST = "Bad request"

# define some responses
FAILURE = Result(False, None, ERR_GENERIC_ERROR)
SUCCESS = Result(True, None, None)
BAD_REQUEST_RESULT = Result(success=False, return_value=None, error_msg=ERR_BAD_REQUEST)