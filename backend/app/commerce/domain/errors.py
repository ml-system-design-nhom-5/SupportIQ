"""Errors of the shop's commerce data, cart operations, and order lifecycle (CON-12, SEC-17)."""

from typing import ClassVar

from app.platform import BackendError, ErrorCode, InvalidRequestError, ResourceNotFoundError


class ProductNotFoundError(ResourceNotFoundError):
    """The product does not exist or is inactive."""


class OrderNotFoundError(ResourceNotFoundError):
    """The order does not exist, or belongs to another customer: the same error for both."""


class CartItemNotFoundError(ResourceNotFoundError):
    """The requested product is not present in the caller's shopping cart."""


class CartEmptyError(InvalidRequestError):
    """Placing a simulated demo order requires at least one item in the cart."""

    def __init__(self) -> None:
        super().__init__("Add at least one item to your cart before placing a demo order.")


class CartLimitExceededError(InvalidRequestError):
    """Adding another product would exceed the distinct-product limit of the cart."""

    def __init__(self, maximum: int) -> None:
        super().__init__(f"A shopping cart can hold at most {maximum} distinct products.")


class OrderNotCancellableError(BackendError):
    """Only a `processing` order marked `can_cancel = true` can be cancelled."""

    code: ClassVar[ErrorCode] = ErrorCode.ORDER_NOT_CANCELLABLE

    def __init__(self) -> None:
        super().__init__("Only a processing order marked cancellable can be cancelled.")
